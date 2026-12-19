"""Ejecutar desde un repositorio o un respaldo extraído. No usa la red."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def comprobar(raiz):
    manifest=json.loads((raiz/"version.json").read_text(encoding="utf-8"))
    programa=raiz/"programa"
    nombres=set()
    for f in manifest["archivos"]:
        ruta=raiz/f["ruta_repo"]
        nombre=f["destino"]
        if (ruta.resolve()!=(programa/nombre).resolve() or nombre in nombres or
                not ruta.resolve().is_relative_to(programa.resolve())):
            raise ValueError("Destino no válido "+nombre)
        nombres.add(nombre)
        if hashlib.sha256(ruta.read_bytes()).hexdigest()!=f["sha256"]:
            raise ValueError("SHA-256 incorrecto en "+nombre)
    principal=programa/"idleon_minijuegos.py"
    if 'PROGRAMA_VERSION = "{}"'.format(manifest["version"]) not in principal.read_text(encoding="utf-8"):
        raise ValueError("El programa y el manifiesto declaran versiones distintas")
    print(manifest["version"],len(nombres),"archivos verificados",flush=True)
    return principal


if __name__=="__main__":
    raiz=Path(__file__).resolve().parent.parent
    programa=comprobar(raiz)
    pruebas=raiz/"pruebas"
    with tempfile.TemporaryDirectory() as td:
        entorno=dict(os.environ,IDLEON_EXE=str(Path(td)/"test.exe"),PYTHONDONTWRITEBYTECODE="1",
                     PYTHONUTF8="1",PYTHONIOENCODING="utf-8")
        for semilla in ("0","2"):
            subprocess.run([sys.executable,str(pruebas/"regresion.py"),str(programa)],
                           env=dict(entorno,PYTHONHASHSEED=semilla),cwd=td,check=True)
        subprocess.run([sys.executable,str(pruebas/"integracion.py"),"-v"],env=entorno,cwd=td,check=True)
    print("Revisión terminada. Las pruebas virtuales no acreditan una partida real en Windows.")
