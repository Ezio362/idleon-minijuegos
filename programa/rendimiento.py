"""Resultados observados, ventanas comparables y validación hacia adelante."""
import math
import time
import statistics
import os


def reloj(app,t):
    ant=getattr(app,"_instante_activo",None)
    activo=(app.running and app.estado=="jugando" and not getattr(app,"_dev_enviando",False)
            and not getattr(app,"_sin_foco_desde",None))
    if activo and ant and 0<t-ant<1.5:
        app._juego_activo_s=getattr(app,"_juego_activo_s",0.)+t-ant
    app._instante_activo=t if activo else None


def memoria():
    try:
        if os.name=="nt":
            import ctypes as c
            v=(c.c_size_t*12)()
            c.windll.psapi.GetProcessMemoryInfo(c.windll.kernel32.GetCurrentProcess(),c.byref(v),c.sizeof(v))
            return round(v[1+8//c.sizeof(c.c_size_t)]/1048576,2)
        with open("/proc/self/statm") as f:
            return round(int(f.read().split()[1])*os.sysconf("SC_PAGE_SIZE")/1048576,2)
    except (OSError,ValueError,AttributeError):
        return None


def muestra(app,zip_bytes=None,forzar=False):
    t=time.monotonic()
    inicio,cpu=getattr(app,"_carga",(t,time.process_time()))
    if t-inicio<30 and not forzar and hasattr(app,"_carga"):
        return
    app._carga=(t,time.process_time())
    serie=getattr(app,"_carga_serie",[])
    serie.append(dict(hora=time.time(),ram_mb=memoria(),zip_bytes=zip_bytes,
                      cpu_pct=round((app._carga[1]-cpu)*100/(t-inicio),2) if t>inicio else None,
                      fps=getattr(app,"_fps_medido",None),estado=getattr(app,"estado","inicio")))
    app._carga_serie=serie[:1]+serie[1:][-119:]


def inicio(app,modo,acierto):
    d=app.cfg.setdefault("aperturas_v55",{}).setdefault(modo,dict(total=0,confirmadas=0,aciertos=0))
    d["total"]+=1
    if acierto is not None:
        d["confirmadas"]+=1
        d["aciertos"]+=int(bool(acierto))
    d["tasa"]=round(d["aciertos"]/d["confirmadas"],4) if d["confirmadas"] else None


def reaparece(tiro,aro,t,esc):
    det=tiro["det"]
    x,y,w,h=det["aro"]
    vx,vy=[float(det.get("aro_v"+k+"_px_s") or 0) for k in "xy"]
    dt=t-tiro["t"]
    actual=(aro["cx"],aro["cy"])
    antes=tiro.pop("aro_teletransporte",None)
    instante=tiro.get("aro_candidato_t",t)
    if min(math.dist(actual,(x+w/2+vx*dt,y+h/2+vy*dt)),
           math.dist(actual,(x+w/2,y+h/2)))<60*esc:
        return False
    tiro.update(aro_teletransporte=list(actual),aro_candidato_t=t)
    if not antes or not .15<t-instante<1.6:
        return False
    # Dos posiciones coherentes con un nuevo centro, no con el movimiento anterior.
    salto=math.dist(antes,actual)
    if math.hypot(vx,vy)>20*esc and math.dist(actual,(antes[0]+vx*(t-instante),
            antes[1]+vy*(t-instante)))<12*esc:
        return False
    return salto<=16*esc


def predecir(app,modo,estimado,esc,ctx):
    # El candidato solo conoce residuos ya cerrados del mismo contexto.
    cfg=app.cfg.get("sombra_v55",{}).get(modo,{}).get(ctx,{})
    correccion=cfg.get("ajuste",0.)
    esc=max(float(esc),.01)
    base=float(estimado)/esc
    aplicado=cfg.get("usar",False)
    return (base+(correccion if aplicado else 0))*esc,dict(
        ctx=ctx,base=base,candidato=base+correccion,esc=esc,activo=aplicado,n=cfg.get("n",0))


def evaluar(app,modo,s,valor):
    reg=app.cfg.setdefault("sombra_v55",{}).setdefault(modo,{}).setdefault(s["ctx"],{})
    res=valor-s["base"]
    hist=reg.setdefault("residuos",[])
    hist.append(round(res,3))
    del hist[:-32]
    reg["n"]=reg.get("n",0)+1
    if s["n"]>=10:
        pares=reg.setdefault("comparacion",[])
        pares.append([round(abs(res),2),round(abs(valor-s["candidato"]),2)])
        del pares[:-40]
        a,b=map(statistics.mean,zip(*pares))
        reg.update(mae_base=round(a,2),mae_candidato=round(b,2),
                   usar=len(pares)>=20 and a-b>.8 and b<.94*a and
                   sum(y-x for x,y in pares[-8:])<=0)
    if len(hist)>=10:
        reg["ajuste"]=round(max(-7.,min(7.,statistics.median(hist)*.55)),2)


def resultado(app,modo,res,d,t):
    ok=d.get("confirmado",False)
    e=d.get("error_y" if modo=="darts" else "error_x")
    medido=e is not None and d.get("error_medido") and ok
    esc=(float(d.get("dist_px") or 514)/514 if modo=="darts" else float(d.get("escala_juego") or 1))
    sombra=d.get("sombra")
    if medido and sombra:
        evaluar(app,modo,sombra,e/sombra["esc"])
    if modo=="hoops" and getattr(app,"_primer_enceste_pendiente",False):
        inicio(app,modo,res=="acierto" if ok else None)
        app._primer_enceste_pendiente=False
    duracion=round(getattr(app,"_juego_activo_s",0.),3)
    app._juego_activo_s=0.
    h={k:d.get(k) for k in ("segmento","confirmacion","dist_px","viento_mph","viento_dir",
                            "distancia_x_aro","escala_juego","prediccion_error_px","motivo","sombra",
                            "score_antes","score_despues","vidas_antes","vidas_despues")}
    h.update(evento=d.get("evento_tiro"),t=t,resultado=res,medido=bool(medido),error_norm=round(e/max(.01,esc),3) if medido else None,
             activo_s=duracion,omega=d.get("omega_deg_s"),vel=d.get("velocidad_px_s"),
             conflicto=d.get("resultado_crudo_sin_confirmar")=="ambiguo",
             confirmado=ok,sesion=getattr(app,"_sesion_datos",None))
    fila=app.cfg.setdefault("resultados_v55",{}).setdefault(modo,[])
    fila.append(h)
    if len(fila)>400:
        del fila[:-400]
    if medido and d.get("prediccion_error_px") is not None:
        base=app.cfg.setdefault("referencia_v55",{}).setdefault(modo,[])
        if len(base)<20:
            base.append(h.copy())


def barras(cfg,modo,calculo):
    todos=list(cfg.get("resultados_v55",{}).get(modo,[]))
    base=list(cfg.get("referencia_v55",{}).get(modo,[]))
    ventana=todos[-40:]
    conf=[h for h in todos if h["confirmado"]]
    if modo=="darts":
        conf=[h for h in conf if h.get("segmento")]
    cont=dict(total=len(ventana),no_observables=sum(not h["confirmado"] for h in ventana),
              contradicciones=sum(h["conflicto"] for h in ventana))
    out=calculo(modo,conf,contadores=cont,recop={"serie":todos})
    if len(base)==20:
        extras=[h for h in todos if h["t"]>base[-1]["t"] and h.get("medido") and h.get("prediccion_error_px") is not None]
        out["aprendizaje"]=calculo(modo,base+extras)["aprendizaje"]
    else:
        out["aprendizaje"]=calculo(modo,base)["aprendizaje"]
    return out


def tasas(modo,filas):
    def ventana(serie):
        tiempo=sum(h["activo_s"] for h in serie)
        logros=sum(h["confirmado"] and (h["segmento"]=="rojo" if modo=="darts"
            else h["resultado"]=="acierto") for h in serie)
        return (60*logros/tiempo if tiempo>0 and all(h["activo_s"]>0 for h in serie) else None)
    if len(filas)<20:
        return None,None
    pares=[ventana(filas[i:i+20]) for i in range(len(filas)-19)]
    return pares[-1],max((v for v in pares if v is not None),default=None)


def leyenda(modo,d):
    p=d["precision"]["entradas"]
    ll="rojos" if modo=="darts" else "encestes"
    e=p.get("mae_distancia_norm" if modo=="darts" else "mae_residuo_norm")
    v=d["eficiencia"]["entradas"].get("aciertos_min")
    return ("%s %s/%s · últimos 40 confirmados"%(ll,p[ll],p["confirmados"])
        +(" · error %.1f px"%e if e is not None else "")+(" · %.1f/min"%v if v is not None else ""))


def medir(app,nombre,valor=True):
    raiz=getattr(app,"_medidas_v55",{})
    app._medidas_v55=raiz
    serie=raiz.setdefault(nombre,{"n":0,"validos":0,"ultima":None})
    serie["n"]+=1
    if valor:
        serie["validos"]+=1
        serie["ultima"]=time.time()
