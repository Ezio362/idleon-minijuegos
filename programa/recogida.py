"""Detección, emisión y verificación compartidas por ambas rutas."""
import time
import math
import cv2
import numpy as np
import entrada


def actividad(app, imagen, t):
    perfil=app._perfil_actual() or {}
    zona=(perfil.get("cal") or {}).get("zona_golpe_frac")
    if not zona or len(zona)!=4:
        return
    a,b,c,d=zona
    h,w=imagen.shape[:2]
    rec=imagen[int(b*h):int(d*h),int(a*w):int(c*w)]
    if not rec.size:
        return
    ahora=cv2.resize(cv2.cvtColor(rec,cv2.COLOR_RGB2GRAY),(64,48))
    anterior=getattr(app,"_zona_actividad",None)
    app._zona_actividad=ahora
    if anterior is None:
        return
    cambio=float((cv2.absdiff(ahora,anterior)>38).mean())
    if cambio>.48:
        app._camara_movida=t
        app._movimiento_golpe=0
    elif .012<=cambio<.35:
        app._movimiento_golpe=t
        perfil["movimientos_zona"]=perfil.get("movimientos_zona",0)+1


def forma(rec,familia):
    h,w=rec.shape[:2]
    if min(h,w)<8 or not .55<=w/h<=4.3:
        return False
    lum=rec.max(axis=2)
    interior=rec[lum>=55].astype(np.int16)
    if len(interior)<40 or (lum<48).mean()<.055:
        return False
    r,g,b=interior.T
    if np.std(interior.max(axis=1))<11 or np.ptp(interior.max(axis=1))<36:
        return False
    if familia=="talar":
        # Corte claro en un extremo y corteza cálida, no solo marrón.
        extremo=max(float((z>158).mean()) for z in (lum[:,:w//3],lum[:,2*w//3:]))
        return 1.28<=w/h<=4.3 and ((r>b+27)&(r>g+7)).mean()>.48 and extremo>.055
    return familia=="minar" and .55<=w/h<=1.85 and (lum>158).mean()>.23


def filtrar(app,norm,drops,sx,sy,t,zona,dist):
    p=app._perfil_actual() or {}
    h,w=norm.shape[:2]
    actividad(app,norm,t)
    disponible=(getattr(app,"_camara_valida",False) and p
                and not app._contexto_candidato and not app._mineria_inv_abierto
                and t-getattr(app,"_camara_movida",0)>2.4)
    vistos={}
    provisionales=[]
    for d in drops:
        d["clicable"]=False
        d["motivo"]="evidencia insuficiente"
        if not disponible or not d.get("caja"):
            d["motivo"]=("cámara sin confirmar" if not disponible else "sin contorno")
            continue
        x,y,an,al=map(int,d["caja"])
        if x<0 or y<h*.42 or y+al>=h*.86 or x+an>=w:
            d["motivo"]="fuera de la zona de objetos"
            continue
        cx,cy=d["x"]/sx,d["y"]/sy
        if zona(cx,cy,w,h,panel_chat=getattr(app,"_mineria_panel_chat",False)):
            d["motivo"]="zona protegida"
            continue
        roi=norm[y:y+al,x:x+an]
        if not p.get("recurso"):
            d["motivo"]="recurso sin confirmar"
            # Primer contacto. Dos objetos nuevos similares, dos avisos XP y zona de golpe activa.
            if (d["fuente"]=="temporal_nuevo" and
                sum(ctx==app._contexto_clave_actual and 0<=t-cuando<10
                    for cuando,ctx in getattr(app,"_pulsos_xp",[]))>=2 and
                0<=t-getattr(app,"_movimiento_golpe",0)<3):
                familias=[f for f in ("talar","minar") if forma(roi,f)]
                if len(familias)==1:
                    provisionales.append((familias[0],d))
            continue
        if not forma(roi,p.get("familia")):
            d["motivo"]="forma incompatible con la familia"
            continue
        spot=round(cx/10),round(cy/10)
        prev=getattr(app,"_racha_objetos",{}).get(spot,(0,0))
        n=prev[0]+int(t-prev[1]>.32)
        vistos[spot]=(n,t if n>prev[0] else prev[1])
        conocida=any(a.get("verificada_v55") and
                     ((v:=dist(d.get("descriptor"),a.get("descriptor"))) is not None and v<=.09)
                     for a in p.get("apariencias",[]) if d.get("descriptor"))
        nuevo=d.get("fuente")=="temporal_nuevo"
        xp,ctx=getattr(app,"_impacto_xp",(0,None))
        actividad_reciente=(ctx==app._contexto_clave_actual and 0<=t-xp<8
                             or 0<=t-getattr(app,"_movimiento_golpe",0)<3)
        d["motivo"]="sin actividad reciente" if not actividad_reciente else "aparición sin confirmar"
        # Nunca usar el color o la mera persistencia para autorizar.
        if (nuevo or (conocida and n>=3) or (d["fuente"]=="plantilla" and n>=2 and d["confianza"]>=.8)) and actividad_reciente:
            d.update(clicable=True,tipo="log" if p.get("familia")=="talar" else d["tipo"],
                     motivo="forma, actividad y aparición o identidad confirmada")
    for fam,d in provisionales:
        for fam2,d2 in provisionales:
            if fam!=fam2 or abs(d["x"]-d2["x"])<25*sx:
                continue
            delta=dist(d["descriptor"],d2["descriptor"])
            if delta is not None and delta<.06:
                d.update(clicable=True,familia_provisional=fam,motivo="par de objetos nuevos, XP y golpe",
                         tipo="log" if fam=="talar" else d["tipo"])
                break
    app._racha_objetos=vistos
    return sorted(drops,key=lambda d:(not d["clicable"],-d["confianza"]))


def comprobar_punto(app,pos):
    guard=getattr(app,"_validacion_objeto",None)
    if guard is None:
        return True
    anterior,punto,ctx,ventana,zona=guard
    try:
        nueva,_=app._grab()
        if (not ventana or ventana!=app._ventana or ctx!=app._contexto_clave_actual
                or nueva.shape!=anterior.shape or app._contexto_candidato
                or app._mineria_inv_abierto is not False or bloqueado(app,time.time())):
            return False
        # Comprobar también el entorno. Un panel puede abrirse dejando
        # intactos los píxeles del centro del supuesto objeto.
        mini=[cv2.resize(img,(120,80),interpolation=cv2.INTER_AREA) for img in (anterior,nueva)]
        if (cv2.absdiff(*mini).max(axis=2)>30).mean()>.12:
            return False
        x,y=map(round,pos)
        h,w=nueva.shape[:2]
        panel=getattr(app,"_detector_panel",None)
        chat=bool(panel(nueva)) if panel else getattr(app,"_mineria_panel_chat",False)
        if math.dist((x,y),punto)>2 or zona(x,y,w,h,inv_abierto=app._mineria_inv_abierto,
                                            panel_chat=chat):
            return False
        r=max(6,round(w/86))
        a,b=[im[y-r:y+r,x-r:x+r] for im in (anterior,nueva)]
        return bool(a.size and (cv2.absdiff(a,b).max(axis=2)>29).mean()<.10)
    except Exception:
        return False


def bloqueo(app,t):
    if not entrada.vigente(app,entrada.token(app)):
        return "pausa o cancelación"
    if getattr(app,"_mineria_sin_foco",False):
        return "sin foco"
    if t<app._mineria_pausa_hasta:
        return "pausa del ratón"
    if t<app._mineria_recogida_pausa_hasta:
        return "recogida suspendida"
    if t<getattr(app,"_mineria_recogida_proxima",0):
        return "intervalo de recogida"
    return None


def bloqueado(app,t):
    return bool(bloqueo(app,t) or getattr(app,"_cal",None))


def interrumpir_calibracion(app,t):
    # No mezclar los fotogramas de la recogida con el barrido de Ctrl.
    # Se conservan intervalos terminados y se repite el tramo interrumpido.
    app._mineria_cal_persistir(completa=False)
    app._cal=None
    app._cal_prev_zona=app._cal_prev_full=None
    app._ritmo_desde=t
    app._ctrl_intervalo=app._ctrl_intervalo_base=app._mineria_intervalo_base()
    app._ctrl_proximo=t+app._ctrl_intervalo
    app._reanudar_cal=t+8


def descarte(app,frame,t,via,obj,motivo):
    ctx=app._contexto_clave_actual
    clave=(ctx,via,motivo)
    instante,anterior=getattr(app,"_ultimo_descarte_recogida",(-100,None))
    if t-instante<(15 if clave==anterior else 3):
        return
    app._ultimo_descarte_recogida=(t,clave)
    q=dict(id="R"+str(time.time_ns()),ctx=ctx,via=via,motivo=motivo,
           recurso=(app._perfil_actual() or {}).get("recurso"),
           fase=(getattr(app,"_cal",None) or {}).get("fase"))
    for k in ("x","y","tipo","confianza","fuente"):
        q[k]=obj.get(k)
    foto=None
    if (t-getattr(app,"_foto_descarte",-100)>=20 and entrada.vigente(app,entrada.token(app))
            and not getattr(app,"_mineria_sin_foco",False)):
        app._foto_descarte=t
        foto=frame
    evento(app,q,t,"descartado",foto)


def evento(app,q,t,estado,frame=None):
    registro={k:q.get(k) for k in ("id","x","y","ctx","via","recurso","tipo",
                                   "motivo","fuente","confianza","fase") if k in q}
    registro.update(t=t,estado=estado)
    app._recogida_eventos=(getattr(app,"_recogida_eventos",[])+[registro])[-100:]
    if frame is not None:
        app._queue_annotated(frame,"mineria","mineria-recogida-"+estado+"-"+q["id"],registro)


def cancelar(app,t,causa):
    q=getattr(app,"_mineria_pendiente",None)
    if q:
        app._mineria_pendiente=None
        evento(app,q,t,causa)


def ciclo(app,frame,drops,t,via,huella,dist,zona):
    h,w=frame.shape[:2]
    ctx=app._contexto_clave_actual
    perfil=app._perfil_actual() or {}
    recurso=perfil.get("recurso")
    validos=[d for d in drops if d.get("clicable") and not zona(
        round(d["x"]),round(d["y"]),w,h,inv_abierto=app._mineria_inv_abierto,
        panel_chat=getattr(app,"_mineria_panel_chat",False))]
    app._mineria_vistos=max(app._mineria_vistos,len(validos))
    app._mineria_ultimos_drops=[[round(d["x"]),round(d["y"]),d["tipo"]] for d in validos]
    q=app._mineria_pendiente
    if q:
        edad=t-q["t"]
        if edad<.45:
            return True
        d=dist(huella(frame),q["huella"])
        if (q.get("provisional") and id(perfil)==q["perfil_id"] and recurso and
                perfil.get("familia")==q["provisional"]):
            q.update(ctx=ctx,recurso=recurso)
        cambio=(d is None or d>.42 or ctx!=q["ctx"] or recurso!=q["recurso"]
                or app._contexto_candidato or app._mineria_inv_abierto
                or getattr(app,"_camara_movida",0)>=q["t"]
                or getattr(app,"_ventana",None)!=q["ventana"] or q["gen"]!=entrada.token(app))
        sigue=any(math.dist((o["x"],o["y"]),(q["x"],q["y"]))<max(12,w/62) for o in drops)
        cuando,nombre,clave=getattr(app,"_ultimo_recurso",(0,None,None))
        coincide=(q["t"]<cuando<=q["t"]+4 and nombre==recurso and clave==ctx)
        xp,cx=getattr(app,"_impacto_xp",(0,None))
        continua=(q["t"]<xp<=t and cx==ctx or getattr(app,"_movimiento_golpe",0)>q["t"])
        # Exigir cambio local del objeto, no basta que se pierda el detector.
        local=True
        if q.get("imagen") is not None and not cambio:
            x,y=q["x"],q["y"]
            actual=frame[y-6:y+6,x-6:x+6]
            local=actual.shape==q["imagen"].shape and (cv2.absdiff(actual,q["imagen"]).max(axis=2)>30).mean()>.18
        exito=(not cambio and edad<=5 and not sigue and coincide and continua and local)
        if not cambio and not exito and edad<3.5:
            return True
        app._mineria_pendiente=None
        spot=q["spot"]
        if exito:
            app._mineria_recogidos+=1
            app._perfil_sumar("drops_recogidos",1)
            r=perfil.setdefault("recogida",{})
            r["verificados"]=r.get("verificados",0)+1
            app._aprender_apariencia_drop(q["descriptor"],q["x"]/w,q["y"]/h,"confirmacion_v55")
            st=app._stats_mineria
            st["ores_total"]+=1
            por=st["ores_por_tipo"]
            por[q["tipo"]]=por.get(q["tipo"],0)+1
            app._mineria_sitios_no_recogidos.clear()
            app._mineria_sitio_pausa.pop(spot,None)
            estado="verificado"
        else:
            estado="cambio_escena" if cambio else ("persiste" if sigue else "sin_confirmacion")
            app._mineria_sitio_pausa[spot]=t+100
            if cambio or not continua:
                app._mineria_recogida_pausa_hasta=max(app._mineria_recogida_pausa_hasta,t+60)
                app._set_status("Recogida suspendida. Comprueba que sigues en el nodo.")
            elif sigue:
                app._mineria_no_recogidos+=1
                app._perfil_sumar("drops_no_recogidos",1)
                app._mineria_sitios_no_recogidos.add(spot)
                if len(app._mineria_sitios_no_recogidos)>=2:
                    estado="posible_inventario_lleno"
                    app._mineria_recogida_pausa_hasta=t+300
        evento(app,q,t,estado,frame)
        return False
    if not drops:
        return False
    razon=bloqueo(app,t)
    if not razon:
        if app._mineria_inv_abierto is not False:
            razon="inventario abierto o sin confirmar"
        elif not ctx or app._contexto_candidato:
            razon="perfil en transición"
        elif not validos:
            razon=("zona protegida" if drops[0].get("clicable")
                   else drops[0].get("motivo") or "objeto sin verificar")
        elif app._mineria_mouse_movido():
            razon="movimiento manual"
    if razon:
        descarte(app,frame,t,via,drops[0],razon)
        return False
    app._mineria_sitio_pausa={k:v for k,v in app._mineria_sitio_pausa.items() if v>t}
    for obj in validos:
        if not recurso and not obj.get("familia_provisional"):
            continue
        x,y=round(obj["x"]),round(obj["y"])
        spot=(ctx,round(x/w*54),round(y/w*54))
        if spot in app._mineria_sitio_pausa:
            continue
        gen=entrada.token(app)
        if getattr(app,"_cal",None):
            if via!="rutina" or not app._mineria_activa:
                descarte(app,frame,t,via,obj,"calibración fuera de rutina")
                return False
            interrumpir_calibracion(app,t)
            if (not entrada.vigente(app,gen) or app._contexto_clave_actual!=ctx
                    or app._contexto_candidato or app._mineria_mouse_movido()
                    or app._mineria_inv_abierto is not False or bloqueado(app,t)):
                descarte(app,frame,t,via,obj,"cambio al guardar calibración")
                return False
        ventana=getattr(app,"_ventana",None)
        q=dict(id="R"+str(time.time_ns()),x=x,y=y,ctx=ctx,via=via,t=t,huella=huella(frame),
               descriptor=obj.get("descriptor"),tipo=obj["tipo"],recurso=recurso,spot=spot,
               ventana=ventana,gen=gen,imagen=None,perfil_id=id(perfil),
               fuente=obj.get("fuente"),confianza=obj.get("confianza"),
               provisional=obj.get("familia_provisional"))
        if not app._es_prueba():
            app._validacion_objeto=(frame,(x,y),ctx,ventana,zona)
            try:
                _,pantalla=app._click((x,y),espera_mouse=.12,duracion=.09)
            finally:
                app._validacion_objeto=None
            if pantalla is None or not entrada.vigente(app,gen):
                evento(app,q,t,"cancelado",frame)
                app._mineria_recogida_proxima=t+4
                return False
            app._mineria_mouse_esperado=pantalla
        if isinstance(frame,np.ndarray):
            q["imagen"]=frame[y-6:y+6,x-6:x+6].copy()
        app._mineria_pendiente=q
        app._mineria_clics+=1
        r=perfil.setdefault("recogida",{})
        r["clics"]=r.get("clics",0)+1
        app._mineria_recogida_proxima=t+6
        evento(app,q,t,"clic",frame)
        return True
    descarte(app,frame,t,via,validos[0],"punto suspendido o recurso sin identificar")
    return False
