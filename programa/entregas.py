"""Bandeja persistente. Solo se vuelve a adjuntar tras un fallo previo al envío."""
from pathlib import Path
import hashlib
import os
import uuid


def preparar(dev,ruta,chat,motivo,version,parada=None,prueba=False):
    q=dev.get("entrega_v55") if not prueba else None
    if q:
        if q["chat"]!=chat:
            raise ValueError("El destino cambió. Se conserva el envío para el chat original.")
        return q
    q=dict(id=uuid.uuid4().hex[:12],fase="archivo",chat=chat,version=version,motivo=motivo,
           parada=parada,intento=0,vence=0,ruta=str(ruta))
    origen=Path(ruta)
    if not prueba and origen.is_file():
        carpeta=origen.parent/".entregas"
        carpeta.mkdir(exist_ok=True)
        fijo=carpeta/("diag-"+q["id"]+".zip")
        datos=origen.read_bytes()
        with fijo.open("xb") as f:
            f.write(datos)
            f.flush()
            os.fsync(f.fileno())
        q.update(ruta=str(fijo),sha=hashlib.sha256(datos).hexdigest())
    if not prueba:
        dev["entrega_v55"]=q
    return q


def enviar(q,transporte,base,reg,captura,persistir,permitir=lambda:True):
    _estado.permitir=permitir
    _estado.pulsado=False
    if q["fase"]=="entregado":
        return "ok","Entrega ya registrada"
    fase=q["fase"]
    if q.get("sha") and fase=="archivo":
        if hashlib.sha256(Path(q["ruta"]).read_bytes()).hexdigest()!=q["sha"]:
            raise ValueError("Cambió la copia pendiente, se cancela el envío")
    q["intento"]+=1
    # Si el proceso cae durante un Enter, el próximo inicio solo verifica.
    q["fase"]="verificar_zip" if fase in ("archivo","verificar_zip") else "verificar_texto"
    persistir()
    txt="diagnóstico v"+q["version"]+" · "+q["id"]
    mensaje="diagnóstico IdleOn v"+q["version"]+" · "+q["id"]
    ruta=q["ruta"]
    if fase!="archivo":
        ruta=None
        mensaje=fase+"|"+Path(q["ruta"]).name
    res,det=transporte(base,q["chat"],ruta,mensaje,registro=reg,captura_ruta=captura,
                       ruta_imagen=None,mensaje_imagen=None,mensaje_version=txt)
    if pendiente_de_verificacion() and res not in ("ok","verificar_texto","solo_texto"):
        res="fallo_posible_duplicado"
    if res=="ok":
        q["fase"]="entregado"
    elif res in ("solo_texto","verificar_texto"):
        q["fase"]=res
    elif res!="fallo_posible_duplicado":
        q["fase"]=fase
    persistir()
    return res,det


def terminar(dev,q,vence,persistir):
    if not q or dev.get("entrega_v55") is not q:
        return
    if q["fase"]=="entregado":
        dev["ultima_entrega_v55"]=dict(id=q["id"],version=q["version"],intentos=q["intento"])
        dev.pop("entrega_v55")
        persistir()
        p=Path(q["ruta"])
        if q.get("sha") and p.name=="diag-"+q["id"]+".zip" and p.parent.name==".entregas":
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
    else:
        q["vence"]=vence
        persistir()


def comprobar(mensaje,txt,visible,enviar):
    # Solo se consulta una conversación cuyo encabezado ya se validó.
    fase,_,nombre=mensaje.partition("|")
    if fase not in ("verificar_zip","verificar_texto","solo_texto"):
        return "fallo_posible_duplicado","Falta el identificador del envío"
    if fase=="verificar_zip" and not visible(nombre):
        return "fallo_posible_duplicado","Archivo sin confirmar. Solo se vuelve a comprobar."
    if visible(txt):
        return "ok","Archivo y texto confirmados"
    if fase!="solo_texto":
        return "verificar_texto","ZIP localizado. Texto sin confirmar, sin duplicar."
    try:
        ok,det=enviar()
    except Exception as exc:
        return "verificar_texto",str(exc)
    return ("ok" if ok else "verificar_texto" if "INCIERTO" in det else "solo_texto"),det


# Los transportes se ejecutan de forma síncrona en el hilo de su envío.
from threading import local
_estado=local()


def marcar_pulsacion():
    if not getattr(_estado,"permitir",lambda:True)():
        return False
    _estado.pulsado=True
    return True


def pendiente_de_verificacion():
    return getattr(_estado,"pulsado",False)
