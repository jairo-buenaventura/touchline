#!/usr/bin/env python3
"""Apunta las dos tareas programadas de touchline al disco virtual. No las activa."""
import plistlib, shutil
from pathlib import Path

HOME = Path.home()
REPO = "/Volumes/Touchline/touchline"
AGENTES = HOME / "Library/LaunchAgents"
RESPALDO = HOME / "touchline_respaldo_plists"
LOGS = HOME / "Library/Logs/touchline"
MONTAR = HOME / "touchline_montar.sh"

SCRIPT = f"""#!/bin/bash
# Abre el disco virtual de touchline (si hace falta) y ejecuta el comando recibido.
IMG="/Volumes/WD_JAIRO6TB/Touchline.sparsebundle"
if [ ! -d "{REPO}" ]; then
  if [ ! -d "$IMG" ]; then
    echo "$(date): el disco WD_JAIRO6TB no esta conectado" >&2
    exit 1
  fi
  /usr/bin/hdiutil attach "$IMG" >&2
fi
if [ ! -d "{REPO}" ]; then
  echo "$(date): no se pudo abrir el disco virtual" >&2
  exit 1
fi
cd "{REPO}" || exit 1
exec "$@"
"""

COMANDOS = {
    "descargadiaria": ["/bin/bash", f"{REPO}/automatizacion/descarga_diaria.sh"],
    "localhost": ["/opt/homebrew/bin/python3", "-m", "http.server", "8000",
                  "--bind", "127.0.0.1", "--directory", REPO],
}

RESPALDO.mkdir(exist_ok=True)
LOGS.mkdir(parents=True, exist_ok=True)
MONTAR.write_text(SCRIPT)
MONTAR.chmod(0o755)

for nombre, comando in COMANDOS.items():
    ruta = AGENTES / f"com.touchline.{nombre}.plist"
    copia = RESPALDO / ruta.name
    if not copia.exists():
        shutil.copy2(ruta, copia)
    with ruta.open("rb") as f:
        d = plistlib.load(f)
    d["ProgramArguments"] = ["/bin/bash", str(MONTAR)] + comando
    d.pop("WorkingDirectory", None)
    d["StandardOutPath"] = str(LOGS / f"{nombre}.out.log")
    d["StandardErrorPath"] = str(LOGS / f"{nombre}.err.log")
    with ruta.open("wb") as f:
        plistlib.dump(d, f)
    print("OK", ruta.name)
print("Listo. Respaldo en", RESPALDO)
