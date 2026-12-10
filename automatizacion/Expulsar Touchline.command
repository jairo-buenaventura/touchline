#!/bin/bash
# Doble clic: detiene touchline y expulsa de forma segura el disco.
if pgrep -f "descarga_diaria.sh|actualizar_todo.py|generar_dashboards" >/dev/null; then
  echo "Hay una descarga en curso. NO se expulsa nada. Intenta cuando termine."
  exit 1
fi
U=$(id -u)
for t in descargadiaria localhost; do
  launchctl bootout gui/$U "$HOME/Library/LaunchAgents/com.touchline.$t.plist" 2>/dev/null
done
sleep 3
cd /
if [ -d /Volumes/Touchline ] && ! diskutil eject /Volumes/Touchline; then
  echo "No se pudo expulsar Touchline (cierra VS Code u otros programas que lo usen)."
  for t in descargadiaria localhost; do launchctl bootstrap gui/$U "$HOME/Library/LaunchAgents/com.touchline.$t.plist"; done
  exit 1
fi
if diskutil eject /Volumes/WD_JAIRO6TB; then
  echo "Listo: ya puedes desconectar el disco."
else
  echo "Touchline quedo expulsado, pero el WD sigue en uso. No lo desconectes todavia."
fi
