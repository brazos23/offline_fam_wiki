#!/usr/bin/env python3
"""
make_library_zim.py - turn a folder of PDFs and EPUBs into one searchable ZIM
file that Kiwix can open, so your own manuals show up right next to
Wikipedia and are searched by the same search box.

Usage:
    python3 make_library_zim.py BOOKS_FOLDER OUTPUT.zim [options]

BOOKS_FOLDER layout (sub-folders become shelves on the library home page):
    books/
      Medical/        first-aid.pdf, field-surgery.epub ...
      Food & Water/   canning-guide.pdf ...
      loose-file.pdf  (goes on the "General" shelf)

What it does with each book:
  * PDF  -> text is pulled out and split into readable, searchable sections
            (by the PDF's own chapters when it has bookmarks, otherwise every
            few pages). Each section links back to the exact page of the
            original PDF, which is stored in the ZIM too (pictures, diagrams).
  * EPUB -> each chapter becomes a page, with its pictures.

Requires:  pip install libzim pypdf
Optional:  pdftotext (poppler-utils) gives better PDF text than pypdf.
"""

import argparse
from urllib.parse import unquote
import datetime
import html
import os
import posixpath
import re
import shutil
import struct
import subprocess
import sys
import unicodedata
import zipfile
import zlib
import xml.etree.ElementTree as ET

try:
    from libzim.writer import Creator, Hint, Item, StringProvider, FileProvider
except ImportError:
    sys.exit("Missing libzim. Run:  pip install libzim pypdf")

try:
    import pypdf
except ImportError:
    pypdf = None

HAVE_PDFTOTEXT = shutil.which("pdftotext") is not None

# --------------------------------------------------------------------------
# Look and feel: big, simple, readable on a TV or a 5" screen.
# --------------------------------------------------------------------------
CSS = """
:root { --bg:#fbfaf7; --fg:#1d1d1b; --muted:#5f5e58; --accent:#2f6f4e; --card:#fff; --line:#dedbd2; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#161714; --fg:#ecebe6; --muted:#a8a79f; --accent:#7cc39b; --card:#21221e; --line:#3a3b35; }
}
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--fg);
  font: 20px/1.6 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
main { max-width: 48rem; margin: 0 auto; padding: 1.2rem 1.2rem 4rem; }
h1 { font-size: 1.8rem; line-height:1.25; margin: .6rem 0 1rem; }
h2 { font-size: 1.35rem; margin: 2rem 0 .6rem; }
a { color: var(--accent); }
.muted { color: var(--muted); font-size: .9rem; }
.crumbs { font-size: .9rem; margin-bottom: .5rem; }
.shelf { display:grid; grid-template-columns: repeat(auto-fill, minmax(15rem,1fr)); gap:.8rem; }
.card { display:block; background:var(--card); border:1px solid var(--line); border-radius:12px;
  padding: .9rem 1rem; text-decoration:none; color:var(--fg); }
.card:hover, .card:focus { border-color: var(--accent); outline: none; }
.card b { display:block; font-size:1.05rem; line-height:1.3; }
.card span { color: var(--muted); font-size:.85rem; }
.toc { list-style:none; padding:0; }
.toc li a { display:block; padding:.55rem .2rem; border-bottom:1px solid var(--line); text-decoration:none; }
.btn { display:inline-block; padding:.55rem 1rem; border-radius:10px; border:1px solid var(--accent);
  text-decoration:none; margin:.2rem .3rem .2rem 0; font-size:.95rem; }
.btn.primary { background: var(--accent); color: var(--bg); }
.nav { display:flex; justify-content:space-between; gap:.5rem; flex-wrap:wrap;
  margin: 2.5rem 0 0; padding-top:1rem; border-top:1px solid var(--line); }
.text p { margin: 0 0 1em; }
.text img { max-width:100%; height:auto; }
.note { background:var(--card); border-left:4px solid var(--accent); padding:.6rem 1rem; border-radius:6px; }
"""

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<link rel="stylesheet" href="{root}style.css">
</head><body><main>
{body}
</main></body></html>
"""


def page(title, body, root):
    return PAGE.format(title=html.escape(title), body=body, root=root)


def esc(s):
    return html.escape(s or "", quote=True)


def slugify(name, taken):
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-").lower()[:60] or "book"
    base, n = s, 2
    while s in taken:
        s = f"{base}-{n}"
        n += 1
    taken.add(s)
    return s


def nice_title(filename):
    t = os.path.splitext(os.path.basename(filename))[0]
    t = re.sub(r"[_]+", " ", t)
    t = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:1].upper() + t[1:] if t else filename


def text_to_html(text):
    """Turn extracted plain text into readable paragraphs."""
    text = text.replace("\r", "")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)          # re-join hyphenated words
    text = text.replace("\f", "\n\n")
    out = []
    for block in re.split(r"\n\s*\n", text):
        lines = [l.strip() for l in block.split("\n") if l.strip()]
        if not lines:
            continue
        # Short lines that look like a list or table: keep the line breaks.
        short = sum(1 for l in lines if len(l) < 45)
        if len(lines) > 2 and short / len(lines) > 0.6:
            out.append("<p>" + "<br>".join(esc(l) for l in lines) + "</p>")
        else:
            out.append("<p>" + esc(" ".join(lines)) + "</p>")
    return "\n".join(out)


def tiny_png(size, rgb):
    """A plain square PNG for the ZIM icon (no image library needed)."""
    r, g, b = rgb
    row = b"\x00" + bytes([r, g, b, 255]) * size
    raw = row * size

    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


# --------------------------------------------------------------------------
# ZIM items
# --------------------------------------------------------------------------
class MemItem(Item):
    def __init__(self, path, title, mimetype, content, front=False):
        super().__init__()
        self._path, self._title, self._mime, self._front = path, title, mimetype, front
        self._content = content.encode("utf-8") if isinstance(content, str) else content

    def get_path(self): return self._path
    def get_title(self): return self._title
    def get_mimetype(self): return self._mime
    def get_contentprovider(self): return StringProvider(self._content)
    def get_hints(self): return {Hint.FRONT_ARTICLE: self._front, Hint.COMPRESS: not self._mime.startswith("image/")}


class DiskItem(Item):
    def __init__(self, path, title, mimetype, filepath):
        super().__init__()
        self._path, self._title, self._mime, self._file = path, title, mimetype, filepath

    def get_path(self): return self._path
    def get_title(self): return self._title
    def get_mimetype(self): return self._mime
    def get_contentprovider(self): return FileProvider(self._file)
    def get_hints(self): return {Hint.FRONT_ARTICLE: False, Hint.COMPRESS: False}


# --------------------------------------------------------------------------
# PDF
# --------------------------------------------------------------------------
def pdf_pages_text(path):
    """Return a list with the text of every page."""
    if HAVE_PDFTOTEXT:
        try:
            r = subprocess.run(["pdftotext", "-enc", "UTF-8", path, "-"],
                               capture_output=True, timeout=900)
            if r.returncode == 0:
                pages = r.stdout.decode("utf-8", "replace").split("\f")
                if pages and not pages[-1].strip():
                    pages.pop()
                if pages:
                    return pages
        except (OSError, subprocess.TimeoutExpired):
            pass
    if pypdf is None:
        raise RuntimeError("install pypdf (pip install pypdf) or poppler-utils to read PDFs")
    reader = pypdf.PdfReader(path)
    out = []
    for p in reader.pages:
        try:
            out.append(p.extract_text() or "")
        except Exception:
            out.append("")
    return out


def pdf_info(path):
    """Title and top-level bookmarks [(title, first_page_index)] if pypdf can read them."""
    title, marks = None, []
    if pypdf is None:
        return title, marks
    try:
        reader = pypdf.PdfReader(path)
        meta = reader.metadata or {}
        t = (meta.get("/Title") or "").strip() if meta else ""
        if t and len(t) > 3 and not re.search(r"\.(docx?|indd|pdf)$|^untitled|^microsoft", t, re.I):
            title = t
        for entry in reader.outline or []:
            if isinstance(entry, list):
                continue  # nested level; we only split on top-level chapters
            try:
                marks.append((str(entry.title).strip(), reader.get_destination_page_number(entry)))
            except Exception:
                pass
    except Exception:
        pass
    marks = sorted({p: t for t, p in marks if t}.items())
    return title, [(t, p) for p, t in marks]


def pdf_sections(pages, marks, chunk):
    """Split pages into sections: by bookmarks when available, long ones cut into `chunk` pages."""
    n = len(pages)
    starts = [(t, p) for t, p in marks if 0 <= p < n]
    if len(starts) < 2:
        starts = []
    if starts and starts[0][1] > 0:
        starts.insert(0, ("Front matter", 0))
    if not starts:
        starts = [(None, 0)]
    sections = []
    for i, (t, s) in enumerate(starts):
        e = starts[i + 1][1] if i + 1 < len(starts) else n
        if e <= s:
            continue
        for a in range(s, e, chunk):
            b = min(a + chunk, e)
            sections.append((t, a, b))
    return sections


def add_pdf(creator, book, args):
    src = book["src"]
    pages = pdf_pages_text(src)
    meta_title, marks = pdf_info(src)
    if meta_title and args.use_pdf_titles:
        book["title"] = meta_title
    title = book["title"]
    slug = book["slug"]
    base = f"books/{slug}/"
    words = sum(len(p.split()) for p in pages)
    scanned = len(pages) > 0 and words / max(len(pages), 1) < 4

    if not args.no_originals:
        creator.add_item(DiskItem(base + "original.pdf", title + " (original PDF)", "application/pdf", src))

    sections = [] if scanned else pdf_sections(pages, marks, args.pages_per_section)
    toc = []
    for i, (chap, a, b) in enumerate(sections, 1):
        rng = f"page {a + 1}" if b - a == 1 else f"pages {a + 1}–{b}"
        label = f"{chap} ({rng})" if chap else rng[:1].upper() + rng[1:]
        toc.append((f"s{i:03d}.html", label))

    for i, (chap, a, b) in enumerate(sections, 1):
        fname, label = toc[i - 1]
        body = [f'<div class="crumbs"><a href="../../index.html">Library</a> › '
                f'<a href="index.html">{esc(title)}</a></div>',
                f"<h1>{esc(label)}</h1>"]
        for pi in range(a, b):
            body.append(f'<h2 class="muted" id="p{pi + 1}">Page {pi + 1}</h2>')
            body.append('<div class="text">' + (text_to_html(pages[pi]) or '<p class="muted">(no text on this page)</p>') + "</div>")
        nav = []
        if not args.no_originals:
            nav.append(f'<p><a class="btn" href="original.pdf#page={a + 1}">See these pages in the original PDF '
                       f'(pictures &amp; diagrams)</a></p>')
        nav.append('<div class="nav">')
        nav.append(f'<a class="btn" href="{toc[i - 2][0]}">← Previous</a>' if i > 1 else "<span></span>")
        nav.append('<a class="btn" href="index.html">Contents</a>')
        nav.append(f'<a class="btn primary" href="{toc[i][0]}">Next →</a>' if i < len(toc) else "<span></span>")
        nav.append("</div>")
        body += nav
        creator.add_item(MemItem(base + fname, f"{title} – {label}", "text/html",
                                 page(f"{title} – {label}", "\n".join(body), "../../"), front=True))

    intro = [f'<div class="crumbs"><a href="../../index.html">Library</a> › {esc(book["shelf"])}</div>',
             f"<h1>{esc(title)}</h1>",
             f'<p class="muted">PDF · {len(pages)} pages</p>']
    if not args.no_originals:
        intro.append('<p><a class="btn primary" href="original.pdf">Open the original PDF</a></p>')
    if scanned:
        intro.append('<p class="note">This PDF is a scanned image without text, so it can\'t be searched. '
                     'Open the original above to read it. (To make it searchable, run it through '
                     '<b>ocrmypdf</b> and rebuild the library.)</p>')
    else:
        intro.append("<h2>Contents</h2><ul class=\"toc\">" +
                     "".join(f'<li><a href="{f}">{esc(l)}</a></li>' for f, l in toc) + "</ul>")
    creator.add_item(MemItem(base + "index.html", title, "text/html",
                             page(title, "\n".join(intro), "../../"), front=True))
    book["kind"] = "PDF"
    book["detail"] = f"{len(pages)} pages" + (" · scanned, not searchable" if scanned else "")
    return scanned


# --------------------------------------------------------------------------
# EPUB
# --------------------------------------------------------------------------
NS = {"c": "urn:oasis:names:tc:opendocument:xmlns:container",
      "opf": "http://www.idpf.org/2007/opf",
      "dc": "http://purl.org/dc/elements/1.1/"}
HTML_TYPES = ("application/xhtml+xml", "text/html")


def epub_chapter_title(doc, fallback):
    for pat in (r"<h1[^>]*>(.*?)</h1>", r"<h2[^>]*>(.*?)</h2>", r"<title[^>]*>(.*?)</title>"):
        m = re.search(pat, doc, re.S | re.I)
        if m:
            t = html.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))
            t = re.sub(r"\s+", " ", t).strip()
            if 1 < len(t) < 120:
                return t
    return fallback


def epub_body(doc):
    m = re.search(r"<body[^>]*>(.*)</body>", doc, re.S | re.I)
    body = m.group(1) if m else doc
    body = re.sub(r"<script.*?</script>", "", body, flags=re.S | re.I)
    body = re.sub(r"<style.*?</style>", "", body, flags=re.S | re.I)
    body = re.sub(r"\s(on\w+)=(\"[^\"]*\"|'[^']*')", "", body, flags=re.I)
    return body


def add_epub(creator, book, args):
    z = zipfile.ZipFile(book["src"])
    container = ET.fromstring(z.read("META-INF/container.xml"))
    opf_path = container.find(".//c:rootfile", NS).get("full-path")
    opf_dir = posixpath.dirname(opf_path)
    opf = ET.fromstring(z.read(opf_path))
    t = opf.find(".//dc:title", NS)
    if t is not None and (t.text or "").strip():
        book["title"] = t.text.strip()
    title, slug = book["title"], book["slug"]
    base = f"books/{slug}/"

    manifest = {}
    for it in opf.find("opf:manifest", NS):
        href = posixpath.normpath(posixpath.join(opf_dir, it.get("href", ""))) if opf_dir else posixpath.normpath(it.get("href", ""))
        manifest[it.get("id")] = (unquote(href), it.get("media-type", ""))

    def html_name(p):  # chapter path inside the book folder, always .html
        return re.sub(r"\.(x?html?|xml)$", "", p, flags=re.I) + ".html"

    # Pictures and other media (stylesheets/fonts are replaced by our own look).
    names = set(z.namelist())
    for href, mt in manifest.values():
        if mt.startswith("image/") and href in names:
            creator.add_item(MemItem(base + href, "", mt, z.read(href)))

    spine = [manifest[i.get("idref")] for i in opf.find("opf:spine", NS) if i.get("idref") in manifest]
    chapters = [(href, mt) for href, mt in spine if mt in HTML_TYPES and href in names]
    toc = []
    docs = []
    for n, (href, mt) in enumerate(chapters, 1):
        doc = z.read(href).decode("utf-8", "replace")
        body = epub_body(doc)
        text_len = len(re.sub(r"<[^>]+>|\s", "", body))
        has_img = "<img" in body.lower() or "<image" in body.lower()
        if text_len < 5 and not has_img:
            continue  # empty cover/blank pages
        ctitle = epub_chapter_title(doc, f"Part {n}")
        docs.append((href, ctitle, body))
        toc.append((html_name(href), ctitle))

    for i, (href, ctitle, body) in enumerate(docs):
        here = posixpath.dirname(href)
        depth = href.count("/") + 2           # books/<slug>/ + folders inside the epub
        root = "../" * depth
        to_book = "../" * href.count("/")

        def fix_link(m):
            attr, q, url = m.group(1), m.group(2), m.group(3)
            if re.match(r"^[a-z]+:|^#|^/", url, re.I):
                return m.group(0)
            path, _, frag = url.partition("#")
            target = posixpath.normpath(posixpath.join(here, path)) if here else posixpath.normpath(path)
            if re.search(r"\.(x?html?|xml)$", path, re.I):
                new = posixpath.relpath(html_name(target), here or ".")
                return f'{attr}={q}{new}{"#" + frag if frag else ""}{q}'
            return m.group(0)

        body = re.sub(r'\b(href|src|xlink:href)=(["\'])(.*?)\2', fix_link, body)
        out = [f'<div class="crumbs"><a href="{root}index.html">Library</a> › '
               f'<a href="{to_book}index.html">{esc(title)}</a></div>',
               f'<div class="text">{body}</div>', '<div class="nav">']
        prev_l = posixpath.relpath(toc[i - 1][0], here or ".") if i > 0 else None
        next_l = posixpath.relpath(toc[i + 1][0], here or ".") if i + 1 < len(toc) else None
        out.append(f'<a class="btn" href="{prev_l}">← Previous</a>' if prev_l else "<span></span>")
        out.append(f'<a class="btn" href="{to_book}index.html">Contents</a>')
        out.append(f'<a class="btn primary" href="{next_l}">Next →</a>' if next_l else "<span></span>")
        out.append("</div>")
        creator.add_item(MemItem(base + html_name(href), f"{title} – {ctitle}", "text/html",
                                 page(f"{title} – {ctitle}", "\n".join(out), root), front=True))

    intro = [f'<div class="crumbs"><a href="../../index.html">Library</a> › {esc(book["shelf"])}</div>',
             f"<h1>{esc(title)}</h1>", f'<p class="muted">Book · {len(toc)} chapters</p>',
             '<h2>Contents</h2><ul class="toc">' +
             "".join(f'<li><a href="{esc(f)}">{esc(l)}</a></li>' for f, l in toc) + "</ul>"]
    if toc:
        intro.insert(3, f'<p><a class="btn primary" href="{esc(toc[0][0])}">Start reading</a></p>')
    creator.add_item(MemItem(base + "index.html", title, "text/html",
                             page(title, "\n".join(intro), "../../"), front=True))
    book["kind"] = "Book"
    book["detail"] = f"{len(toc)} chapters"
    return False


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def find_books(folder):
    books = []
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames.sort()
        rel = os.path.relpath(dirpath, folder)
        shelf = "General" if rel == "." else rel.replace(os.sep, " › ")
        for f in sorted(filenames):
            ext = os.path.splitext(f)[1].lower()
            if ext in (".pdf", ".epub") and not f.startswith("."):
                books.append({"src": os.path.join(dirpath, f), "ext": ext, "shelf": shelf,
                              "title": nice_title(f)})
    return books


def main():
    ap = argparse.ArgumentParser(description="Build a searchable Kiwix ZIM from a folder of PDFs and EPUBs.")
    ap.add_argument("books_folder")
    ap.add_argument("output_zim")
    ap.add_argument("--title", default="Family Library", help='shown in Kiwix (max 30 characters)')
    ap.add_argument("--description", default="Our own manuals and books, searchable offline")
    ap.add_argument("--name", default="family_library_en", help="stable ID; keep it the same between rebuilds")
    ap.add_argument("--creator", default="Family")
    ap.add_argument("--pages-per-section", type=int, default=6,
                    help="how many PDF pages go on one page in the library (default 6)")
    ap.add_argument("--no-originals", action="store_true",
                    help="don't store the original PDFs (smaller file, but no pictures/diagrams)")
    ap.add_argument("--use-pdf-titles", action="store_true",
                    help="use the title stored inside each PDF instead of its file name")
    args = ap.parse_args()

    if not os.path.isdir(args.books_folder):
        sys.exit(f"Folder not found: {args.books_folder}")
    books = find_books(args.books_folder)
    if not books:
        sys.exit("No .pdf or .epub files found.")
    if not HAVE_PDFTOTEXT and pypdf is None:
        sys.exit("Need pypdf (pip install pypdf) or pdftotext (poppler-utils) to read PDFs.")

    out = os.path.abspath(args.output_zim)
    if os.path.exists(out):
        os.remove(out)
    taken = set()
    problems, scanned = [], []

    print(f"Building {out} from {len(books)} files"
          f" (PDF text via {'pdftotext' if HAVE_PDFTOTEXT else 'pypdf'})")
    with Creator(out).config_indexing(True, "eng") as creator:
        creator.set_mainpath("index.html")
        creator.add_item(MemItem("style.css", "", "text/css", CSS))
        done = []
        for n, b in enumerate(books, 1):
            b["slug"] = slugify(os.path.splitext(os.path.basename(b["src"]))[0], taken)
            print(f"  [{n}/{len(books)}] {os.path.relpath(b['src'], args.books_folder)}", flush=True)
            try:
                was_scanned = add_pdf(creator, b, args) if b["ext"] == ".pdf" else add_epub(creator, b, args)
                if was_scanned:
                    scanned.append(b["src"])
                done.append(b)
            except Exception as e:  # one bad file shouldn't stop the whole library
                problems.append((b["src"], str(e) or type(e).__name__))
                print(f"      skipped: {e}")

        shelves = {}
        for b in done:
            shelves.setdefault(b["shelf"], []).append(b)
        order = sorted(shelves, key=lambda s: (s == "General", s.lower()))
        body = [f"<h1>{esc(args.title)}</h1>",
                f'<p class="muted">{len(done)} books and manuals. Use the search box at the top to search all of them.</p>']
        for s in order:
            body.append(f"<h2>{esc(s)}</h2><div class=\"shelf\">")
            for b in sorted(shelves[s], key=lambda x: x["title"].lower()):
                body.append(f'<a class="card" href="books/{b["slug"]}/index.html"><b>{esc(b["title"])}</b>'
                            f'<span>{b["kind"]} · {b["detail"]}</span></a>')
            body.append("</div>")
        creator.add_item(MemItem("index.html", args.title, "text/html", page(args.title, "\n".join(body), ""),
                                 front=True))

        creator.add_metadata("Illustration_48x48@1", tiny_png(48, (47, 111, 78)), "image/png")
        today = datetime.date.today().isoformat()
        for k, v in {"Title": args.title[:30], "Description": args.description[:80], "Language": "eng",
                     "Creator": args.creator, "Publisher": args.creator, "Name": args.name,
                     "Date": today, "Tags": "_category:other;_ftindex:yes;_pictures:yes;_videos:no;_details:yes"}.items():
            creator.add_metadata(k, v)

    size = os.path.getsize(out) / 1e6
    print(f"\nDone: {out} ({size:,.0f} MB), {len(done)} books.")
    if scanned:
        print("\nThese PDFs are scanned images with no text, so search can't see inside them.")
        print("They are still readable. To make them searchable:  ocrmypdf in.pdf out.pdf  then rebuild.")
        for s in scanned:
            print("   -", s)
    if problems:
        print("\nCould not read these files (everything else was built):")
        for s, e in problems:
            print(f"   - {s}: {e}")


if __name__ == "__main__":
    main()
