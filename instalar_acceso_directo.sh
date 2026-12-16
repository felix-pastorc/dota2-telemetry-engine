#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ICON_SRC="$SCRIPT_DIR/assets/ia-dota-v2.svg"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
APP_DIR="$HOME/.local/share/applications"
DESKTOP_FILE="$APP_DIR/ia-dota-v2.desktop"

if [[ ! -f "$ICON_SRC" ]]; then
    echo "Error: No existe el icono $ICON_SRC" >&2
    exit 1
fi

chmod +x "$SCRIPT_DIR/lanzar_v2.sh" "$SCRIPT_DIR/lanzar_app.sh"
mkdir -p "$ICON_DIR" "$APP_DIR"
cp "$ICON_SRC" "$ICON_DIR/ia-dota-v2.svg"

cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=IA DOTA v2
GenericName=Terminal Táctica +EV
Comment=Extractor en vivo de Dota 2 y Calculadora +EV / Kelly
Exec="$SCRIPT_DIR/lanzar_app.sh"
Icon=ia-dota-v2
Terminal=false
Categories=Utility;
Keywords=dota;dota2;apuestas;ev;cyberscore;
StartupNotify=true
Actions=AppWindow;StopServer;OpenAnalisis;

[Desktop Action AppWindow]
Name=Abrir en ventana dedicada (Modo App)
Exec="$SCRIPT_DIR/lanzar_app.sh" --app-window

[Desktop Action StopServer]
Name=Apagar servidor IA DOTA v2
Exec="$SCRIPT_DIR/lanzar_app.sh" --stop

[Desktop Action OpenAnalisis]
Name=Abrir carpeta de JSONs (analisis)
Exec=xdg-open "$SCRIPT_DIR/analisis"
EOF

chmod +x "$DESKTOP_FILE"

if command -v desktop-file-validate >/dev/null 2>&1; then
    desktop-file-validate "$DESKTOP_FILE"
fi
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
fi

echo "✅ Acceso directo instalado en: $DESKTOP_FILE"
echo "✅ Icono instalado en: $ICON_DIR/ia-dota-v2.svg"
