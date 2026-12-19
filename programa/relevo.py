"""Solo el proceso nuevo adquiere el mutex del juego. El supervisor espera su señal."""
import os
import subprocess
import sys
import time
import json
import uuid
from pathlib import Path


def lanzar(script,carpeta,arrancar,cambios):
    marca=uuid.uuid4().hex
    proceso=subprocess.Popen([sys.executable,str(Path(script).with_name("relevo.py")),
             script,marca,"1" if arrancar else "0"],cwd=carpeta,stdin=subprocess.PIPE)
    proceso.stdin.write(json.dumps(cambios).encode())
    proceso.stdin.close()


def confirmar(carpeta):
    marca=os.getenv("IDLEON_RELEVO","")
    if len(marca)==32 and all(c in "0123456789abcdef" for c in marca):
        (Path(carpeta)/(".inicio-"+marca)).write_text("listo",encoding="ascii")


def supervisar(script,marca,arrancar,cambios):
    import desarrollo
    carpeta=Path(script).resolve().parent
    flag=Path.cwd()/(".inicio-"+marca)
    orden=[sys.executable,script,"--relevo"]+(["--dev-autoarranque"] if arrancar=="1" else [])
    proc=subprocess.Popen(orden,env=dict(os.environ,IDLEON_RELEVO=marca))
    for _ in range(300):
        if flag.is_file():
            flag.unlink(missing_ok=True)
            return
        if proc.poll() is not None:
            break
        time.sleep(.2)
    # No reemplazar archivos bajo un proceso vivo si el arranque es lento.
    if proc.poll() is None:
        informe={"aviso":"Inicio sin señal en 60 s. Proceso activo, se conservan los archivos."}
    else:
        ok,fallidos=desarrollo.restaurar_respaldo(str(carpeta),cambios)
        informe={"restaurados":ok,"fallidos":fallidos}
    Path("relevo-resultado.json").write_text(json.dumps(informe,ensure_ascii=False),encoding="utf-8")
    if informe.get("restaurados") and not informe["fallidos"]:
        subprocess.Popen([sys.executable,script])


if __name__=="__main__" and len(sys.argv)==4:
    supervisar(*sys.argv[1:],json.loads(sys.stdin.buffer.read()))
