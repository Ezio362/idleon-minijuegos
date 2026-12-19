"""Cancelar las acciones pendientes antes de volver a emitir entradas."""
from threading import RLock
lock = RLock()

def token(app):
    return getattr(app,"_generacion",0)

def cancelar(app,detener=False):
    with lock:
        app._generacion=token(app)+1
        if detener:
            app.running=False
        app._soltar_mouse()

def vigente(app,g):
    return (token(app)==g and getattr(app,"running",False) and app.estado!="pausa"
            and not any(getattr(app,k,False) for k in
                        ("_dev_enviando","_cerrado","_admin_bloqueo_clics","_cambio_version")))

def pulsar(app,gen,control,tecla,pos=None):
    with lock:
        if not vigente(app,gen):
            return False
        if getattr(app,"_ventana_hwnd",None) and not app._ventana_enfocada():
            return False
        if pos is not None and any(abs(x-y)>3 for x,y in zip(control.position,pos)):
            return False
        control.press(tecla)
        if pos is not None:
            app._mouse_down=True
        else:
            app._ctrl_abajo=True
        return True


def geometria(app,anterior):
    import os
    if os.name!="nt":
        return anterior==getattr(app,"_ventana",None)
    if not anterior or not app._ventana_enfocada():
        return False
    try:
        app._ultima_revision_ventana=0
        app._actualizar_ventana(app._mon)
        return anterior==app._ventana and app._ventana_enfocada()
    except Exception:
        return False
