#!/bin/bash -e
# Copy the deck (put in files/cyberdeck by the build workflow) into the image,
# then install it from inside the image.
install -d "${ROOTFS_DIR}/opt/cyberdeck"
cp -a files/cyberdeck/. "${ROOTFS_DIR}/opt/cyberdeck/"
on_chroot << CHROOTEOF
bash /opt/cyberdeck/deck/image/install-into-image.sh
CHROOTEOF
