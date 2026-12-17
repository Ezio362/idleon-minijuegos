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
import urllib.request

REPO = "Ezio362/idleon-minijuegos"
RAW = "https://raw.githubusercontent.com/" + REPO + "/main/"
# Segunda vía si raw devuelve una versión vieja (caché CDN de
# 300 s): la API de contents no pasa por ese caché.
API_CONTENTS = ("https://api.github.com/repos/" + REPO +
                "/contents/")

APRENDIZAJE_MINIMO = 8
# Jose 2026-12-17: que recopile datos por un rato, no solo
# recién inicie el programa. Nada se manda antes de este
# tiempo corriendo (salvo atasco de verdad).
TIEMPO_RECOPILANDO_S = 300.0
TIEMPO_MINIMO_S = 600.0
APRENDIZAJE_CON_TIEMPO = 3


def datos_suficientes(aprendizaje_nuevo, segundos_corriendo,
                      ctrl_recien_medida=False, atasco=False):
    """(suficiente, motivo) con evidencia, sin inventar."""
    if atasco:
        return True, "atasco"
    if segundos_corriendo < TIEMPO_RECOPILANDO_S:
        return False, "recopilando"
    if ctrl_recien_medida and aprendizaje_nuevo >= 3:
        return True, "velocidad_ctrl_medida"
    if aprendizaje_nuevo >= APRENDIZAJE_MINIMO:
        return True, "aprendizaje_nuevo_%d" % aprendizaje_nuevo
    if (segundos_corriendo >= TIEMPO_MINIMO_S
            and aprendizaje_nuevo >= APRENDIZAJE_CON_TIEMPO):
        return True, "tiempo_con_aprendizaje"
    return False, ""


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

    def _real(self, url):
        headers = {"User-Agent": "idleon-minijuegos",
                   "Cache-Control": "no-cache",
                   "Pragma": "no-cache"}
        if "api.github.com" in url:
            headers["Accept"] = "application/vnd.github.raw+json"
        req = urllib.request.Request(
            self._url_sin_cache(url), headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read()
        except Exception:
            return None

    def leer_archivo(self, ruta_repo):
        return self.transporte(RAW + ruta_repo)

    def leer_archivo_api(self, ruta_repo):
        return self.transporte(API_CONTENTS + ruta_repo +
                               "?ref=main")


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
        if vistas[0][0] > _clave_version(version_actual):
            return {"nueva": datos,
                    "version_github": datos["version"],
                    "via": "raw", "error": ""}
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
    return {"nueva": nueva, "version_github": version,
            "via": via, "error": ""}


def hay_version_nueva(cliente, version_actual):
    """Solo versión MAYOR que la actual. Una menor o igual (caché
    vieja de raw, diag-fa1a) no es actualización: ignorarla."""
    return revisar_version(cliente, version_actual)["nueva"]


def sha256_hex(contenido):
    return hashlib.sha256(contenido).hexdigest()


# Nunca se reemplazan al actualizar: calibración, sesión de
# WhatsApp y el diagnóstico local quedan intactos.
PROTEGIDOS = ("calibracion.json", "diagnostico-natalia.zip",
              "whatsapp-perfil")


def aplicar_actualizacion(cliente, version_datos, carpeta_programa):
    """Descarga y verifica el hash de TODOS los archivos antes de
    reemplazar ninguno; respalda .bak. (ok, detalle)."""
    archivos = version_datos.get("archivos") or []
    if not archivos:
        return False, "version.json sin archivos"
    descargados = []
    for item in archivos:
        destino = item.get("destino") or ""
        if any(destino.split("/")[0] == p or
               os.path.basename(destino) == p for p in PROTEGIDOS):
            # Protegido en la lista (pasó en 2026.12.17-3 con
            # calibracion.json): se ignora ese archivo, no se
            # bloquea toda la actualización.
            continue
        contenido = None
        # raw primero; si el CDN sirve una copia vieja del
        # archivo (hash distinto: verificado 2026-12-17, raw
        # devolvió -6/-7/-8 alternando aun con cache-busting),
        # reintentar raw una vez y luego bajarlo por la API,
        # que no pasa por ese caché. Solo se acepta con el
        # hash exacto de version.json.
        for leer in (cliente.leer_archivo, cliente.leer_archivo,
                     cliente.leer_archivo_api):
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
        descargados.append((destino, contenido))
    if not descargados:
        return False, "version.json sin archivos actualizables"
    for destino, contenido in descargados:
        ruta = os.path.join(carpeta_programa, destino)
        os.makedirs(os.path.dirname(ruta) or carpeta_programa,
                    exist_ok=True)
        if os.path.exists(ruta):
            try:
                with open(ruta, "rb") as fh:
                    viejo = fh.read()
                with open(ruta + ".bak", "wb") as fh:
                    fh.write(viejo)
            except Exception:
                pass
        tmp = ruta + ".tmp-actualizacion"
        with open(tmp, "wb") as fh:
            fh.write(contenido)
        os.replace(tmp, ruta)
    return True, "%d archivos actualizados" % len(descargados)
