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

    def __init__(self, transporte=None):
        self.transporte = transporte or self._real

    def _real(self, url):
        # Sin caché: raw.githubusercontent cachea y devolvió el
        # version.json anterior (diag-fa1a: programa en -5, la
        # revisión vio -4 y trató de «actualizar» hacia atrás,
        # con hashes que ya no coincidían con los archivos).
        url = url + "?t=%d" % int(time.time())
        req = urllib.request.Request(
            url, headers={"User-Agent": "idleon-minijuegos"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read()
        except Exception:
            return None

    def leer_archivo(self, ruta_repo):
        return self.transporte(RAW + ruta_repo)


def _clave_version(version):
    """«2026.12.17-5» -> (2026, 12, 17, 5) para comparar."""
    try:
        fecha, _, seq = str(version).partition("-")
        partes = [int(p) for p in fecha.split(".")]
        partes.append(int(seq) if seq else 0)
        return tuple(partes)
    except Exception:
        return (0,)


def hay_version_nueva(cliente, version_actual):
    """Solo versión MAYOR que la actual. Una menor o igual (caché
    vieja de raw, diag-fa1a) no es actualización: ignorarla."""
    raw = cliente.leer_archivo("version.json")
    if not raw:
        return None
    try:
        datos = json.loads(raw)
    except Exception:
        return None
    version = datos.get("version")
    if version and _clave_version(version) > \
            _clave_version(version_actual):
        return datos
    return None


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
        contenido = cliente.leer_archivo(item["ruta_repo"])
        if contenido is None:
            return False, "no se pudo bajar " + item["ruta_repo"]
        if sha256_hex(contenido) != item.get("sha256"):
            # Puede ser caché a mitad de subida (version.json de
            # una versión y archivo de otra): reintentar una vez
            # antes de declarar el error.
            contenido = cliente.leer_archivo(item["ruta_repo"])
            if contenido is None or \
                    sha256_hex(contenido) != item.get("sha256"):
                return False, "hash no coincide: " + item["ruta_repo"]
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
