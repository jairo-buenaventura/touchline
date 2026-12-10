"""
cache_incremental.py
Memoria de "que archivos ya se procesaron", para no releer ni reescribir
todo el historico en cada corrida. Se guarda en .cache_incremental/ (ignorado
por git). Borrar esa carpeta fuerza un repaso completo.
"""
import hashlib
import json
import os
from pathlib import Path

CARPETA = Path(__file__).resolve().parent / ".cache_incremental"


def firma(ruta):
    """[mtime_ns, tamano] del archivo, o None si no existe."""
    try:
        s = os.stat(ruta)
    except OSError:
        return None
    return [s.st_mtime_ns, s.st_size]


def version_de(*archivos):
    """Si cambia el codigo que genera los datos, la memoria se descarta."""
    h = hashlib.sha1()
    for a in archivos:
        h.update(Path(a).read_bytes())
    return h.hexdigest()


def cargar(nombre, version):
    try:
        d = json.loads((CARPETA / nombre).read_text(encoding="utf-8"))
        if d.get("version") == version:
            return d["entradas"]
    except Exception:
        pass
    return {}


def guardar(nombre, version, entradas):
    CARPETA.mkdir(exist_ok=True)
    tmp = CARPETA / (nombre + ".tmp")
    tmp.write_text(json.dumps({"version": version, "entradas": entradas}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, CARPETA / nombre)
