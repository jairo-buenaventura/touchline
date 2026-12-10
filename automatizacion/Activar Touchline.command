#!/bin/bash
# Doble clic despues de volver a conectar el WD.
U=$(id -u)
for t in localhost descargadiaria; do
  launchctl bootout gui/$U "$HOME/Library/LaunchAgents/com.touchline.$t.plist" 2>/dev/null
  sleep 1
  launchctl bootstrap gui/$U "$HOME/Library/LaunchAgents/com.touchline.$t.plist" && echo "Activada: $t"
done
sleep 8
curl -sfI http://localhost:8000/index.html >/dev/null && echo "Touchline listo en http://localhost:8000" || echo "La pagina todavia no responde."
