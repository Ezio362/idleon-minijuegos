"""Demostraciones voluntarias dentro de la ventana de IdleOn.

Las posiciones se refieren al contenido del juego (960 x 573). El nombre
de un recurso y su lugar forman un perfil. Una marca de trabajo nunca
se convierte en una orden de clic.
"""
import ctypes
from ctypes import wintypes
import re
import time
import cv2
import numpy as np
import entrada

CLAVE = "ensenanza_local_v59"
MINIMO = 2
NOMBRES = {"minar":"mena", "talar":"árbol"}


def nombre(texto, familia, api):
    if not texto.strip():
        return ""
    n = api._normalizar_tipo_recurso(texto)
    if not re.fullmatch(r"[A-ZÁÉÍÓÚÜÑ0-9][A-ZÁÉÍÓÚÜÑ0-9 '-]{0,37}", n):
        raise ValueError("Escribe el nombre que aparece en el juego.")
    if api._familia_recurso(n) == "recurso":
        n += " LOG" if familia == "talar" else " ORE"
    if api._familia_recurso(n) != familia:
        raise ValueError("El nombre y la actividad son distintos. Revisa el recurso.")
    return n


def distancia(h1, h2):
    if not h1 or not h2 or len(h1)!=len(h2):
        return 100.
    return sum(abs(a-b) for a,b in zip(h1,h2))/len(h1)


def perfiles(app):
    return (getattr(app,"cfg",{}) or {}).get(CLAVE,[])


def ficha(app, huella, recurso=None, familia=None):
    candidatos = []
    for p in perfiles(app):
        if familia and p["familia"]!=familia:
            continue
        if recurso and p["recurso"] and recurso!=p["recurso"]:
            continue
        d=distancia(huella,p["huella"])
        if d<=.24:
            candidatos.append((d,p))
    candidatos.sort(key=lambda e:e[0])
    if not candidatos:
        return None
    if len(candidatos)>1 and candidatos[1][0]-candidatos[0][0]<.05:
        return None  # No adivinar el recurso si dos lugares se parecen.
    return candidatos[0][1]


def resumen(app):
    lista=perfiles(app)
    return dict(lugares=len(lista), marcas=sum(len(p["marcas"]) for p in lista),
                ejemplos=sum(len(p["ejemplos"]) for p in lista),
                listos=sum(bool(p["recurso"]) and len(p["ejemplos"])>=MINIMO for p in lista),
                descartes=getattr(app,"_ejemplos_descartados",0))


def vigente(app):
    p=app._perfil_actual() or {}
    return ficha(app, getattr(app,"_ultima_huella",None), p.get("recurso"), p.get("familia"))


def aviso(app):
    if not (getattr(app,"running",False) and getattr(app,"_mineria_activa",False)
            and app.estado=="cooldown" and app._mineria_inv_abierto is False
            and not any(getattr(app,k,False) for k in ("_contexto_candidato","_talentos_abierto",
                    "_mineria_sin_foco","_dev_enviando","_cerrado","_cambio_version"))
            and getattr(app,"_ultima_huella",None) and app._hacer().get("minar")):
        return ""
    p=vigente(app)
    actual=app._perfil_actual() or {}
    if p is None:
        if (actual.get("recogida") or {}).get("verificados",0)>=2:
            return ""
        zona={"minar":"la mena","talar":"el árbol"}.get(actual.get("familia"),"el árbol o la mena")
        return "Necesito tu clic en "+zona+" · Pulsa Enseñar"
    if len(p["ejemplos"])<MINIMO:
        objeto="tronco" if p["familia"]=="talar" else "mineral"
        return f'Necesito tu clic en un {objeto} del suelo · {len(p["ejemplos"])}/{MINIMO} · Pulsa Enseñar'
    return ""


def actualizar_aviso(app):
    widget=getattr(app,"_aviso_ensenanza",None)
    if widget is None:
        return
    mensaje=aviso(app)
    if mensaje!=getattr(app,"_texto_ensenanza",""):
        app._texto_ensenanza=mensaje
        if mensaje:
            widget.configure(text=mensaje)
            widget.pack(fill="x",before=app._fila_actividades,pady=(2,3))
        else:
            widget.pack_forget()


def escala(frame):
    h,w=frame.shape[:2]
    k=min(w/960.,h/573.)
    return k,round((w-960*k)/2.),round((h-573*k)/2.)


def lienzo(frame):
    k,dx,dy=escala(frame)
    trozo=frame[round(dy):round(dy+573*k),round(dx):round(dx+960*k)]
    return cv2.resize(trozo,(960,573),interpolation=cv2.INTER_AREA if k>=1 else cv2.INTER_LINEAR)


def coords(frame, pos):
    k,dx,dy=escala(frame)
    return round((pos[0]-dx)/k),round((pos[1]-dy)/k)


def marcar(app, huella, familia, recurso, pos):
    p=ficha(app,huella,recurso,familia)
    if p is None:
        lista=app.cfg.setdefault(CLAVE,[])
        if len(lista)>=40:
            raise ValueError("Hay 40 lugares guardados. Borra uno antes de continuar.")
        p=dict(huella=list(huella),familia=familia,recurso=recurso,marcas=[],ejemplos=[])
        lista.append(p)
    if recurso:
        p["recurso"]=recurso
    puntos=p["marcas"]
    if not any(abs(x-pos[0])<10 and abs(y-pos[1])<12 for x,y in puntos):
        puntos.append(list(pos))
        del puntos[:-12]
    app._persistir()
    return p


def patron(e):
    return np.array(e["gris"],np.uint8).reshape(e["alto"],e["ancho"])


def buscar_en(zona,e,umbral=.8):
    # La textura se guarda cuantizada, sin los fotogramas completos.
    a=patron(e)
    h,w=a.shape
    if zona.shape[0]<h or zona.shape[1]<w or a.std()<10:
        return []
    g=cv2.cvtColor(zona,cv2.COLOR_RGB2GRAY)
    correl=cv2.matchTemplate(g,a,cv2.TM_CCOEFF_NORMED)
    hallados=[]
    for _ in range(8):
        _,v,_,(x,y)=cv2.minMaxLoc(correl)
        if v<umbral:
            break
        correl[max(0,y-h//2):y+h//2+1,max(0,x-w//2):x+w//2+1]=-1
        color=zona[y:y+h,x:x+w].mean(axis=(0,1))
        if max(abs(color-np.array(e["color"])))<35:
            hallados.append((x+w//2,y+h//2,round(float(v),3)))
    return hallados


def extraer(antes, despues, tarde, pos):
    """Aislar solo lo que desapareció en DOS imágenes posteriores estables."""
    x,y=pos
    if not (38<=x<922 and 50<=y<=477):
        raise ValueError("Haz clic en el objeto que está en el suelo, lejos de los botones.")
    a,b,c=[img[y-30:y+31,x-37:x+38] for img in (antes,despues,tarde)]
    def cambio(i,j):
        return cv2.absdiff(i,j).max(axis=2)>35
    persiste=(cambio(a,b)&cambio(a,c)&~cambio(b,c)).astype(np.uint8)
    mascara=cv2.morphologyEx(persiste,cv2.MORPH_CLOSE,np.ones((3,3),np.uint8))
    _,_,cajas,_=cv2.connectedComponentsWithStats(mascara,8)
    # Dos piezas vecinas pueden formar un solo contorno de cambio. Para
    # oro, separar el icono alrededor del clic antes de medir lo que falta.
    import recogida
    oro=next(((i,j) for i,j,_ in recogida.iconos_oro(a,True)
              if abs(i-37)<=7 and abs(j-30)<=7),None)
    if oro:
        ox,oy=oro
        if any(any(abs(i-ox)<=6 and abs(j-oy)<=10
                   for i,j,_ in recogida.iconos_oro(im,True)) for im in (b,c)):
            raise ValueError("El mineral sigue visible. Espera a que se pueda recoger.")
        iz,arr=ox-9,oy-8
        cajas=[[iz,arr,18,17,int(persiste[arr:arr+17,iz:iz+18].sum())]]
    else:
        cajas=cajas[1:].tolist()
    for iz,arr,w,h,area in sorted(cajas,key=lambda r:-r[4]):
        if not (9<=w<=52 and 8<=h<=34 and area>=54 and area/(w*h)>.22
                and iz+1<=37<iz+w-1 and arr+1<=30<arr+h-1):
            continue
        rec=a[arr:arr+h,iz:iz+w]
        gris=cv2.cvtColor(rec,cv2.COLOR_RGB2GRAY)
        if gris.std()<14 or (gris>110).mean()<.14:
            continue
        e=dict(ancho=w,alto=h,gris=((gris//8)*8+4).flatten().tolist(),
               color=np.rint(rec.mean(axis=(0,1))).astype(int).tolist(),
               x=x+iz+w//2-37,y=y+arr+h//2-30)
        if any(any(abs(i-(iz+w//2))<=8 and abs(j-(arr+h//2))<=10
                   for i,j,_ in buscar_en(img,e,.67)) for img in (b,c)):
            continue
        libre=cv2.cvtColor(c[arr:arr+h,iz:iz+w],cv2.COLOR_RGB2GRAY)
        e["fondo"]=((libre//8)*8+4).flatten().tolist()
        e["oro"]=bool(oro)
        return e
    raise ValueError("No distinguí una recogida. Espera a que el objeto esté quieto y haz clic en su centro.")


def guardar(app,p,ejemplo,recurso,fuente):
    if not recurso or (p["recurso"] and recurso!=p["recurso"]):
        raise ValueError("Necesito el nombre del mismo recurso antes de aprender.")
    if fuente not in ("aviso","usuario"):
        raise ValueError("Falta confirmar la recogida.")
    if ejemplo.get("oro") and recurso!="GOLD ORE":
        raise ValueError("El icono parece oro. Revisa el nombre del recurso.")
    anteriores=p["ejemplos"]
    if len(anteriores)>=MINIMO:
        raise ValueError("Esta zona ya tiene los dos ejemplos.")
    if anteriores:
        ref=anteriores[0]
        a=patron(ref)
        b=cv2.resize(patron(ejemplo),(a.shape[1],a.shape[0]))
        if (max(abs(x-y) for x,y in zip(ref["color"],ejemplo["color"]))>40
                or cv2.matchTemplate(a,b,cv2.TM_CCOEFF_NORMED)[0,0]<.45):
            raise ValueError("El objeto se ve distinto. Recoge otro del mismo tipo.")
    p["recurso"]=recurso
    ejemplo["fuente"]=fuente
    anteriores.append(ejemplo)
    app._persistir()


def coincidencias(region,e):
    if not e.get("oro"):
        return buscar_en(region,e,.77)
    # En piezas de oro solapadas, el borde de una pieza vecina cambia
    # parte del patrón. Exigir el contorno de oro además de los ejemplos.
    import recogida
    encontrados=[]
    for i,j,conf in recogida.iconos_oro(region, True):
        muestra=region[j-8:j+9,i-9:i+9]
        if max(abs(muestra.mean(axis=(0,1))-e["color"]))>32:
            continue
        gris=cv2.cvtColor(muestra,cv2.COLOR_RGB2GRAY)
        similitud=float(cv2.matchTemplate(gris,patron(e),cv2.TM_CCOEFF_NORMED)[0,0])
        if similitud>=.50:
            encontrados.append((i,j,conf))
    return encontrados


def solapa_marca(p,u,v,mapa,e):
    if not any(abs(u-x0)<16 and abs(v-y0)<18 for x0,y0 in p["marcas"]):
        return False
    # Una pieza puede caer sobre la propia veta. El fondo que quedó tras
    # recogerla es una referencia negativa. Nunca actuar solo por la marca.
    if not e.get("fondo"):
        return True
    h,w=e["alto"],e["ancho"]
    x,y=u-w//2,v-h//2
    parche=mapa[y:y+h,x:x+w]
    if parche.shape[:2]!=(h,w):
        return True
    gris=cv2.cvtColor(parche,cv2.COLOR_RGB2GRAY).astype(np.int16)
    fondo=np.array(e["fondo"],np.int16).reshape(h,w)
    return bool((np.abs(gris-fondo)>30).mean()<.20)


def detectar(app,norm,sx,sy,t,huella,descriptor,zona,punto=None):
    """Solo las parejas de ejemplos del mismo recurso pueden proponer clics."""
    if not perfiles(app):
        return None
    perfil=app._perfil_actual() or {}
    p=ficha(app,huella(norm),perfil.get("recurso"),perfil.get("familia"))
    if p is None:
        return None
    if (not p["recurso"] or p["recurso"]!=perfil.get("recurso")
            or len(p["ejemplos"])<MINIMO or app._contexto_candidato
            or app._mineria_inv_abierto is not False):
        return []
    k,dx,dy=escala(norm)
    mapa=lienzo(norm)
    altura,ancho=norm.shape[:2]
    opciones=[]
    for i,e in enumerate(p["ejemplos"]):
        if punto:
            x,y=coords(norm,punto)
            rx,ry=38,32
        else:
            x,y=e["x"],e["y"]
            rx,ry=168,85
        iz,arr=max(0,x-rx),max(0,y-ry)
        region=mapa[arr:min(490,y+ry),iz:min(950,x+rx)]
        for u,v,conf in coincidencias(region,e):
            u+=iz
            v+=arr
            if solapa_marca(p,u,v,mapa,e):
                continue
            if not any(abs(u-e0["x"])<=142 and abs(v-e0["y"])<=64 for e0 in p["ejemplos"]):
                continue
            if punto and (abs(u-x)>3 or abs(v-y)>6):
                continue
            # El objeto debe seguir siendo visible para ambos ejemplos.
            for a in opciones:
                if abs(a[0]-u)<=4 and abs(a[1]-v)<=6:
                    a[2].add(i)
                    a[3]=max(a[3],conf)
                    break
            else:
                opciones.append([u,v,{i},conf,e])
    resultados=[]
    for u,v,indices,conf,e in opciones:
        if len(indices)<2 or (not e.get("oro") and conf<.83):
            continue
        cx,cy=round(dx+u*k),round(dy+v*k)
        if zona(cx,cy,ancho,altura,panel_chat=getattr(app,"_mineria_panel_chat",False)):
            continue
        w,h=round(e["ancho"]*k),round(e["alto"]*k)
        resultados.append(dict(x=cx*sx,y=cy*sy,caja=[cx-w//2,cy-h//2,w,h],
              confianza=conf,fuente="demostracion",tipo="log" if p["familia"]=="talar" else p["recurso"],
              descriptor=descriptor(e["color"],e["ancho"],e["alto"],.8),
              clicable=False,solapados=1))
    return resultados


def aviso_nuevo(app,api,antes,despues,tarde,familia,esperado):
    def leer(img):
        valores={}
        for a in app._leer_avisos(img)[0]:
            if a["tipo"]!="EXP":
                n=api._normalizar_tipo_recurso(a["tipo"])
                valores[n]=valores.get(n,0)+a["cantidad"]
        return valores
    previo=leer(antes)
    nuevos={n for img in (despues,tarde) for n,k in leer(img).items()
            if k>previo.get(n,0) and api._familia_recurso(n) in NOMBRES}
    if not nuevos:
        return ""
    if len(nuevos)!=1:
        raise ValueError("Aparecieron varios recursos. Recoge solo uno por vez.")
    n=nuevos.pop()
    if api._familia_recurso(n)!=familia or (esperado and esperado!=n):
        raise ValueError("El aviso del juego corresponde a otro recurso. Revisa la marca.")
    return n


def validar(app,api,frame,pos):
    import recogida
    x,y=pos
    h,w=frame.shape[:2]
    if (not (0<=x<w and 0<=y<h) or api._motivo_zona_prohibida_mineria(
            x,y,w,h,panel_chat=api._panel_chat_juego_abierto(frame))):
        raise ValueError("Esa zona está protegida. Haz clic solo dentro del mapa.")
    if recogida.panel_talentos(frame) or app._minijuego_en_pantalla(frame)[0]:
        raise ValueError("Vuelve al mapa de trabajo y cierra los paneles antes de enseñar.")
    if (app._buscar_plantilla(frame,"balon") or app._buscar_plantilla(frame,"dardos")):
        raise ValueError("Cierra ITEMS y vuelve a intentarlo.")


def comparar(app,api,p,imagenes,pos):
    antes,despues,tarde=imagenes
    if any(im.shape!=antes.shape or distancia(api._huella_escena(im),p["huella"])>.24
           for im in imagenes):
        raise ValueError("Cambió el lugar o la ventana. Señala otra vez el árbol o la mena.")
    for im in (antes,tarde):
        validar(app,api,im,pos)
    a,b,c=map(lienzo,imagenes)
    # Rechazar desplazamientos del escenario aunque el patrón global se parezca.
    for img in (b,c):
        if (cv2.absdiff(a[55:470],img[55:470]).max(axis=2)>35).mean()>.085:
            raise ValueError("Se movió el mapa. Recoge el objeto cuando se estabilice.")
    ejemplo=extraer(a,b,c,coords(antes,pos))
    recurso=aviso_nuevo(app,api,antes,despues,tarde,p["familia"],p["recurso"])
    return ejemplo,recurso


class VentanaJuego:
    """Lectura temporal y limitada al juego visible durante una demostración."""
    def __init__(self,app):
        import mss
        self.app=app
        self.u=ctypes.windll.user32
        self.sct=getattr(mss,"MSS",mss.mss)()
        try:
            app._ultima_revision_ventana=0
            app._actualizar_ventana(self.sct.monitors[0])
            self.hwnd=getattr(app,"_ventana_hwnd",None)
            self.rect=app._ventana
            if not self.hwnd or not self.rect or not app._activar_ventana_juego():
                raise ValueError("Deja IdleOn visible y vuelve a pulsar el botón de enseñanza.")
            self.comprobar()
        except Exception:
            self.cerrar()
            raise

    def cerrar(self):
        if self.sct:
            self.sct.close()
            self.sct=None

    def comprobar(self):
        r=wintypes.RECT()
        if (not self.app._ventana_enfocada() or self.hwnd!=self.app._ventana_hwnd
                or self.u.IsIconic(self.hwnd)
                or not self.u.GetWindowRect(self.hwnd,ctypes.byref(r))
                or (r.left,r.top,r.right-r.left,r.bottom-r.top)!=self.rect):
            raise ValueError("Se perdió el foco o cambió la ventana. Selecciona otra vez qué enseñar.")

    def foto(self):
        self.comprobar()
        img=np.asarray(self.sct.grab(dict(zip(("left","top","width","height"),self.rect))))
        self.comprobar()
        return np.ascontiguousarray(img[:,:,:3][:,:,::-1])

    def click(self):
        self.comprobar()
        p=wintypes.POINT()
        if not self.u.GetCursorPos(ctypes.byref(p)):
            return None
        x0,y0,w,h=self.rect
        x,y=p.x-x0,p.y-y0
        if not (0<=x<w and 0<=y<h):
            return None
        if self.u.GetAncestor(self.u.WindowFromPoint(p),2)!=self.hwnd:
            return None
        return (x,y) if self.u.GetAsyncKeyState(1)&0x8000 else None


def cerrar(app):
    sesion=getattr(app,"_ensenando",None)
    if sesion is not None:
        sesion.cerrar()


def abrir(app,api):
    if getattr(app,"_ensenando",None) is not None:
        app._ensenando.panel.lift()
        return
    if app._enviando() or getattr(app,"_cambio_version",False) or getattr(app,"_actualizando_manual",False):
        app._set_status("Espera a que termine la actualización o el envío.")
        return
    if app.running:
        app.toggle("boton")
    if app.running:
        return
    entrada.cancelar(app,True)
    app._pausa_manual_en_corrida=True
    app._ensenando=Sesion(app,api)


class Sesion:
    def __init__(self,app,api):
        import tkinter as tk
        self.app,self.api=app,api
        self.gen=entrada.token(app)
        self.vista=self.tarea=self.pendiente=None
        self.ficha=vigente(app)
        self.panel=tk.Toplevel(app.root)
        w=self.panel
        w.title("Enseñar a minar o talar")
        w.protocol("WM_DELETE_WINDOW",self.cerrar)
        w.transient(app.root)
        w.configure(bg="#101822",padx=15,pady=15)
        ancho=max(320,min(556,app.root.winfo_width()-40))
        w.geometry(f"+{max(0,app.root.winfo_rootx()+10)}+{max(0,app.root.winfo_rooty()+42)}")
        def etiqueta(texto,color,tam=11):
            ob=tk.Label(w,text=texto,font=("Segoe UI",tam,"bold"),fg=color,bg="#101822",
                        wraplength=ancho,justify="left",anchor="w")
            ob.pack(fill="x",pady=(0,7))
            return ob
        etiqueta("Enseñar a Minar/Talar  ·  Automatización en pausa","#7dd3fc",12)
        etiqueta("Haz clic en IdleOn solo cuando aparezca la indicación. F9 cancela y deja todo en pausa.","#d6e4ef",10)
        self.estado=etiqueta("","#facc15",13)
        self.progreso=etiqueta("","#80e9aa")
        etiqueta("Recurso del juego, por ejemplo GOLD ORE u OAK LOG. Puedes dejarlo vacío si el juego muestra el nombre.","#c3ceda",10)
        actual=app._perfil_actual() or {}
        self.inicial=(self.ficha or actual).get("recurso") or ""
        self.campo=tk.StringVar(value=self.inicial)
        tk.Entry(w,textvariable=self.campo,font=("Segoe UI",12),fg="#eef9ff",
                 bg="#1b2b40",insertbackground="white").pack(fill="x",ipady=5,pady=(0,9))
        def fila():
            f=tk.Frame(w,bg="#101822")
            f.pack(fill="x",pady=3)
            return f
        def boton(f,t,func,bg="#254460"):
            tk.Button(f,text=t,command=func,bg=bg,fg="white",activebackground="#306087",
                      activeforeground="white",relief="flat",padx=5,pady=6,
                      font=("Segoe UI",10,"bold")).pack(side="left",fill="x",expand=True,padx=2)
        primera=fila()
        boton(primera,"Mena",lambda:self.armar("minar"))
        boton(primera,"Árbol",lambda:self.armar("talar"))
        boton(primera,"Recoger",lambda:self.armar("objeto"),"#166455")
        self.confirmar=fila()
        boton(self.confirmar,"Sí, lo recogí",self.aceptar,"#196440")
        boton(self.confirmar,"Descartar",self.descartar)
        self.confirmar.pack_forget()
        self.final=fila()
        boton(self.final,"Borrar este lugar",self.borrar)
        boton(self.final,"Terminar en pausa",self.cerrar)
        self.indicar("Selecciona Mena o Árbol para marcar el lugar. Si ya lo marcaste, pulsa Recoger.")

    def indicar(self,mensaje):
        p=self.ficha
        contador=("Aún no hay una marca en este lugar." if not p else
           f'{p["recurso"] or NOMBRES[p["familia"]]} · {len(p["marcas"])} marcas · {len(p["ejemplos"])}/{MINIMO} recogidas')
        self.estado.configure(text=mensaje)
        self.progreso.configure(text=contador)

    def cancelar_lectura(self):
        if self.tarea is not None:
            self.panel.after_cancel(self.tarea)
            self.tarea=None
        if self.vista is not None:
            self.vista.cerrar()
            self.vista=None
        self.previa=self.posterior=self.pendiente=None
        self.confirmar.pack_forget()

    def cerrar(self):
        self.cancelar_lectura()
        self.app._ensenando=None
        self.panel.destroy()

    def activa(self):
        return (self.app._ensenando is self and not self.app.running and
                entrada.token(self.app)==self.gen and not self.app._enviando()
                and not getattr(self.app,"_cambio_version",False) and not getattr(self.app,"_cerrado",False))

    def descartar(self):
        self.cancelar_lectura()
        self.indicar("Ejemplo descartado. Pulsa Recoger cuando veas otro objeto.")

    def borrar(self):
        from tkinter import messagebox
        self.cancelar_lectura()
        if self.ficha and messagebox.askyesno("Borrar marcas y ejemplos",
             "¿Borrar solo lo que enseñaste en este lugar para este recurso?",parent=self.panel):
            perfiles(self.app).remove(self.ficha)
            self.ficha=None
            self.app._persistir()
            self.campo.set("")
            self.indicar("Se borraron esas demostraciones. Puedes volver a marcar el lugar.")

    def armar(self,modo):
        self.cancelar_lectura()
        if not self.activa():
            return
        try:
            if modo=="objeto" and not self.ficha:
                raise ValueError("Primero elige Mena o Árbol y señala el lugar.")
            if modo=="objeto" and len(self.ficha["ejemplos"])>=MINIMO:
                raise ValueError("Ya aprendí este recurso. Termina la enseñanza y pulsa F8.")
            self.modo=modo
            self.familia=self.ficha["familia"] if modo=="objeto" else modo
            if (modo!="objeto" and self.campo.get()==self.inicial
                    and self.api._familia_recurso(self.inicial) not in ("recurso",self.familia)):
                self.campo.set("")
            self.recurso=nombre(self.campo.get(),self.familia,self.api)
            if modo=="objeto" and self.ficha["recurso"] and self.recurso!=self.ficha["recurso"]:
                raise ValueError("Cambió el nombre. Marca de nuevo la mena o el árbol.")
            self.vista=VentanaJuego(self.app)
            self.previa=self.vista.foto()
            self.t_previa=time.monotonic()
            self.limite=self.t_previa+120
            self.pulsado=self.vista.click() is not None
            self.pos=None
            self.pedir()
            self.tarea=self.panel.after(15,self.paso)
        except Exception as exc:
            self.error(exc)

    def pedir(self):
        if self.modo=="objeto":
            objetivo="un tronco" if self.familia=="talar" else "un mineral"
            self.indicar("Necesito tu clic. Recoge "+objetivo+" del suelo ahora.")
        else:
            destino="la mena" if self.modo=="minar" else "el árbol"
            self.indicar("Necesito tu clic. Señala "+destino+" donde vas a trabajar.")

    def error(self,exc):
        self.cancelar_lectura()
        self.app._ejemplos_descartados=getattr(self.app,"_ejemplos_descartados",0)+1
        self.indicar(str(exc) if isinstance(exc,ValueError) else "No pude leer IdleOn. Verifica que esté visible y vuelve a intentarlo.")

    def paso(self):
        self.tarea=None
        if not self.activa():
            self.cerrar()
            return
        try:
            t=time.monotonic()
            if t>=self.limite:
                raise ValueError("Pasaron dos minutos. Pulsa de nuevo el botón cuando estés listo.")
            pulsacion=self.vista.click()
            flanco=pulsacion is not None and not self.pulsado
            self.pulsado=pulsacion is not None
            if self.pos is None:
                if flanco:
                    if t-self.t_previa>.42:
                        raise ValueError("La imagen anterior llegó tarde. Vuelve a intentarlo.")
                    self.pos=pulsacion
                    self.cuando=t
                    self.indicar("Estoy comprobando tu clic. Espera al próximo aviso.")
                elif t-self.t_previa>.14 and not self.pulsado:
                    self.previa=self.vista.foto()
                    self.t_previa=t
            elif flanco:
                raise ValueError("Vi dos clics muy seguidos. Haz uno y espera el aviso.")
            elif self.modo!="objeto" and not self.pulsado:
                self.anotar()
                return
            elif self.modo=="objeto" and t-self.cuando>=.55:
                if self.posterior is None:
                    self.posterior=self.vista.foto()
                elif t-self.cuando>=1.15 and not self.pulsado:
                    self.revisar()
                    return
            self.tarea=self.panel.after(15,self.paso)
        except Exception as exc:
            self.error(exc)

    def anotar(self):
        p=self.previa
        self.cancelar_lectura()
        validar(self.app,self.api,p,self.pos)
        huella=self.api._huella_escena(p)
        if not huella or not self.activa():
            raise ValueError("Espera hasta que el mapa esté visible.")
        self.ficha=marcar(self.app,huella,self.modo,self.recurso,coords(p,self.pos))
        self.indicar("Lugar marcado. Espera a que caiga un objeto y pulsa Recoger.")

    def revisar(self):
        imgs=(self.previa,self.posterior,self.vista.foto())
        self.cancelar_lectura()
        e,n=comparar(self.app,self.api,self.ficha,imgs,self.pos)
        if not self.activa():
            return
        if n:
            self.aprender(e,n,"aviso")
        else:
            self.pendiente=e
            self.confirmar.pack(fill="x",pady=3,before=self.final)
            self.indicar("El objeto desapareció. ¿Lo recogiste? Revisa el nombre y confirma.")

    def aceptar(self):
        if self.pendiente is None or not self.activa():
            return
        try:
            n=nombre(self.campo.get(),self.ficha["familia"],self.api)
            if not n:
                self.indicar("Escribe el nombre del recurso y vuelve a confirmar.")
                return
            self.aprender(self.pendiente,n,"usuario")
        except ValueError as exc:
            self.indicar(str(exc))

    def aprender(self,e,n,fuente):
        guardar(self.app,self.ficha,e,n,fuente)
        self.cancelar_lectura()
        self.inicial=n
        self.campo.set(n)
        if len(self.ficha["ejemplos"])>=MINIMO:
            self.indicar("Listo. Ya tengo dos ejemplos. Pulsa F8 para continuar.")
        else:
            self.indicar("Primera recogida confirmada. Cuando veas otro objeto igual, pulsa Recoger.")
