#!/bin/sh
# Builds dist/Orbit-x86_64.AppImage: one file that runs on most Linux desktops (Ubuntu, Mint,
# Fedora, Debian, Arch, ...). Run from the repository root after: pip install -r requirements.txt pyinstaller
#   sh packaging/build-appimage.sh
# Uses appimagetool's static runtime, so the AppImage doesn't need libfuse2 installed.
set -eu
TOOL_URL="https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"

pyinstaller --noconfirm packaging/Orbit-linux.spec

APPDIR=build/Orbit.AppDir
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/lib"
cp -a dist/Orbit "$APPDIR/usr/lib/orbit"
python3 -c "import sys; sys.path.insert(0, '.'); from forge.desktop import icon_image; icon_image(256).save('$APPDIR/orbit.png')"
cp "$APPDIR/orbit.png" "$APPDIR/.DirIcon"
cat > "$APPDIR/orbit.desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=Orbit
GenericName=3D printing filament manager
Comment=Filaments, profiles and spools for OrcaSlicer
Exec=orbit
Icon=orbit
Terminal=false
Categories=Utility;Graphics;3DGraphics;
StartupWMClass=Orbit
DESKTOP
cat > "$APPDIR/AppRun" <<'APPRUN'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/lib/orbit/Orbit" "$@"
APPRUN
chmod +x "$APPDIR/AppRun"

TOOL=build/appimagetool
if [ ! -x "$TOOL" ]; then
    curl -fsSL -o "$TOOL" "$TOOL_URL"
    chmod +x "$TOOL"
fi
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$TOOL" --no-appstream "$APPDIR" dist/Orbit-x86_64.AppImage
ls -lh dist/Orbit-x86_64.AppImage
