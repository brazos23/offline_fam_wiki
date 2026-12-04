/* deckbar.js - touch helpers for pages shown on the deck's own screen.
 *
 * nginx adds this script to library pages only when the deck itself asks for them
 * (phones and laptops on the hotspot never get it). It adds:
 *   - a bar along the bottom: Back, Home (the deck's home screen), text size
 *     smaller/bigger, and Keyboard. The home screen runs full-screen without
 *     browser buttons, so this is the way back out of any page.
 *   - bigger text on touch screens (the size is remembered)
 *   - the on-screen keyboard when a text box is tapped
 * Inside Kiwix's viewer the bar sits under the article frame; pages shown inside
 * the frame get only the text size and the keyboard.
 * The Collections screen loads it with data-bar="0" (keyboard only).
 */
(function () {
  "use strict";
  if (window.__deckbar) return;
  window.__deckbar = true;

  var me = document.currentScript;
  // No bar on the map (it has its own Deck button and needs the whole screen).
  var wantBar = !(me && me.dataset.bar === "0") && window.top === window && !/^\/map\//.test(location.pathname);
  var HOME = "http://127.0.0.1:8088/";
  var OSK = location.port === "8088" ? "/api/osk" : "/deck/osk";
  var BAR_H = 64;
  var touch = navigator.maxTouchPoints > 0 || matchMedia("(pointer: coarse)").matches;
  var KEY = "deckTextSize";
  var STEPS = [0.8, 0.9, 1, 1.15, 1.3, 1.5, 1.75, 2];

  function stored() {
    var v = parseFloat(localStorage.getItem(KEY));
    return STEPS.indexOf(v) >= 0 ? v : (touch ? 1.3 : 1);
  }

  // ---- text size ----------------------------------------------------------
  function isViewer(doc) { return !!doc.getElementById("content_iframe"); }
  function applyZoom() {
    var z = stored();
    if (location.port === "8088") return;        // deck screens size themselves
    if (isViewer(document)) {
      // Kiwix's viewer: make its toolbar (search, home, random) touch-sized; the
      // article inside the frame gets the text size itself.
      var tb = document.getElementById("kiwixtoolbar");
      if (tb) tb.style.zoom = touch ? 1.4 : 1;
      fitViewer();
    } else if (!/^\/map\//.test(location.pathname)) {   // the map has its own zoom
      document.documentElement.style.zoom = z;
      var bar = document.getElementById("deckbar");
      if (bar) bar.style.zoom = 1 / z;                 // the bar itself keeps one size
    }
  }
  window.addEventListener("storage", function (e) { if (e.key === KEY) applyZoom(); });

  // ---- on-screen keyboard -------------------------------------------------
  var lastTouch = 0, hideTimer = null, shown = false;
  addEventListener("pointerdown", function (e) {
    if (e.pointerType !== "touch") return;
    lastTouch = Date.now();
    // A tap on a text box that already has the cursor (e.g. the library's search,
    // which starts with it) doesn't "focus" it again, so show the keyboard here.
    if (isText(e.target) && e.target === document.activeElement) { clearTimeout(hideTimer); osk(true); }
  }, true);
  addEventListener("touchstart", function () { lastTouch = Date.now(); }, { capture: true, passive: true });

  function osk(show) {
    shown = show;
    try {
      // Pages inside the viewer's frame ask the top page, which may differ.
      fetch(OSK, { method: "POST", headers: { "Content-Type": "application/json", "X-Deck": "1" },
                   body: JSON.stringify({ show: show }) }).catch(function () {});
    } catch (e) {}
  }
  function isText(el) {
    if (!el) return false;
    if (el.isContentEditable || el.tagName === "TEXTAREA") return true;
    return el.tagName === "INPUT" && /^(text|search|email|url|tel|number|password|)$/i.test(el.type || "");
  }
  document.addEventListener("focusin", function (e) {
    if (!isText(e.target)) return;
    clearTimeout(hideTimer);
    if (Date.now() - lastTouch < 1500) osk(true);
  });
  document.addEventListener("focusout", function (e) {
    if (!isText(e.target) || !shown) return;
    clearTimeout(hideTimer);
    hideTimer = setTimeout(function () { if (!isText(document.activeElement)) osk(false); }, 400);
  });

  // ---- the bar ------------------------------------------------------------
  function fitViewer() {
    // Kiwix sizes the article frame to the window; leave room for the bar.
    var f = document.getElementById("content_iframe");
    if (!f || !wantBar) return;
    var want = Math.max(100, Math.floor((window.visualViewport ? visualViewport.height : innerHeight) -
                                        f.getBoundingClientRect().top - 4 - BAR_H));
    if (String(f.height) !== String(want)) f.height = want;
  }

  function button(label, title, fn) {
    var b = document.createElement("button");
    b.type = "button"; b.innerHTML = label; b.title = title; b.setAttribute("aria-label", title);
    b.addEventListener("click", fn);
    return b;
  }

  function buildBar() {
    var css = document.createElement("style");
    css.textContent =
      "#deckbar{position:fixed;left:0;right:0;bottom:0;height:" + BAR_H + "px;z-index:2147483646;display:flex;" +
      "align-items:center;gap:8px;padding:0 10px;background:#f3ead7;border-top:2px solid #ddd3bf;" +
      "box-shadow:0 -3px 10px rgba(0,0,0,.08);font:600 17px/1 system-ui,-apple-system,'Segoe UI',Roboto,sans-serif}" +
      "#deckbar button{height:48px;min-width:56px;padding:0 16px;border-radius:12px;border:2px solid #4c663b;" +
      "background:#fff;color:#4c663b;font:inherit;display:flex;align-items:center;gap:8px;cursor:pointer;" +
      "touch-action:manipulation;-webkit-tap-highlight-color:transparent}" +
      "#deckbar button:active{background:#4c663b;color:#fff}" +
      "#deckbar .sp{flex:1}" +
      "#deckbar .size{color:#5a5850;font-weight:600;min-width:3.4em;text-align:center}" +
      "#deckbar svg{width:22px;height:22px;stroke:currentColor;fill:none;stroke-width:2.2;stroke-linecap:round;stroke-linejoin:round}" +
      "html.deckbar-pad body{padding-bottom:" + (BAR_H + 8) + "px !important}";
    document.head.appendChild(css);

    var ic = {
      back: '<svg viewBox="0 0 24 24"><path d="M15 18l-6-6 6-6"/></svg>',
      home: '<svg viewBox="0 0 24 24"><path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10"/></svg>',
      kb: '<svg viewBox="0 0 24 24"><rect x="2" y="6" width="20" height="13" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 15h10"/></svg>'
    };
    var bar = document.createElement("div");
    bar.id = "deckbar";
    bar.appendChild(button(ic.back + "Back", "Back", function () {
      if (history.length > 1) history.back(); else location.href = HOME;
    }));
    bar.appendChild(button(ic.home + "Home", "Deck home screen", function () { location.href = HOME; }));
    bar.appendChild(Object.assign(document.createElement("span"), { className: "sp" }));
    var size = document.createElement("span"); size.className = "size";
    function showSize() { size.textContent = Math.round(stored() * 100) + "%"; }
    function step(d) {
      var i = STEPS.indexOf(stored()) + d;
      if (i < 0 || i >= STEPS.length) return;
      localStorage.setItem(KEY, STEPS[i]);
      applyZoom(); showSize();
      var f = document.getElementById("content_iframe");   // the article inside the viewer
      try { if (f) f.contentDocument.documentElement.style.zoom = STEPS[i]; } catch (e) {}
    }
    bar.appendChild(button('<span style="font-size:15px">A</span>−', "Smaller text", function () { step(-1); }));
    bar.appendChild(size);
    bar.appendChild(button('<span style="font-size:21px">A</span>+', "Bigger text", function () { step(1); }));
    bar.appendChild(button(ic.kb + "Keyboard", "Show or hide the on-screen keyboard", function () {
      osk(!shown);
      if (shown) { var t = document.querySelector("#kiwixsearchbox, input[type=search], input[type=text]"); if (t) t.focus(); }
    }));
    document.body.appendChild(bar);
    showSize(); applyZoom();

    if (isViewer(document)) {
      var f = document.getElementById("content_iframe");
      new MutationObserver(fitViewer).observe(f, { attributes: true, attributeFilter: ["height"] });
      addEventListener("resize", function () { setTimeout(fitViewer, 0); });
      if (window.visualViewport) visualViewport.addEventListener("resize", function () { setTimeout(fitViewer, 0); });
      setTimeout(fitViewer, 300);
    } else {
      document.documentElement.classList.add("deckbar-pad");
    }
  }

  function start() {
    applyZoom();
    if (wantBar) buildBar();
  }
  if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);
})();
