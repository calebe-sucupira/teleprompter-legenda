#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PKG_NAME="teleprompter-legenda"
VERSION="1.1.2"
ARCH="all"
OUT_DIR="${ROOT_DIR}/dist"
DEB_FILE="${OUT_DIR}/${PKG_NAME}_1.0.0_${ARCH}.deb"

STAGE_DIR="$(mktemp -d)"
trap 'rm -rf "${STAGE_DIR}"' EXIT

mkdir -p "${OUT_DIR}"
mkdir -p "${STAGE_DIR}/DEBIAN"
mkdir -p "${STAGE_DIR}/usr/share/${PKG_NAME}"
mkdir -p "${STAGE_DIR}/usr/bin"
mkdir -p "${STAGE_DIR}/usr/share/applications"
mkdir -p "${STAGE_DIR}/usr/share/icons/hicolor/scalable/apps"

cp "${ROOT_DIR}/core_engine.py" "${STAGE_DIR}/usr/share/${PKG_NAME}/"
cp "${ROOT_DIR}/audio_tracker.py" "${STAGE_DIR}/usr/share/${PKG_NAME}/"
cp "${ROOT_DIR}/teleprompter_hud.py" "${STAGE_DIR}/usr/share/${PKG_NAME}/"

cat > "${STAGE_DIR}/usr/bin/${PKG_NAME}" <<'EOF'
#!/usr/bin/env bash
pkill -f "/usr/share/teleprompter-legenda/teleprompter_hud.py" 2>/dev/null || true
if [ -z "${QT_QPA_PLATFORM:-}" ] && [ -n "${DISPLAY:-}" ]; then
    export QT_QPA_PLATFORM=xcb
fi
exec python3 /usr/share/teleprompter-legenda/teleprompter_hud.py "$@"
EOF
chmod 0755 "${STAGE_DIR}/usr/bin/${PKG_NAME}"

cat > "${STAGE_DIR}/usr/share/applications/${PKG_NAME}.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Teleprompter em Legenda
Comment=HUD de legenda inteligente no topo da tela com acompanhamento de voz PT-BR
Exec=teleprompter-legenda
Icon=teleprompter-legenda
Terminal=false
Categories=AudioVideo;Utility;Office;Presentation;
StartupNotify=true
EOF

cat > "${STAGE_DIR}/usr/share/icons/hicolor/scalable/apps/${PKG_NAME}.svg" <<'EOF'
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <rect x="8" y="20" width="112" height="88" rx="18" fill="#141824" stroke="#4dabf7" stroke-width="4"/>
  <polygon points="64,28 54,40 74,40" fill="#74c0fc"/>
  <rect x="22" y="52" width="38" height="10" rx="5" fill="#9fb1bc"/>
  <rect x="64" y="52" width="42" height="10" rx="5" fill="#ffe066"/>
  <rect x="28" y="72" width="72" height="8" rx="4" fill="#dee2e6" opacity="0.75"/>
  <rect x="36" y="88" width="56" height="7" rx="3.5" fill="#dee2e6" opacity="0.45"/>
</svg>
EOF

cat > "${STAGE_DIR}/DEBIAN/control" <<EOF
Package: ${PKG_NAME}
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: ${ARCH}
Depends: python3, python3-pyqt5, python3-pyaudio | pulseaudio-utils | alsa-utils
Recommends: python3-pip, pulseaudio-utils
Maintainer: Calebe Sucupira <calebesucupira.o@gmail.com>
Homepage: https://github.com/calebe-sucupira/teleprompter-legenda
Description: Teleprompter em legenda inteligente (HUD abaixo da webcam) com voz em PT-BR
 Exibe o roteiro em formato de legenda estilo karaokê no topo central da tela,
 logo abaixo da webcam, acompanhando a fala em tempo real e ignorando vícios
 de linguagem ou comentários espontâneos.
EOF

find "${STAGE_DIR}" -type d -exec chmod 0755 {} +
chmod 0755 "${STAGE_DIR}/usr/bin/${PKG_NAME}"
chmod 0644 "${STAGE_DIR}/DEBIAN/control"
chmod 0644 "${STAGE_DIR}/usr/share/${PKG_NAME}"/*.py
chmod 0644 "${STAGE_DIR}/usr/share/applications/${PKG_NAME}.desktop"
chmod 0644 "${STAGE_DIR}/usr/share/icons/hicolor/scalable/apps/${PKG_NAME}.svg"

dpkg-deb --build --root-owner-group "${STAGE_DIR}" "${DEB_FILE}"
echo "Pacote gerado em: ${DEB_FILE}"
