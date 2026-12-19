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


def paso_mineria(funcion):
    from functools import wraps

    @wraps(funcion)
    def paso(app,*args,**kwargs):
        with lock:
            if getattr(app,"_ocupada_mineria",False) or not vigente(app,token(app)):
                return False
            app._ocupada_mineria=True
        try:
            return funcion(app,*args,**kwargs)
        finally:
            with lock:
                app._ocupada_mineria=False
                pendiente=getattr(app,"_fin_pendiente",None)
                app._fin_pendiente=None
            if pendiente:
                app._terminar_mineria(pendiente)
    return paso


def cierre_mineria(funcion):
    from functools import wraps

    @wraps(funcion)
    def cerrar(app,razon):
        with lock:
            if getattr(app,"_cerrando_mineria",False):
                return
            if getattr(app,"_ocupada_mineria",False):
                if not getattr(app,"_fin_pendiente",None) or not app.running:
                    app._fin_pendiente=razon
                return
            app._cerrando_mineria=True
            app._ocupada_mineria=True
        try:
            return funcion(app,razon)
        finally:
            with lock:
                app._ocupada_mineria=False
                app._cerrando_mineria=False
    return cerrar
