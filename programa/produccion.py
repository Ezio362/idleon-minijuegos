"""Contabilidad por lugar, recurso e intervalo. No importa el cliente de escritorio."""
def migrar(cfg):
    if cfg.get("datos_v55"):
        return
    for p in (cfg.get("minar_talar_perfiles") or {}).values():
        if not isinstance(p,dict):
            continue
        base=dict(estrategias={},recogida={},apariencias=[],zonas_aparicion={},drops_recogidos=0,
                  drops_no_recogidos=0,recursos_total=0,recursos_por_tipo={},xp_total=0,tiempo_s=0.,pulsaciones=0)
        p["historial_pre55"]={k:p[k] for k in base if k in p}
        p.update(base)
        p["herramienta_inferida"]={"talar":"hacha","minar":"pico"}.get(p.get("familia"),"sin leer")
    for k in ("darts_modelo_hist","hoops_modelo_hist"):
        hist=cfg.get(k) or []
        malos=[h for h in hist if not isinstance(h,dict) or h.get("resultado") in
               ("ambiguo","no_observable") or h.get("confirmacion")=="trayectoria_desaparicion"]
        if malos:
            cfg[k+"_cuarentena"]=malos[-60:]
            cfg[k]=[h for h in hist if h not in malos]
    cfg["datos_v55"]=1

def tramo(app,t):
    desde=getattr(app,"_ritmo_desde",t)
    app._ritmo_desde=t
    if (app._mineria_activa and not getattr(app,"_cal",None) and not getattr(app,"_suspension",None) and t>desde):
        app._estrategia_sumar("tiempo_s",round(t-desde,5))

def pausa(app,t,detener):
    inicio=getattr(app,"_suspension",None)
    if bool(inicio)==bool(detener):
        return
    tramo(app,t)
    if detener:
        app._suspension=t
        app._stats_mineria["en_espera_desde"]=t
    else:
        dt=max(0,t-inicio)
        app._segmento_desde+=dt
        if app._stats_mineria.get("minando_desde"):
            app._stats_mineria["minando_desde"]+=dt
        app._suspension=None
        app._stats_mineria.pop("en_espera_desde",None)

def identificar(app,p,actividades):
    app._recurso_actual=p.get("recurso")
    p["herramienta_inferida"]=actividades.get(p.get("familia"),{}).get("herramienta","sin leer")
    app._ctrl_intervalo=app._ctrl_intervalo_base=app._mineria_intervalo_base()

def asignar(app,lote,t,distancia,familia):
    stats=app._stats_mineria
    cola=getattr(app,"_lotes",[])
    recursos=sorted(k for k in lote if k!="EXP")
    if lote.get("EXP") and not app._contexto_candidato and app._contexto_clave_actual:
        app._pulsos_xp=(getattr(app,"_pulsos_xp",[])+[(t,app._contexto_clave_actual)])[-5:]
    if len(recursos)==1:
        app._contexto_actualizar(recurso=recursos[0],ahora=t)
    if lote:
        cola.append((t,getattr(app,"_ultima_huella",None),app._recurso_actual,lote))
    p=app._perfil_actual()
    app._lotes=[]
    for cuando,h,r,datos in cola:
        d=distancia(h,p.get("huella")) if p else None
        nombre=(p or {}).get("recurso")
        if (d is None or d>.45 or not nombre or r and nombre!=r
                or app._contexto_candidato or any(k not in (nombre,"EXP") for k in datos)):
            if t-cuando<6 and len(app._lotes)<16:
                app._lotes.append((cuando,h,r,datos))
            else:
                sin=stats.setdefault("sin_asignar",{})
                for k,n in datos.items():
                    sin[k]=sin.get(k,0)+n
            continue
        if datos.get(nombre):
            n=datos[nombre]
            app._perfil_sumar("recursos_total",n)
            por=p.setdefault("recursos_por_tipo",{})
            por[nombre]=por.get(nombre,0)+n
            app._estrategia_sumar("recursos",n)
            app._ultimo_recurso=(cuando,nombre,app._contexto_clave_actual)
        if datos.get("EXP"):
            xp=datos["EXP"]
            app._perfil_sumar("xp_total",xp)
            app._estrategia_sumar("xp",xp)
            pf=stats.setdefault("por_familia",{}).setdefault(familia(nombre),{"recursos":0,"xp":0,"por_tipo":{}})
            pf["xp"]+=xp
            app._impacto_xp=(cuando,app._contexto_clave_actual)


def visita(app,p):
    if not p:
        return
    seg=p.get("tiempo_s",0)
    cantidad=p.get("recursos_total",0)
    antes,ini=p.get("_marca_visita",[0,0])
    p["_marca_visita"]=[seg,cantidad]
    if seg-antes>=60:
        v=p.setdefault("visitas_v55",[])
        v.append(round((cantidad-ini)*3600/(seg-antes),2))
        del v[1:-20]
