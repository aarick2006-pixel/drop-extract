#!/usr/bin/env bash
# Drop Extract installer (current user only).
# Usage: bash install.sh            install
#        bash install.sh --uninstall remove
set -e
cd "$(dirname "$0")"

BIN="$HOME/.local/bin/drop-extract"
APPS="$HOME/.local/share/applications/drop-extract.desktop"
SVC="$HOME/.local/share/kio/servicemenus/drop-extract.desktop"

if [ "$1" = "--uninstall" ]; then
    rm -f "$BIN" "$APPS" "$SVC"
    echo "Drop Extract removed."
    exit 0
fi

echo "==> Installing dependencies (PyQt6 + 7-Zip)…"
if command -v pacman >/dev/null; then
    sudo pacman -S --needed --noconfirm python-pyqt6 7zip
elif command -v apt-get >/dev/null; then
    sudo apt-get install -y python3-pyqt6 7zip || sudo apt-get install -y python3-pyqt6 p7zip-full p7zip-rar
elif command -v dnf >/dev/null; then
    sudo dnf install -y python3-pyqt6 7zip || sudo dnf install -y python3-pyqt6 p7zip p7zip-plugins
elif command -v zypper >/dev/null; then
    sudo zypper install -y python3-PyQt6 7zip
else
    echo "Unknown distro: please install PyQt6 and 7-Zip yourself."
fi

echo "==> Installing the app to $BIN"
install -Dm755 drop_extract.py "$BIN"

MIMES="application/zip;application/vnd.rar;application/x-rar;application/x-7z-compressed;application/x-tar;application/x-compressed-tar;application/x-bzip-compressed-tar;application/x-xz-compressed-tar;application/zstd;application/x-iso9660-image;"

echo "==> Adding it to the app menu…"
mkdir -p "$(dirname "$APPS")"
cat > "$APPS" <<EOF
[Desktop Entry]
Type=Application
Name=Drop Extract
GenericName=Archive Extractor
Comment=Drop archives in, they extract one by one
Exec=$BIN %F
Icon=ark
Terminal=false
Categories=Utility;Archiving;Qt;
MimeType=$MIMES
EOF

if command -v dolphin >/dev/null; then
    echo "==> Adding 'Extract with Drop Extract' to Dolphin's right-click menu…"
    mkdir -p "$(dirname "$SVC")"
    cat > "$SVC" <<EOF
[Desktop Entry]
Type=Service
MimeType=${MIMES}application/octet-stream;
Actions=queue;
X-KDE-Priority=TopLevel

[Desktop Action queue]
Name=Extract with Drop Extract
Icon=ark
Exec=$BIN %F
EOF
    chmod +x "$SVC"
fi

update-desktop-database "$(dirname "$APPS")" 2>/dev/null || true
echo "==> Done! Open 'Drop Extract' from your app menu."
