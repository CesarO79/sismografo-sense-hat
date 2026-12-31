#!/usr/bin/env bash
# Instala el sismógrafo como servicio que arranca al encender la Raspberry Pi.
set -euo pipefail

CARPETA="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICIO="sismografo"
UNIDADES="$HOME/.config/systemd/user"

if ! /usr/bin/python3 -c "import sense_hat" 2>/dev/null; then
    echo "Falta la librería del Sense HAT. Instálala, reinicia y repite:"
    echo "  sudo apt update && sudo apt install sense-hat"
    exit 1
fi

mkdir -p "$UNIDADES"
cat > "$UNIDADES/$SERVICIO.service" <<UNIDAD
[Unit]
Description=Sismógrafo casero con Sense HAT
StartLimitIntervalSec=0

[Service]
ExecStart=/usr/bin/python3 -u "$CARPETA/sismografo.py"
Restart=always
RestartSec=15

[Install]
WantedBy=default.target
UNIDAD

loginctl enable-linger "$(id -un)"   # Arranca sin iniciar sesión
systemctl --user daemon-reload
systemctl --user enable "$SERVICIO"
systemctl --user restart "$SERVICIO"
echo "Listo. Abre http://localhost:8081 en la Raspberry Pi"
