"""Protección de imágenes y resumen de eventos del diagnóstico."""
import os
import re


def imagen(img):
    h,w=img.shape[:2]
    copia=img.copy()
    copia[int(h*.195):int(h*.52),:int(w*.38)]=0
    return copia


def ventana(app):
    return bool(getattr(app,"_ventana",None) and
                (os.name!="nt" or (getattr(app,"_ventana_hwnd",None) and app._ventana_enfocada())))


def sonda(datos):
    d=datos or {}
    return {"cuando":d.get("cuando"),"procesos_juego_n":len(d.get("procesos_juego") or []),
            "app_asar_bytes":((d.get("instalacion") or {}).get("app_asar") or {}).get("bytes"),
            "cdp_habilitado":d.get("cdp_habilitado",False),
            "cdp_disponible":bool((d.get("puertos") or {}).get("cdp_verificados"))}


def limpiar(texto,chat):
    if chat:
        import json
        if texto.lstrip().startswith(("{","[")):
            try:
                def limpiar_valor(v):
                    if isinstance(v,dict):
                        return {k:limpiar_valor(x) for k,x in v.items() if k not in
                                ("chat_whatsapp","chat","entrega_v55","ruta_absoluta")}
                    if isinstance(v,list):
                        return [limpiar_valor(x) for x in v]
                    if isinstance(v,str):
                        return v.replace(chat,"[chat]") if len(chat)>=3 else v
                    return v
                texto=json.dumps(limpiar_valor(json.loads(texto)),ensure_ascii=False,indent=1)
            except ValueError:
                texto=texto.replace(chat,"[chat]")
        else:
            texto=texto.replace(chat,"[chat]")
    return re.sub(r"(?i)(?:[A-Z]:[\\/]+Users[\\/]+|/home/)[^\\/\s\"]+","[usuario]",texto)


def resumen(eventos,archivos):
    grupos={}
    for e in eventos:
        k=e.get("id")
        if k:
            d=grupos.setdefault(k,{"estados":[],"capturas":[n for n in archivos if k in n]})
            d["estados"].append(e.get("estado"))
    return {"acciones":grupos,"incompletas":sum("clic" in e["estados"] and
            (len(e["estados"])<2 or len(e["capturas"])<2) for e in grupos.values())}


def ordenar_capturas(nombres):
    """Reservar evidencia de recogida e intercalar secuencias de tiro completas."""
    unicos=list(dict.fromkeys(nombres))
    grupos={}
    prioridad=[]
    for nombre in unicos:
        encontrado=re.search(r"-(\d+T\d+)(?:[.-]|$)",nombre)
        if "-tiro-" not in nombre or not encontrado:
            continue
        clave=encontrado.group(1)
        grupo=grupos.setdefault(clave,{})
        for fase in ("antes","clic","resultado"):
            if "-tiro-"+fase+"-" in nombre:
                if fase not in grupo or "tras-clic" in grupo[fase]:
                    grupo[fase]=nombre
                break
    acciones=[n for n in unicos if "mineria-recogida-" in n]
    muestras=[n for n in acciones if "mineria-recogida-descartado-" in n]
    prioridad.extend([n for n in acciones if n not in muestras][:8])
    prioridad.extend(muestras[:3])
    por_modo={"hoops":[],"darts":[]}
    for clave in sorted(grupos,reverse=True):
        g=grupos[clave]
        if len(g)==3:
            modo="hoops" if "-hoops-" in g["antes"] else "darts"
            por_modo[modo].append([g[f] for f in ("antes","clic","resultado")])
    for lista in por_modo.values():
        lista.sort(key=lambda sec:0 if "no_observable" in sec[-1] else
                   1 if "-inicio-" in sec[-1] else 2)
    while any(por_modo.values()):
        for lista in por_modo.values():
            if lista:
                prioridad.extend(lista.pop(0))
    return list(dict.fromkeys(prioridad+unicos))
