"""Modo desarrollo IdleOn: criterio de envío y auto-actualización.

Jose 2026-12-17: el diagnóstico se manda por WhatsApp Web desde
su PC (ver whatsapp_envio.py). GitHub queda SOLO para que Natalia
suba la versión nueva y el programa la descargue: repo público de
solo código (sin datos de Jose, sin diagnósticos), así no hace
falta ningún token en su PC. Sin modo desarrollo: no se manda
nada ni se actualiza solo.
"""
import hashlib
import json
import os
import time
import threading
import urllib.request

REPO = "Ezio362/idleon-minijuegos"
RAW = "https://raw.githubusercontent.com/" + REPO + "/main/"
# Segunda vía si raw devuelve una versión vieja (caché CDN de
# 300 s): la API de contents no pasa por ese caché.
API_CONTENTS = ("https://api.github.com/repos/" + REPO +
                "/contents/")

# Criterio viejo retirado (Jose 2026-12-17): ya no manda a
# los 5 min con 8 aprendizajes ni a los 10 con 3. El unico
# envio normal es completar la recopilacion 3+3+3 de abajo.
# Jose 2026-12-17: antes de enviar el archivo juntar 3 min de
# dardos, 3 min de canastas y 3 min de minería. Es condición
# necesaria del envío normal (la parada por atasco fuera de
# minijuego sigue mandando ya; atascado dentro, solo EXIT).
RECOPILACION_POR_ACTIVIDAD_S = 180.0
ACTIVIDADES_RECOPILACION = ("darts", "hoops", "mineria")


META_TIROS_CONFIRMADOS = 40
META_PARTIDAS = 4

def modulo_completo(tiempos_actividad, modulo, progreso=None):
    """Jose 2026-12-18: canastas/dardos 40 confirmados Y
    4 partidas (ambos); mineria 3:00. Sin progreso, compat
    vieja por tiempo solo para mineria."""
    if progreso is not None:
        v = (progreso or {}).get(modulo) or {}
        if modulo == "mineria":
            t = max(float(v.get("tiempo_s") or 0),
                    float((tiempos_actividad or {}).get(
                        "mineria") or 0))
            return t >= RECOPILACION_POR_ACTIVIDAD_S
        return (int(v.get("confirmados") or 0) >=
                META_TIROS_CONFIRMADOS and
                int(v.get("partidas") or 0) >= META_PARTIDAS)
    if modulo == "mineria":
        return float((tiempos_actividad or {}).get(modulo)
                     or 0) >= RECOPILACION_POR_ACTIVIDAD_S
    return False


def modulos_completos(tiempos_actividad, progreso=None):
    return [m for m in ACTIVIDADES_RECOPILACION
            if modulo_completo(tiempos_actividad, m, progreso)]


def siguiente_modulo_recopilacion(tiempos_actividad,
                                  progreso=None):
    """Primer modulo que aun falta por recopilar, en la
    prioridad de Jose: canastas, dardos, mineria. None si
    los tres ya juntaron sus 3 min."""
    for m in ("hoops", "darts", "mineria"):
        if not modulo_completo(tiempos_actividad, m, progreso):
            return m
    return None


def faltan_recopilacion(tiempos_actividad, progreso=None):
    tiempos = tiempos_actividad or {}
    faltan = {}
    for m in ACTIVIDADES_RECOPILACION:
        if modulo_completo(tiempos, m, progreso):
            faltan[m] = 0.0
        elif m == "mineria":
            faltan[m] = max(0.0, RECOPILACION_POR_ACTIVIDAD_S
                            - float(tiempos.get(m) or 0))
        else:
            faltan[m] = 1.0  # faltan tiros y/o partidas
    return faltan


def datos_suficientes(aprendizaje_nuevo, segundos_corriendo,
                      ctrl_recien_medida=False, atasco=False,
                      tiempos_actividad=None, progreso=None):
    """(suficiente, motivo) con evidencia, sin inventar.

    Jose 2026-12-17: envío normal solo tras juntar 3 min de
    dardos + 3 min de canastas + 3 min de minería en esta
    recopilación. Cumplido eso, se manda (esos 9 min son los
    datos pedidos); antes, nunca, aunque haya aprendizaje."""
    if atasco:
        return True, "atasco"
    # Sin tiempos de recopilacion no hay envio normal: el
    # criterio viejo 5/10 min por aprendizaje quedo retirado
    # (Jose 2026-12-17) para que ventana y criterio coincidan.
    faltan = faltan_recopilacion(tiempos_actividad, progreso)
    if any(v > 0 for v in faltan.values()):
        return False, "recopilando_40y4_mineria3min"
    return True, "recopilacion_completa_40y4_mineria3min"


class GitHubLectura:
    """Descarga archivos del repo público. Transporte inyectable
    en pruebas: funcion(url) -> bytes o None."""

    _contador = 0

    def __init__(self, transporte=None):
        self.transporte = transporte or self._real

    @classmethod
    def _url_sin_cache(cls, url):
        """Cache-busting único por petición (ns + contador): ni
        dos revisiones en el mismo segundo comparten URL, así el
        CDN de raw (max-age=300) nunca sirve la copia vieja.
        Pasó el 2026-12-17 04:37: la -5 de Jose, sin anti-caché,
        dio al botón Actualizar y raw le sirvió el version.json
        cacheado de su propia -5, ya existiendo -6 y -7."""
        cls._contador += 1
        sep = "&" if "?" in url else "?"
        return "%s%st=%d-%d" % (url, sep, time.time_ns(),
                                cls._contador)

    _api_bloqueada_hasta = 0.0  # backoff 403/429 cuota API

    def _real(self, url):
        if "api.github.com" in url and time.time() < GitHubLectura._api_bloqueada_hasta:
            return None
        headers = {"User-Agent": "idleon-minijuegos",
                   "Cache-Control": "no-cache",
                   "Pragma": "no-cache"}
        if "api.github.com" in url:
            headers["Accept"] = "application/vnd.github.raw+json"
        req = urllib.request.Request(
            self._url_sin_cache(url), headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                datos = resp.read(4 * 1024 * 1024 + 1)
            if len(datos) > 4 * 1024 * 1024:
                return None  # no es un archivo nuestro: no sigo
            return datos
        except Exception as e:
            codigo = getattr(e, "code", None)
            if codigo in (403, 429) and "api.github.com" in url:
                GitHubLectura._api_bloqueada_hasta = time.time() + 900
            return None

    def fijar(self,datos):
        # Una sola revisión para todas las descargas. Si la API está limitada,
        # la lista inmutable de hashes sigue siendo obligatoria.
        try:
            raw=self.transporte("https://api.github.com/repos/"+REPO+"/commits/main")
            sha=json.loads(raw)["sha"]
            if len(sha)!=40 or not all(x in "0123456789abcdef" for x in sha):
                return False
            self.revision=sha
            cabecera=_parse_version_json(self.leer_archivo("version.json") or self.leer_archivo_api("version.json"))
            if not cabecera or any(cabecera.get(k)!=datos.get(k) for k in ("version","archivos")):
                self.revision=None
                return False
            datos["_revision"]=sha
            return True
        except Exception:
            self.revision=None
            return False

    def leer_archivo(self,ruta_repo):
        ref=getattr(self,"revision",None) or "main"
        return self.transporte(RAW.replace("/main/","/"+ref+"/")+ruta_repo)

    def leer_archivo_api(self,ruta_repo):
        return self.transporte(API_CONTENTS+ruta_repo+"?ref="+(getattr(self,"revision",None) or "main"))


def _clave_version(version):
    """«2026.12.17-5» -> (2026, 12, 17, 5) para comparar."""
    try:
        fecha, _, seq = str(version).partition("-")
        partes = [int(p) for p in fecha.split(".")]
        partes.append(int(seq) if seq else 0)
        return tuple(partes)
    except Exception:
        return (0,)


def _parse_version_json(crudo):
    if not crudo:
        return None
    try:
        datos = json.loads(crudo)
    except Exception:
        return None
    return datos if datos.get("version") else None


def revisar_version(cliente, version_actual, confirmar_api=True):
    """Revisión completa con evidencia para la Salida.

    Devuelve dict: nueva (datos o None), version_github (la mayor
    vista, o None si no se pudo leer), via («raw»/«api»), error.
    Solo versión MAYOR que la actual es actualización. Si raw
    devuelve menor/igual (sospechosa: puede ser caché CDN, como
    le pasó a la -5 de Jose el 2026-12-17 04:37) o no devuelve
    nada, se confirma por la API de GitHub antes de decir que
    no hay nueva. confirmar_api=False en la revisión automática
    frecuente: la API sin token admite ~60/hora por IP y el
    ciclo de 30 s la quemaría; el botón manual siempre confirma.
    """
    vistas = []  # (clave, version, via, datos)
    errores = []
    try:
        datos = _parse_version_json(
            cliente.leer_archivo("version.json"))
    except Exception as e:
        datos = None
        errores.append("raw: %s" % e)
    if datos:
        vistas.append((_clave_version(datos["version"]),
                       datos["version"], "raw", datos))
    if confirmar_api:
        try:
            datos_api = _parse_version_json(
                cliente.leer_archivo_api("version.json"))
        except Exception as e:
            datos_api = None
            errores.append("api: %s" % e)
        if datos_api:
            vistas.append((_clave_version(datos_api["version"]),
                           datos_api["version"], "api", datos_api))
    if not vistas:
        return {"nueva": None, "version_github": None, "via": "",
                "error": ("no pude leer version.json en GitHub"
                          + (" (%s)" % "; ".join(errores)
                             if errores else ""))}
    clave, version, via, datos = max(vistas, key=lambda v: v[0])
    nueva = datos if clave > _clave_version(version_actual) \
        else None
    if nueva and hasattr(cliente,"fijar"):
        cliente.fijar(nueva)
    return {"nueva":nueva,"version_github":version,"via":via,"error":", ".join(errores),
            "vistas":{v[2]:v[1] for v in vistas},"revision":getattr(cliente,"revision",None)}


def hay_version_nueva(cliente, version_actual):
    """Solo versión MAYOR que la actual. Una menor o igual (caché
    vieja de raw, diag-fa1a) no es actualización: ignorarla."""
    return revisar_version(cliente, version_actual)["nueva"]


def sha256_hex(contenido):
    return hashlib.sha256(contenido).hexdigest()


# Nunca se reemplazan al actualizar: calibración, sesión de
# WhatsApp y el diagnóstico local quedan intactos.
PROTEGIDOS = ("calibracion.json", "diagnostico-natalia.zip",
              "whatsapp-perfil",".entregas","sesion.json","logs","capturas")


_LOCK_ACTUALIZACION = threading.Lock()


def _destino_seguro(destino, carpeta_programa):
    """Ruta absoluta dentro de carpeta_programa o None. Rechaza
    absolutas, .., backslashes y cualquier salida de la carpeta
    (anti path-traversal desde un version.json manipulado)."""
    if not destino or not isinstance(destino, str):
        return None
    if "\\" in destino or destino.startswith("/") or ":" in destino.split("/")[0]:
        return None
    partes = [x for x in destino.split("/") if x not in ("", ".")]
    if not partes or any(x == ".." for x in partes):
        return None
    if any(x.endswith((" ",".")) or ":" in x for x in partes):
        return None
    base=os.path.realpath(carpeta_programa)
    ruta=os.path.realpath(os.path.join(base,*partes))
    if os.path.commonpath([base, ruta]) != base or ruta == base:
        return None
    return ruta


def _ruta_repo_segura(ruta_repo):
    if not ruta_repo or not isinstance(ruta_repo, str):
        return False
    if "\\" in ruta_repo or ruta_repo.startswith("/") or ".." in ruta_repo.split("/"):
        return False
    return all(c.isalnum() or c in "._-/+" for c in ruta_repo)


def verificar_salud(carpeta_programa, archivos_py):
    """Health-check: cada .py nuevo compila E IMPORTA en un
    subproceso antes de reiniciar (compilar no caza NameError/
    ImportError de nivel superior). Devuelve (ok, detalle)."""
    import subprocess
    import sys
    for rel in archivos_py:
        ruta = _destino_seguro(rel, carpeta_programa)
        if ruta is None or not os.path.exists(ruta):
            return False, "falta %s" % rel
        try:
            with open(ruta, "rb") as fh:
                compile(fh.read(), ruta, "exec")
        except Exception as e:
            return False, "%s no compila: %s" % (rel, e)
    if archivos_py:
        codigo = (
            "import importlib.util,sys;"
            "sys.path.insert(0,sys.argv[1]);"
            "[exec(compile(open(p,'rb').read(),p,'exec'),"
            "{'__name__':'health_'+str(i),'__file__':p})"
            " for i,p in enumerate(sys.argv[2:])]")
        rutas = [_destino_seguro(r, carpeta_programa)
                 for r in archivos_py]
        try:
            r = subprocess.run(
                [sys.executable, "-c", codigo,
                 os.path.abspath(carpeta_programa)] + rutas,
                capture_output=True, text=True, timeout=25)
        except Exception as e:
            return False, "health import no corrio: %s" % e
        if r.returncode != 0:
            return False, "health import fallo: %s" % (
                (r.stderr or r.stdout or "")[-400:])
    return True, "compila e importa"


def restaurar_respaldo(carpeta_programa,archivos):
    restaurados,fallidos=[],[]
    for cambio in reversed(archivos):
        nombre=cambio.get("destino","")
        ruta=_destino_seguro(nombre,carpeta_programa)
        try:
            if ruta is None or nombre.split("/")[0].lower() in PROTEGIDOS:
                raise ValueError("ruta no restaurable")
            if cambio.get("nuevo"):
                if os.path.isfile(ruta):
                    os.remove(ruta)
            else:
                with open(ruta+".bak","rb") as f:
                    datos=f.read()
                if cambio.get("anterior") and sha256_hex(datos)!=cambio["anterior"]:
                    raise ValueError("respaldo incorrecto")
                tmp=ruta+".tmp-restaurar-%d"%os.getpid()
                with open(tmp,"wb") as f:
                    f.write(datos)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp,ruta)
            restaurados.append(nombre)
        except (OSError,ValueError) as exc:
            fallidos.append("%s (%s)"%(nombre,exc))
    return restaurados,fallidos


def archivos_lista(version_datos):
    """version.json archivos en lista, acepte lista o dict.
    diag-33 auditoría: el health-check del caller iteraba el
    dict crudo y tronaba después de reemplazar archivos."""
    archivos = (version_datos or {}).get("archivos") or []
    if isinstance(archivos, dict):
        archivos = [{"ruta_repo": r, "sha256": h,
                     "destino": r[len("programa/"):]
                     if r.startswith("programa/") else r}
                    for r, h in archivos.items()]
    return [a for a in archivos if isinstance(a, dict)]


def aplicar_actualizacion(cliente, version_datos, carpeta_programa):
    """Transacción: descarga+verifica TODO antes de tocar nada;
    reemplaza con respaldo y rollback completo si algo falla a
    mitad. Lock anti-solape manual/automática. (ok, detalle)."""
    if not _LOCK_ACTUALIZACION.acquire(blocking=False):
        return False, "ya hay una actualización en curso"
    try:
        return _aplicar_locked(cliente, version_datos, carpeta_programa)
    finally:
        _LOCK_ACTUALIZACION.release()


def _aplicar_locked(cliente, version_datos, carpeta_programa):
    # diag-00fcca33: la -32 publico archivos como dict.
    archivos = archivos_lista(version_datos)
    if not archivos:
        return False, "version.json sin archivos"
    if len(archivos) > 200:
        return False, ("version.json con %d archivos: no es "
                       "nuestro, no actualizo" % len(archivos))
    descargados = []
    version_datos["_cambios"]=[]
    omitidos=0
    _destinos_vistos=set()
    for item in archivos:
        destino=item.get("destino") or ""
        if not isinstance(destino,str) or any(x in ("",".","..") for x in destino.split("/")):
            return False,"destino inválido"
        if destino.casefold() in _destinos_vistos:
            return False,"archivo duplicado "+destino
        _destinos_vistos.add(destino.casefold())
        if any(x.casefold() in PROTEGIDOS for x in destino.split("/")):
            continue
        ruta_final = _destino_seguro(destino, carpeta_programa)
        if ruta_final is None:
            return False, "destino inseguro rechazado: %r" % destino
        if not _ruta_repo_segura(item.get("ruta_repo")):
            return False, "ruta_repo insegura rechazada: %r" % item.get("ruta_repo")
        contenido = None
        # v48 hash-skip: si el archivo local ya tiene el sha256
        # anunciado no se descarga (simulado: -23% solo main,
        # -93% solo whatsapp_ventana, -98.5% solo desarrollo).
        try:
            if os.path.exists(ruta_final):
                with open(ruta_final, "rb") as _fh:
                    _local = _fh.read()
                if sha256_hex(_local) == item.get("sha256"):
                    if destino=="idleon_minijuegos.py" and version_datos.get("version") and (
                            'PROGRAMA_VERSION = "%s"'%version_datos["version"]).encode() not in _local:
                        return False,"versión local incoherente"
                    omitidos+=1
                    continue
        except Exception:
            contenido = None
        for leer in (() if contenido is not None else
                     (cliente.leer_archivo, cliente.leer_archivo,
                     cliente.leer_archivo_api)):
            try:
                candidato = leer(item["ruta_repo"])
            except Exception:
                candidato = None
            if candidato is not None and \
                    sha256_hex(candidato) == item.get("sha256"):
                contenido = candidato
                break
        if contenido is None:
            return False, ("hash no coincide ni por raw ni por "
                           "API: " + item["ruta_repo"])
        descargados.append((destino, ruta_final, contenido))
    if not descargados:
        return bool(omitidos),"%d verificados, 0 reemplazados"%omitidos
    # Health-check en memoria ANTES de reemplazar: si un .py no
    # compila, no se toca nada.
    for destino, _ruta, contenido in descargados:
        if destino.endswith(".py"):
            try:
                compile(contenido, destino, "exec")
            except Exception as e:
                return False, "%s no compila: %s" % (destino, e)
    # diag-f8732837: codigo descargado debe declarar la
    # version de version.json o hay bucle actualizar-reiniciar.
    _ver = str((version_datos or {}).get("version") or "")
    for destino, _ruta, contenido in descargados:
        if destino.endswith("idleon_minijuegos.py") and _ver:
            if ('PROGRAMA_VERSION = "%s"' % _ver).encode() \
                    not in contenido:
                return False, ("version declarada no coincide "
                               "con version.json: " + _ver)
    respaldos = {}  # ruta -> bytes viejos o None si no existía
    try:
        for destino, ruta, contenido in descargados:
            os.makedirs(os.path.dirname(ruta) or carpeta_programa,
                        exist_ok=True)
            if ruta not in respaldos:
                respaldos[ruta] = None
                if os.path.exists(ruta):
                    with open(ruta, "rb") as fh:
                        respaldos[ruta] = fh.read()
                    with open(ruta + ".bak", "wb") as fh:
                        fh.write(respaldos[ruta])
            tmp = ruta + ".tmp-actualizacion-%d" % os.getpid()
            with open(tmp, "wb") as fh:
                fh.write(contenido)
                fh.flush(); os.fsync(fh.fileno())
            os.replace(tmp, ruta)
            version_datos["_cambios"].append({"destino":destino,"nuevo":respaldos[ruta] is None,
                "anterior":sha256_hex(respaldos[ruta]) if respaldos[ruta] is not None else None})
    except Exception as e:
        restaurados,fallidos=[],[]
        for ruta, viejo in respaldos.items():
            try:
                if viejo is None:
                    if os.path.exists(ruta):
                        os.remove(ruta)
                else:
                    tmp = ruta + ".tmp-rollback-%d" % os.getpid()
                    with open(tmp, "wb") as fh:
                        fh.write(viejo)
                    os.replace(tmp, ruta)
                restaurados.append(os.path.basename(ruta))
            except Exception as fallo:
                fallidos.append(os.path.basename(ruta)+" "+str(fallo))
        return False,"falló %s. Restaurados %s. Sin restaurar %s"%(e,restaurados,fallidos)
    return True,"%d actualizados, %d idénticos"%(len(descargados),omitidos)
