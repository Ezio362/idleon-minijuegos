#!/usr/bin/env python3
"""IdleOn Throwy Darts + Swishy Hoops.
F8: detecta el estado completo, aprende y juega solo, ajustándose del
resultado observado de cada tiro. F9 parada de emergencia.
Sin botones ni sliders de ajuste para Jose.
"""
import copy, datetime, importlib, re, importlib.util, json, math, os, platform, socket, struct, subprocess, sys, threading, time, traceback
import tkinter as tk
from tkinter import ttk, messagebox

try:
    import cv2
    import numpy as np
    _faltan = [m for m in ("mss", "PIL", "pynput")
               if importlib.util.find_spec(m) is None]
    if _faltan:
        raise ImportError(", ".join(_faltan))
except ImportError as _e:
    print("Falta instalar una parte del programa: " + str(_e))
    print("Cierra esta ventana y abre iniciar.bat, se instala solo.")
    raise SystemExit(1)

cv2.setNumThreads(2)  # no saturar todos los núcleos con ROI chicos

BASE = os.path.dirname(os.path.abspath(__file__))  # código + plantillas (temporal si es exe)
_EXE = os.environ.get("IDLEON_EXE")
# Junto al exe: carpeta data (calibración, logs, capturas) y ahí mismo,
# en la carpeta del exe, salen los zip de diagnóstico para Natalia.
EXE_DIR = os.path.dirname(os.path.abspath(_EXE)) if _EXE else BASE
# Un solo diagnóstico que se va actualizando: siempre este nombre fijo,
# sobrescrito en cada generación (motivo y hora van dentro del zip).
DIAGNOSTICO_NOMBRE = "diagnostico-natalia.zip"
# Versión del programa: Natalia sube la nueva al repo privado y
# version.json la anuncia; en modo desarrollo el programa se
# actualiza solo comparando contra esta.
PROGRAMA_VERSION = "2026.12.18-52"

def _ram_proceso_mb():
    """RAM residente del proceso en MB o None (sin inventar).
    Windows: GetProcessMemoryInfo (WorkingSetSize) vía ctypes,
    sin dependencia nueva; Linux/pruebas: /proc/self/status.
    Auditoría v48: RAM nunca se medía (incumplimiento prompt)."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            class _PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD),
                            ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t),
                            ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t),
                            ("PeakPagefileUsage", ctypes.c_size_t),
                            ("PrivateUsage", ctypes.c_size_t)]
            pmc = _PMC(); pmc.cb = ctypes.sizeof(_PMC)
            k32 = ctypes.windll.kernel32
            psapi = ctypes.windll.psapi
            h = k32.GetCurrentProcess()
            if psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
                return {"ram_mb": round(pmc.WorkingSetSize/1048576,1),
                        "ram_pico_mb": round(pmc.PeakWorkingSetSize/1048576,1),
                        "ram_privada_mb": round(pmc.PrivateUsage/1048576,1),
                        "ram_privada_pico_mb": round(pmc.PeakPagefileUsage/1048576,1),
                        "ram_fuente": "GetProcessMemoryInfo"}
            return None
        with open("/proc/self/status") as fh:
            for linea in fh:
                if linea.startswith("VmRSS:"):
                    return {"ram_mb": round(int(linea.split()[1])/1024,1),
                            "ram_pico_mb": None, "ram_fuente": "VmRSS"}
    except Exception:
        return None
    return None
try:
    import desarrollo as _desarrollo
    import whatsapp_envio as _whatsapp
except Exception:
    _desarrollo = None
    _whatsapp = None
DATA_DIR = os.path.join(EXE_DIR, "data") if _EXE else BASE
os.makedirs(DATA_DIR, exist_ok=True)
CFG_PATH = os.path.join(DATA_DIR, "calibracion.json")
LOG_DIR = os.path.join(DATA_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_PATH = os.path.join(
    LOG_DIR, "idleon-minijuegos-" + datetime.datetime.now().strftime("%Y-%m-%d-%H%M%S") + ".log")
_SESION_DESDE = time.time()  # capturas del diagnóstico: solo de esta sesión
_log_lock = threading.RLock()
_cfg_lock = threading.RLock()
_estado_lock = threading.RLock()  # snapshot consistente diagnóstico
_cerrando = False
_instancia_handle = None
_diag_lock = threading.Lock()  # un diagnóstico a la vez: no pisar el temporal
_log_fh = open(LOG_PATH, "a", encoding="utf-8", buffering=1)  # line-buffered

_salida_lineas = []          # (clase, linea) ultimas para la ventana
# Jose 2026-12-17: outputs clasificados en 3: funcionamiento
# (que esta haciendo/estados), errores (fallos, en rojo) y
# logros (lo que va consiguiendo). Todo cae en una de las tres;
# el diagnostico conserva cada evento con su clase.
CLASES_SALIDA = ("funcionamiento", "errores", "logros")
_LOGROS_EVENTOS = (
    "APRENDIDO", "APRENDIZAJE", "DIGITO_APRENDIDO",
    "AVISO_CARACTER_APRENDIDO", "PARTIDA_TERMINADA",
    "ENTRADA_MINIJUEGO", "ITEM_ENCONTRADO",
    "BOTON_ITEMS_ENCONTRADO", "INICIO_CONFIRMADO",
    "MOVIMIENTO_CONFIRMADO", "MINERIA_RECOGIDO",
    "MINERIA_MINERAL", "COOLDOWN_VENCIDO",
    "DESARROLLO_ACTUALIZACION", "ACTUALIZAR_MANUAL_NUEVA",
    "OCR_WINDOWS_OK", "IDLEON_AL_FRENTE", "DIAGNOSTICO")
_ERRORES_MARCAS = (
    "ERROR", "FALLO", "ILEGIBLE", "RECHAZAD", "NO_ENCONTRADO",
    "NO_DISPONIBLE", "NO_OBSERVABLE", "NO_ARRANCA", "NO_ABRIO",
    "NO_ENTRO", "NO_DETECTADO", "SIN_AVANCE", "SIN_CLIC",
    "SIN_FOCO", "SIN_MINERAL", "SIN_LEER", "LOOP_DETECTADO",
    "LOOP_DETENIDO", "PARADA_EMERGENCIA", "RECUPERACION_AGOTADA",
    "OMITIDO", "AMBIGUO", "DEBIL", "PLANTILLA_FALTA",
    "INALCANZABLE", "DESCARTADA", "NO_CONFIRMADO", "INCONSISTENTE",
    "ACTUALIZAR_MANUAL_ERROR", "ADMIN_PERMISOS_BLOQUEADO",
    "SOSPECHOSA")

def clasificar_salida(evento, datos=None):
    """funcionamiento | errores | logros para un evento de log."""
    datos = datos or {}
    ev = str(evento or "").upper()
    if ev in ("ARRANQUE", "AUTOPRUEBA", "DEPENDENCIA", "MONITOR",
              "HOTKEYS", "VENTANA", "MODO_DESARROLLO",
              "PLANTILLA_DEBIL"):
        return "funcionamiento"  # diag-142a: no son errores
    texto = " ".join("%s=%s" % kv for kv in datos.items()
                     if kv[0] != "cfg").lower()
    resultado = str(datos.get("resultado", "")).lower()
    if resultado in ("acierto", "entro", "bullseye", "ok",
                     "mandado", "enviado"):
        return "logros"
    if (resultado in ("fallo", "error", "no_observable")
            or datos.get("ok") is False
            or "ok=false" in texto or "resultado=fallo" in texto):
        return "errores"
    if ev == "BANNER_LECTURA" and datos.get("segundos"):
        return "logros"
    if ev.startswith("XP_MINERIA"):
        return "logros"
    if ev.startswith(_LOGROS_EVENTOS) and not any(
            m in ev for m in ("OMITIDO", "REPETIDO", "ILEGIBLE")):
        return "logros"
    if any(m in ev for m in _ERRORES_MARCAS):
        return "errores"
    if "no pude" in texto or "no confirm" in texto:
        return "errores"
    return "funcionamiento"

def _linea_corta_salida(linea):
    """Version corta para las 3 columnas de la ventana:
    HH:MM:SS EVENTO datos... (el log completo va al diagnostico)."""
    m = re.match(r"\d{4}-\d{2}-\d{2} (\d{2}:\d{2}:\d{2})\.\d+ "
                 r"\[([^\]]+)\] ?(.*)", linea.strip())
    if not m:
        return linea.strip()[:110]
    datos = re.sub(r"\s+", " ", m.group(3)).strip()
    datos = re.sub(r"([,{])", r"\1 ", datos)  # wrap en columna
    return ("%s %s %s" % (m.group(1), m.group(2), datos))[:160]
# Jose 2026-12-17: «el diagnóstico tiene que ayudarte a hacer que
# el programa quede totalmente funcional». Eventos estructurados
# con hora (no solo texto de log): estados, tiros, cooldowns,
# minería, envío WhatsApp paso a paso, loop y aprendizaje.
_EVENTOS_DIAG = []
_EVENTOS_DIAG_CLAVES = (
    "ESTADO", "DECISION", "RESULTADO", "APRENDIZAJE", "SIN_CLIC",
    "LOOP", "RECUPERACION", "PARADA", "SIN_AVANCE", "COOLDOWN",
    "BANNER", "MINERIA", "CTRL", "AVISO", "DESARROLLO", "VENTANA",
    "FOCO", "ITEM", "DIALOGO", "GAME_OVER", "OBJETIVO", "ERROR",
    "INICIO", "CAPTURA", "DIAGNOSTICO", "ACTUALIZ", "SONDA")
_salida_oyentes = []         # callbacks de la ventana (output)

def _a_salida(linea, clase="funcionamiento"):
    if clase not in CLASES_SALIDA:
        clase = "funcionamiento"
    with _log_lock:
        _salida_lineas.append((clase, linea.rstrip("\n")))
        del _salida_lineas[:-300]
        oyentes = list(_salida_oyentes)
    for cb in oyentes:
        try:
            cb(linea, clase)
        except Exception:
            pass

def log(evento, **datos):
    """Escribe una línea con hora y ms: 2026-12-17 00:10:26.123 [EVENTO] clave=valor ..."""
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    partes = []
    for k, v in datos.items():
        if isinstance(v, float):
            v = f"{v:.2f}"
        partes.append(f"{k}={v}")
    linea = f"{ts} [{evento}]" + (" " + " ".join(partes) if partes else "") + "\n"
    clase = clasificar_salida(evento, datos)
    with _log_lock:
        _EVENTOS_DIAG.append({
            "hora": ts, "evento": evento, "clase": clase,
            "datos": {k: (round(v, 2) if isinstance(v, float)
                          else str(v)[:400])
                      for k, v in datos.items()}})
        del _EVENTOS_DIAG[:-1500]
        if not _cerrando:
            try:
                _log_fh.write(linea)
            except Exception:
                pass
    _a_salida(linea, clase)

def log_error(contexto):
    _tb = traceback.format_exc()
    _exc = _tb.strip().splitlines()
    log("ERROR", contexto=contexto,
        detalle=_exc[-1] if _exc else "",
        traceback=" | ".join(_exc[-8:])[:900])
    with _log_lock:
        try:
            _log_fh.write(_tb)
            if not _tb.endswith("\n"):
                _log_fh.write("\n")
        except Exception:
            pass
def _escribir_json_atomico(ruta, datos, indent=1):
    """JSON atómico: temporal único + fsync + replace."""
    carpeta = os.path.dirname(os.path.abspath(ruta))
    os.makedirs(carpeta, exist_ok=True)
    tmp = os.path.join(carpeta, ".%s.tmp-%d-%d" % (
        os.path.basename(ruta), os.getpid(), threading.get_ident()))
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(datos, fh, indent=indent, ensure_ascii=False)
            fh.flush(); os.fsync(fh.fileno())
        os.replace(tmp, ruta)
    finally:
        try:
            if os.path.exists(tmp): os.remove(tmp)
        except OSError:
            pass

def _instancia_unica():
    """True si somos la única instancia. Windows: mutex con nombre;
    resto: lockfile con flock. El handle queda vivo en el proceso."""
    global _instancia_handle
    if _instancia_handle is not None:
        return True
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateMutexW.restype = wintypes.HANDLE
            k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
            h = k32.CreateMutexW(None, False, "IdleOnMinijuegos-" + re.sub(r"[^A-Za-z0-9]", "_", EXE_DIR))
            if not h or ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
                return False
            _instancia_handle = h
            return True
        except Exception:
            pass
    try:
        import fcntl
        fh = open(os.path.join(DATA_DIR, ".instancia.lock"), "a+")
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fh.seek(0); fh.truncate(); fh.write(str(os.getpid())); fh.flush()
        _instancia_handle = fh
        return True
    except Exception:
        return False

def _win32():
    """user32/kernel32/shell32/advapi32 con prototipos 64-bit."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.WinDLL("user32", use_last_error=True)
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    def decl(dll, nombre, resto, args):
        fn = getattr(dll, nombre); fn.restype = resto; fn.argtypes = args
    decl(u, "GetForegroundWindow", wintypes.HWND, [])
    decl(u, "SetForegroundWindow", wintypes.BOOL, [wintypes.HWND])
    decl(u, "IsWindow", wintypes.BOOL, [wintypes.HWND])
    decl(u, "IsWindowVisible", wintypes.BOOL, [wintypes.HWND])
    decl(u, "GetWindowTextW", ctypes.c_int, [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int])
    decl(u, "GetWindowRect", wintypes.BOOL, [wintypes.HWND, ctypes.POINTER(wintypes.RECT)])
    decl(u, "EnumWindows", wintypes.BOOL, [ctypes.c_void_p, wintypes.LPARAM])
    decl(u, "SystemParametersInfoW", wintypes.BOOL, [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT])
    decl(u, "IsZoomed", wintypes.BOOL, [wintypes.HWND])
    decl(u, "IsIconic", wintypes.BOOL, [wintypes.HWND])
    decl(u, "ShowWindow", wintypes.BOOL, [wintypes.HWND, ctypes.c_int])
    decl(u, "SetWindowPos", wintypes.BOOL,
         [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
          ctypes.c_int, ctypes.c_int, wintypes.UINT])
    decl(u, "WindowFromPoint", wintypes.HWND, [wintypes.POINT])
    decl(u, "GetAncestor", wintypes.HWND, [wintypes.HWND, wintypes.UINT])
    decl(u, "GetWindowThreadProcessId", wintypes.DWORD,
         [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)])
    decl(k, "OpenProcess", wintypes.HANDLE, [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD])
    decl(k, "CloseHandle", wintypes.BOOL, [wintypes.HANDLE])
    decl(k, "GetLastError", wintypes.DWORD, [])
    decl(k, "QueryFullProcessImageNameW", wintypes.BOOL, [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)])
    return u, k

def _rect_sin_tapar(juego, area):
    """Rect para la ventana del programa que NO tapa el juego.
    juego/area=(x,y,w,h). None si no cabe sin tapar (pantalla completa)."""
    if not juego:
        x, y, w, h = area
        return (max(320, w // 2), max(320, h), x, y)
    ax, ay, aw, ah = area; gx, gy, gw, gh = juego
    candidatos = []
    if gx - ax >= 340: candidatos.append((gx - ax, ah, ax, ay))
    if ax + aw - (gx + gw) >= 340: candidatos.append((ax + aw - (gx + gw), ah, gx + gw, ay))
    if gy - ay >= 420: candidatos.append((aw, gy - ay, ax, ay))
    if ay + ah - (gy + gh) >= 420: candidatos.append((aw, ay + ah - (gy + gh), ax, gy + gh))
    candidatos = [c for c in candidatos if c[0] >= 320 and c[1] >= 400]
    if not candidatos:
        return None
    return max(candidatos, key=lambda c: c[0] * c[1])

def _solape(a, b):
    """Área de intersección de dos rects (x,y,w,h); 0 = no se tapan."""
    if not a or not b:
        return 0
    ancho = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    alto = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return max(0, ancho) * max(0, alto)

def _solape_interior(a, b, borde=8):
    """Solape del interior visible (sin el borde invisible de
    Windows): diag-2475 el resumen decia 4584 px fantasma
    mientras el log decia 0; el dato bueno es el interior."""
    if not a or not b:
        return 0
    interior = (a[0] + borde, a[1], max(0, a[2] - 2 * borde), a[3])
    return _solape(interior, b)

def _acomodo_sin_solape(juego, area):
    """Mockup aprobado Jose 2026-12-18: app automatica en la
    mitad izquierda, juego acomodado en la mitad derecha,
    sin taparlo. Siempre pantalla partida."""
    ax, ay, aw, ah = area
    mitad = max(320, aw // 2)
    prog = (mitad, max(320, ah), ax, ay)
    juego_nuevo = (ax + mitad, ay, max(320, aw - mitad), ah)
    return prog, juego_nuevo, "pantalla_partida"

def _rects_cercanos(a, b, tol=32):
    """True si dos rects (x,y,w,h) son el mismo acomodo salvo
    bordes invisibles/ajustes del gestor de ventanas."""
    if not a or not b:
        return False
    return all(abs(int(x) - int(y)) <= tol for x, y in zip(a, b))

def _ventana_manual_guardada(cfg, area):
    """Rect (x,y,w,h) que Jose acomodo a mano y quedo guardado,
    o None. Solo vale si sigue visible en el area actual: si
    cambio de monitor/resolucion y quedaria fuera, no se usa
    (arranque normal mitad izquierda) en vez de abrir fuera."""
    v = (cfg or {}).get("ventana") or {}
    if not isinstance(v, dict) or not v.get("manual"):
        return None
    try:
        x, y = int(v["x"]), int(v["y"])
        w, h = int(v["ancho"]), int(v["alto"])
    except Exception:
        return None
    if w < 320 or h < 300:
        return None
    ax, ay, aw, ah = area
    # Visible de verdad: al menos 200x150 dentro del area.
    if _solape((x, y, w, h), area) < 200 * 150:
        return None
    return (x, y, w, h)

def _juego_manual_guardado(cfg):
    v = (cfg or {}).get("ventana_juego") or {}
    return bool(isinstance(v, dict) and v.get("manual"))

def _rect_juego_actual():
    """(rect (x,y,w,h), hwnd) de la ventana del juego ahora mismo,
    o (None, None). La enfocada manda; si no, la más grande."""
    mejor = None
    for v in _ventanas_juego().get("ventanas") or []:
        x0, y0, x1, y1 = v["rect"]
        if x1 - x0 < 200 or y1 - y0 < 150:
            continue
        clave = (bool(v.get("enfocada")), (x1 - x0) * (y1 - y0))
        if mejor is None or clave > mejor[0]:
            mejor = (clave, (x0, y0, x1 - x0, y1 - y0),
                     int(v.get("hwnd") or 0) or None)
    if mejor is None:
        return None, None
    return mejor[1], mejor[2]

# Watchdog de progreso: si con F8 activo pasan estos segundos sin un
# avance real (ver App._marcar_avance), el programa se detiene solo y
# genera el diagnóstico con motivo «sin_avance» para Natalia. Las
# esperas legítimas con cuenta regresiva (cooldown de ambas
# actividades, pausa de protección, reintentos programados, presión
# larga, observación del tiro) pausan este conteo, no lo disparan.
LIMITE_SIN_AVANCE_S = 90.0

# Detector de loop: historial de transiciones de estado y acciones con
# clic de los últimos minutos. Si una secuencia de 2-4 estados/acciones
# se repite 3+ veces, la misma acción con clic se repite 5+ veces sin
# cambio de estado útil, o hay alternancia A-B-A-B sostenida, todo sin
# pasar por un hito real (tiro, resultado, actividad terminada,
# cooldown: esos reinician el historial), el programa se detiene solo
# y genera el diagnóstico con motivo «loop» para Natalia.
LOOP_VENTANA_S = 300.0
LOOP_SECUENCIA_REPETICIONES = 3
LOOP_ACCION_REPETICIONES = 5
# diag-9c03: jugando<->aprendiendo en canastas sin clicar; cada
# deteccion intentaba una recuperacion que BORRABA el historial y
# regalaba otros 90 s, asi el loop duro 4:22 y Jose a los 3:30
# seguia sin envio (0 datos nuevos y minimo 5 min recopilando).
# Ahora la recuperacion da una gracia corta, no borra la evidencia
# y el episodio de atasco tiene tope: pasado eso, parada + envio
# inmediato aunque no haya datos nuevos ni 5 min.
RECUPERACION_GRACIA_S = 25.0
RECUPERACION_MAX_EPISODIO = 3
ATASCO_EPISODIO_MAX_S = 120.0

# Cooldown por actividad: solo bloquea la actividad que el banner real
# nombró/confirmó en ESTA sesión (o la que se intentó y el juego
# rechazó con banner). Un cooldown persistido de una corrida anterior,
# o el temporizador conservador sin dígitos legibles, NO bloquea la
# otra actividad: esa se intenta de verdad y recién si el juego la
# rechaza con su banner se registra su cooldown. Si el banner trae
# segundos legibles, esos mandan (no se les suma un conservador mayor).
COOLDOWN_CONSERVADOR_S = 600.0   # solo tras varios reintentos cortos
COOLDOWN_ESPERA_CORTA_S = 20.0   # banner sin dígitos legibles: re-verificar
COOLDOWN_REINTENTOS_CORTOS = 3   # intentos cortos antes del conservador
COOLDOWN_REVERIFICAR_TRAS_S = 120.0  # conservador: reintentar pasado esto
NOMBRES_ACTIVIDAD = {"darts": "dardos", "hoops": "canastas"}
# Checkboxes que pide Jose (no es ajuste fino, es qué hacer):
# marca los que quiera, cualquier combinación. Los tres = hacer todo.
CHECKS_HACER = {"minar": "Minar/Talar", "darts": "Dardos", "hoops": "Canastas"}
# Minería mientras ambas actividades están en cooldown confirmado
# (pedido de Jose 2026-12-17): presionar Ctrl derecho para minar
# más rápido y recoger los minerales clicándolos. Jose pidió
# averiguar el cooldown real de Ctrl para hacerlo lo más eficiente
# posible: la primera minería (y luego solo si la confianza fue
# baja o pasaron varias sesiones) corre un barrido de intervalos
# contando IMPACTOS visuales del pico por segundo (movimiento y
# destello/partículas en la zona del golpe tras cada Ctrl; Jose
# 2026-12-17: la velocidad se mide con el impacto del pico, no
# con ores ni experiencia). Elige el intervalo con más
# impactos/s sin perder golpes y lo persiste. Ores/XP del bloque
# quedan solo como estadística, nunca eligen. Sin impactos
# medibles no se inventa un óptimo: queda 0.5 s y la tabla con
# la serie frame a frame va en el diagnóstico.
MINERIA_CTRL_INTERVALO_S = 0.5
MINERIA_CTRL_MIN_S = 0.15
MINERIA_CTRL_MAX_S = 0.8
# Botones -/+ de la tarjeta MINERIA (mockup aprobado por Jose
# 2026-12-18): + mina mas rapido (Ctrl mas seguido, intervalo
# menor), - mas lento. Paso de 0.05 s; el valor manual manda
# sobre la calibracion automatica y no lo pisa.
MINERIA_CTRL_PASO_MANUAL_S = 0.05
# Orden del barrido: primero 0.5 y valores que acotan rápido el
# cooldown probable, para que una tabla parcial (venció un
# cooldown a mitad) ya diga algo; se reanuda en la próxima minería.
# Barrido fino 0.25-0.70 de 0.05, intercalado (no en orden) para
# que un cambio del mapa no se confunda con un intervalo. Bloques
# cortos: la minería entre cooldowns suele durar ~20 s.
MINERIA_CAL_ORDEN = [0.5, 0.35, 0.65, 0.4, 0.55, 0.3, 0.45, 0.6,
                     0.25, 0.7]
MINERIA_CAL_BASELINE_S = 1.5     # sin Ctrl: ruido/animación ambiente
MINERIA_CAL_LOCALIZAR_S = 3.0    # localizar la zona del golpe
MINERIA_CAL_BLOQUE_S = 3.2       # duración de cada intervalo
# v2 (diag-0323/0331): la dif media en una zona enorme diluía el
# golpe. v3 midió EXP de avisos por bloque; Jose la descartó
# (2026-12-17): la velocidad es el impacto del pico. v4 localiza
# la zona del golpe por movimiento SOLO tras presionar (mapa
# diferencial contra el ambiente), mide baseline sin Ctrl con
# umbrales robustos (mediana/MAD, no p90: en diag-2381 el p90
# ambiente puso el umbral en 0.28 y ningún golpe lo cruzó) y
# cuenta inicios de impacto (movimiento del pico/roca o destello
# de partículas) atribuidos a cada pulsación, sin doble conteo.
MINERIA_CAL_VERSION = 4
def _mineria_rafaga_sin_duplicados(candidatos):
    """Candidatos de recogida (intentos, x, spot, drop) sin
    repetir sitio: dos detecciones del mismo spot clicaban la
    misma pila dos veces en la rafaga -41 y al verificar cada
    pendiente del sitio contaba sigue/no_recogido (dos sitios
    asi pausaban la recogida 5 min por falsa sospecha de
    inventario lleno). Drops vecinos a ~15 px son drops
    reales distintos (diag-0323: centros 115/130/146) y se
    clican todos, como pidio Jose."""
    salida = []
    spots = set()
    for cand in candidatos:
        if cand[2] in spots:
            continue
        spots.add(cand[2])
        salida.append(cand)
    return salida

# Recogida de drops cada 10 s sin dejar de minar (Jose
# 2026-12-17): entre recogidas el Ctrl sigue a su ritmo; el clic
# de recogida no reinicia ni pausa el horario del Ctrl.
MINERIA_RECOGIDA_CADA_S = 10.0
# Ventana tras presionar donde un impacto nuevo se atribuye a esa
# pulsación (latencia de la animación del pico).
MINERIA_IMPACTO_VENTANA_S = (0.02, 0.42)
MINERIA_CAL_RECALIBRAR_SESIONES = 10
# Zona medida (fracciones de la ventana): personaje/nodo, fuera del
# HUD, la barra inferior y el inventario/quest de la derecha.
MINERIA_CAL_ZONA = (0.05, 0.10, 0.65, 0.85)
# Recogida de drops (diag-0323: clicaba [137,263] y el drop seguía
# ahí, acumulándose hasta 3): la plantilla vieja era un recorte de
# escena (drop + pila de lingotes) y su centro caía arriba del
# icono, con confianza 0.39-0.55 fluctuante y un solo drop de 3.
# Ahora el detector principal es el contorno negro del icono con
# interior brillante (cualquier mineral), que da el centro real y
# todos los drops visibles; las plantillas quedan de respaldo con
# desplazamiento al centro real del icono. Tras clicar se verifica
# que el drop desapareció; si sigue, se reintenta con pequeños
# desplazamientos y luego se deja ese sitio en pausa, sin insistir
# infinito ni abandonar los demás drops.
MINERIA_DROP_OFFSETS = [(0, 0), (0, 4), (-4, 2), (4, 2), (0, -4),
                        (-6, -2), (6, -2)]
MINERIA_DROP_PAUSA_SITIO_S = 30.0
MINERIA_PLANTILLA_OFFSET = {"oro": (-5, 9), "gris": (0, 2)}

def _panel_chat_juego_abierto(frame):
    """Panel de chat del juego abierto (Map/Guild/Server, azul
    marino arriba a la izquierda). Diag-33 pantalla-completa:
    0.87 de la zona es azul marino; sin panel 0.00. Umbral 0.35."""
    try:
        H, W = frame.shape[:2]
        z = frame[int(H * 0.27):int(H * 0.42),
                  10:int(W * 0.32)].astype(int)
        if z.size == 0:
            return False
        azul = ((z[:, :, 2] > z[:, :, 0] + 20)
                & (z[:, :, 2] >= 35) & (z[:, :, 0] < 60)
                & (z[:, :, 1] < 90))
        return float(azul.mean()) > 0.35
    except Exception:
        return False

def _motivo_zona_prohibida_mineria(x, y, W, H, inv_abierto=False,
                                   panel_chat=False):
    """Motivo si un clic de recogida caeria en icono de chat,
    avisos, portal/borde, HUD, inventario o panel de chat.
    Coordenadas de ventana; se normaliza a 960 de ancho."""
    if not W or not H:
        return "sin_geometria"
    esc = 960.0 / W
    xn, yn, hn = x * esc, y * esc, H * esc
    if xn < 44 and yn > hn * 0.55:
        return "icono_chat_avisos"
    if xn < 24 or xn > 936:
        return "borde_portal"
    if yn < hn * 0.09 or yn > hn * 0.84:
        return "hud"
    if inv_abierto and xn > 960 * 0.55:
        return "inventario_abierto"
    if panel_chat and xn < 350 and hn * 0.20 < yn < hn * 0.50:
        return "panel_chat_abierto"
    return None

def _difuminar_panel_chat_juego(img):
    """Privacidad diagnostico: el texto del chat del juego no va
    legible en capturas/recortes (diag-33 lo traia completo)."""
    try:
        if not _panel_chat_juego_abierto(img):
            return img
        H, W = img.shape[:2]
        out = img.copy()
        y0, y1, x1 = int(H * 0.24), int(H * 0.50), int(W * 0.35)
        out[y0:y1, :x1] = cv2.GaussianBlur(
            out[y0:y1, :x1], (0, 0), 12)
        return out
    except Exception:
        return img

def _mineria_contar_golpes(serie, umbral, separacion=0.12):
    """Golpes visibles en una serie [(t, dif)]: cruces del umbral
    de cambio de escena con refractario, para que la animación de
    un golpe (varios frames moviéndose) cuente una sola vez."""
    golpes = 0
    ultimo = -1e9
    prev = 0.0
    for t, dif in serie:
        if dif >= umbral and prev < umbral and t - ultimo >= separacion:
            golpes += 1
            ultimo = t
        prev = dif
    return golpes

def _mineria_impactos_serie(serie, umbral_mov, umbral_flash=None,
                            refractario=0.16):
    """Inicios de impacto del pico en una serie frame a frame.

    serie: [(t, mov)] o [(t, mov, flash)] con mov = fracción de
    píxeles que cambian en la zona del golpe y flash = fracción
    que se ilumina de golpe (destello/partículas del impacto).
    Un impacto empieza cuando algún canal cruza su umbral viniendo
    de abajo; la animación completa (levantar, golpear, partículas)
    cuenta una vez: no hay otro inicio hasta que la señal cae bajo
    el 65% del umbral y pasó el refractario."""
    if umbral_flash is None:
        umbral_flash = float("inf")
    onsets, activo, ultimo = [], False, -1e9
    for muestra in serie:
        t, mov = muestra[0], muestra[1]
        flash = muestra[2] if len(muestra) > 2 else 0.0
        fuerte = mov >= umbral_mov or flash >= umbral_flash
        debil = mov < 0.65 * umbral_mov \
            and flash < 0.65 * umbral_flash
        if fuerte and not activo and t - ultimo >= refractario:
            onsets.append(t)
            ultimo = t
        if fuerte:
            activo = True
        elif debil:
            activo = False
    return onsets

def _mineria_atribuir_impactos(pulsaciones_t, onsets,
                               ventana=MINERIA_IMPACTO_VENTANA_S):
    """(respuestas, latencias): cada impacto se atribuye a lo sumo
    a UNA pulsación (la primera cuya ventana lo contiene). Sin
    esto, a intervalo corto el mismo impacto contaba para dos
    pulsaciones y la fracción salía inflada."""
    usados, latencias = set(), []
    for to in onsets:
        # la pulsacion mas cercana antes del impacto: a intervalo
        # corto la primera ventana robaria impactos del siguiente
        candidatas = [(to - tp, k) for k, tp in
                      enumerate(pulsaciones_t)
                      if k not in usados
                      and ventana[0] <= to - tp <= ventana[1]]
        if candidatas:
            lat, k = min(candidatas)
            usados.add(k)
            latencias.append(round(lat, 3))
    return len(latencias), latencias

def _mineria_umbrales_impacto(baseline_serie):
    """Umbrales (mov, flash) desde el baseline sin presionar:
    mediana + MAD robustos con piso y techo. El p90 ambiente de
    la v2 (diag-2381: umbral 0.28, cero respuestas) incluía los
    propios golpes/ambiente; la mediana no."""
    def umbral(valores, piso, techo):
        if not valores:
            return piso
        med = float(np.median(valores))
        mad = float(np.median([abs(v - med) for v in valores]))
        return round(min(techo, max(piso, med * 1.8,
                                    med + 8 * 1.4826 * mad)), 4)
    movs = [m[1] for m in baseline_serie]
    flashes = [m[2] for m in baseline_serie if len(m) > 2]
    return (umbral(movs, 0.006, 0.10),
            umbral(flashes, 0.0015, 0.03))

def _mineria_cal_elegir(tabla):
    """Intervalo eficiente desde la tabla del barrido v4.

    tabla: {intervalo: {pulsaciones, respuestas (impactos
    atribuidos), impactos_s, fraccion, impactos_sin_ctrl_s}}.
    Manda impactos/s: se elige el intervalo con más impactos del
    pico por segundo sin perder golpes; entre casi-empates se
    prefiere el de mayor fracción (menos pulsaciones
    desperdiciadas). Ores/XP no entran aquí. Sin impactos
    medibles, o con impactos que ya ocurrían igual sin Ctrl
    (ambiente), no se elige nada: confianza baja y queda 0.5 s."""
    filas = []
    for k, v in (tabla or {}).items():
        try:
            iv = float(k)
            puls = int(v.get("pulsaciones", 0))
            resp = int(v.get("respuestas", 0))
            isg = float(v.get("impactos_s",
                              v.get("golpes_s", 0.0)))
            fr = float(v.get("fraccion", 0.0))
            sin_ctrl = v.get("impactos_sin_ctrl_s")
        except Exception:
            continue
        if puls >= 5 and not v.get("insuficiente"):
            filas.append({"intervalo": iv, "pulsaciones": puls,
                          "respuestas": resp, "impactos_s": isg,
                          "fraccion": fr,
                          "sin_ctrl": (float(sin_ctrl)
                                       if sin_ctrl is not None
                                       else None)})
    filas.sort(key=lambda f: f["intervalo"])
    if not filas:
        return {"elegido": None, "confianza": "baja",
                "cooldown_estimado_s": None,
                "razon": "sin intervalos medidos con suficientes "
                         "pulsaciones"}
    max_is = max(f["impactos_s"] for f in filas)
    if max_is < 0.3:
        return {"elegido": None, "confianza": "baja",
                "cooldown_estimado_s": None,
                "razon": "casi no se vieron impactos del pico "
                         "(máx %.2f impactos/s): la métrica no es "
                         "confiable en esta pantalla" % max_is}
    base = max([f["sin_ctrl"] for f in filas
                if f["sin_ctrl"] is not None], default=None)
    mejor_fr = max(f["fraccion"] for f in filas)
    if base is not None and base > 0 and max_is <= base * 1.2:
        return {"elegido": None, "confianza": "baja",
                "cooldown_estimado_s": None,
                "razon": "los impactos ya ocurrían sin Ctrl "
                         "(%.2f/s sin presionar contra %.2f/s "
                         "máx): es ambiente/auto-minado, no "
                         "respuesta al Ctrl" % (base, max_is)}
    candidatos = [f for f in filas if f["fraccion"] >= 0.85
                  and f["impactos_s"] >= 0.92 * max_is]
    if candidatos:
        tope = max(f["impactos_s"] for f in candidatos)
        casi = [f for f in candidatos
                if f["impactos_s"] >= 0.97 * tope]
        elegido = max(casi, key=lambda f: (f["fraccion"],
                                           f["intervalo"]))
        menores = [f for f in filas
                   if f["intervalo"] < elegido["intervalo"]]
        acotado = any(f["fraccion"] < 0.85 for f in menores)
        confianza = "alta" if (acotado
                               and elegido["fraccion"] >= 0.9
                               and elegido["impactos_s"]
                               >= 0.95 * max_is) else "media"
        cd_est = None
        if menores:
            cd_est = [menores[-1]["intervalo"], elegido["intervalo"]]
        return {"elegido": elegido["intervalo"],
                "confianza": confianza,
                "cooldown_estimado_s": cd_est,
                "razon": "más impactos del pico sin perder "
                         "golpes: %.2f impactos/s (máx %.2f), "
                         "fracción %.2f%s"
                         % (elegido["impactos_s"], max_is,
                            elegido["fraccion"],
                            "" if acotado else
                            "; sin intervalo menor que falle, el "
                            "cooldown podría ser aún menor")}
    mejor = max(filas, key=lambda f: f["impactos_s"])
    ordenados = sorted(filas, key=lambda f: -f["impactos_s"])
    min_is = min(f["impactos_s"] for f in filas)
    # Impactos/s planos con fracción que sube al alargar: el
    # cooldown del golpe es >= el intervalo mayor probado; el
    # mayor da los mismos impactos/s desperdiciando menos Ctrl.
    if len(filas) >= 5 and min_is > 0 and max_is / min_is < 1.15 \
            and filas[-1]["fraccion"] >= 0.7 \
            and filas[-1]["fraccion"] > filas[0]["fraccion"]:
        elegido = filas[-1]
        return {"elegido": elegido["intervalo"],
                "confianza": "media",
                "cooldown_estimado_s": None,
                "razon": "impactos/s planos (%.2f) en todo el "
                         "barrido y fracción %.2f en el mayor: el "
                         "cooldown parece >= %.2f s; elijo el "
                         "mayor probado, mismos impactos/s sin "
                         "desperdiciar pulsaciones"
                         % (elegido["impactos_s"],
                            elegido["fraccion"],
                            elegido["intervalo"])}
    if len(ordenados) >= 2 and mejor["impactos_s"] >= 0.8 \
            and mejor["impactos_s"] >= 1.25 * ordenados[1]["impactos_s"]:
        return {"elegido": mejor["intervalo"], "confianza": "media",
                "cooldown_estimado_s": None,
                "razon": "el de más impactos del pico por segundo "
                         "con diferencia clara: %.2f impactos/s "
                         "contra %.2f del siguiente"
                         % (mejor["impactos_s"],
                            ordenados[1]["impactos_s"])}
    if mejor["fraccion"] >= 0.7:
        return {"elegido": mejor["intervalo"], "confianza": "media",
                "cooldown_estimado_s": None,
                "razon": "ningún intervalo llegó a fracción 0.85; "
                         "el de más impactos/s (%.2f, fracción "
                         "%.2f)" % (mejor["impactos_s"],
                                    mejor["fraccion"])}
    # diag-142a: no descartar el mejor medido claro aunque la
    # fracción no llegue; se usa con confianza baja dicha.
    if mejor["impactos_s"] >= 0.8:
        return {"elegido": mejor["intervalo"],
                "confianza": "baja",
                "cooldown_estimado_s": None,
                "razon": "ningún intervalo tuvo impacto casi por "
                         "pulsación (mejor fracción %.2f); uso el "
                         "de más impactos/s medido (%.2f) con "
                         "confianza baja"
                         % (mejor_fr, mejor["impactos_s"])}
    return {"elegido": None, "confianza": "baja",
            "cooldown_estimado_s": None,
            "razon": "ningún intervalo tuvo impacto casi por "
                     "pulsación (mejor fracción %.2f): no invento "
                     "un óptimo" % mejor_fr}

def _error_visible(err, tope=250.0):
    """Error predicho para ventana: fuera del tablero no se
    muestra una extrapolacion absurda (+836px en foto v22: el
    angulo detectado estaba fuera de la oscilacion real y el
    modelo extrapolo 60 grados x 12px). Se acota y se dice."""
    if err is None:
        return "sin leer"
    if abs(err) > tope:
        return "%s%.0fpx (fuera del tablero)" % (
            ">+" if err > 0 else "<-", tope)
    return "%+.0fpx" % err

def _fmt_seg(seg):
    """Segundos -> '45 s' / '7:49' / '1:02:03' para la ventana."""
    seg = max(0, int(round(seg)))
    if seg < 60:
        return "%d s" % seg
    m, s = divmod(seg, 60)
    if m < 60:
        return "%d:%02d" % (m, s)
    h, m = divmod(m, 60)
    return "%d:%02d:%02d" % (h, m, s)

def _texto_cooldown(nombre, estado, ahora):
    """Línea de cooldown para la ventana. estado: dict con tipo
    sin_leer/listo/cooldown, hasta (epoch) y confirmado (los
    segundos salieron del banner). Cuenta regresiva local."""
    tipo = (estado or {}).get("tipo", "sin_leer")
    if tipo == "listo":
        return "%s: listo" % nombre
    if tipo == "cooldown":
        falta = float(estado.get("hasta", 0)) - ahora
        if falta <= 0:
            return "%s: listo" % nombre
        if estado.get("confirmado"):
            return "%s: %s" % (nombre, _fmt_seg(falta))
        if estado.get("visto_sin_bloquear"):
            return ("%s: visto en banner %s (sin confirmar, "
                    "no bloquea)" % (nombre, _fmt_seg(falta)))
        return ("%s: en cooldown, tiempo sin leer "
                "(reintento en %s)" % (nombre, _fmt_seg(falta)))
    return "%s: sin leer aún" % nombre

def _glifo_norm(bitmap):
    """Bitmap de un dígito normalizado a 14x18 (0/1 float) para
    comparar glifos de distinto tamaño de ventana."""
    b = (np.asarray(bitmap) > 0).astype(np.uint8) * 255
    if b.size == 0 or not b.any():
        return np.zeros((18, 14), np.float32)
    ys, xs = np.where(b > 0)
    rec = b[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    h, w = rec.shape
    nw = max(1, min(14, round(14 * w / max(h, 1))))
    r = cv2.resize(rec, (nw, 18), interpolation=cv2.INTER_AREA)
    lienzo = np.zeros((18, 14), np.uint8)
    x0 = (14 - nw) // 2
    lienzo[:, x0:x0 + nw] = r
    return lienzo.astype(np.float32) / 255.0

def _clasificar_glifo(bitmap, plantillas):
    """(dígito|None, confianza) comparando el glifo normalizado
    contra plantillas {dígito: [bitmap,...]} por correlación.
    Exige confianza alta y margen sobre el segundo: si duda,
    devuelve None y el dígito queda por aprender, no se adivina."""
    g = _glifo_norm(bitmap)
    if not g.any():
        return None, 0.0
    puntajes = []
    for digito, lista in (plantillas or {}).items():
        mejor = 0.0
        for tpl in lista:
            t = _glifo_norm(tpl)
            if not t.any():
                continue
            inter = float(np.minimum(g, t).sum())
            union = float(np.maximum(g, t).sum())
            mejor = max(mejor, inter / union if union else 0.0)
        puntajes.append((mejor, digito))
    if not puntajes:
        return None, 0.0
    puntajes.sort(reverse=True)
    mejor, digito = puntajes[0]
    segundo = puntajes[1][0] if len(puntajes) > 1 else 0.0
    if mejor >= 0.58 and mejor - segundo >= 0.09:
        return digito, round(mejor, 3)
    return None, round(mejor, 3)

def _candidatos_glifo(bitmap, plantillas):
    """[(dígito, score)] ordenado: evidencia de cada lectura de
    cooldown (qué más pudo ser cada glifo)."""
    g = _glifo_norm(bitmap)
    if not g.any():
        return []
    salida = []
    for digito, lista in (plantillas or {}).items():
        mejor = 0.0
        for tpl in lista:
            t = _glifo_norm(tpl)
            if not t.any():
                continue
            inter = float(np.minimum(g, t).sum())
            union = float(np.maximum(g, t).sum())
            mejor = max(mejor, inter / union if union else 0.0)
        salida.append((str(digito), round(mejor, 3)))
    salida.sort(key=lambda par: -par[1])
    return salida

def _deducir_digitos_temporal(observaciones):
    """Auto-etiquetado seguro: un glifo solo se etiqueta si TODAS
    las referencias completas compatibles coinciden en el dígito.
    Si dos referencias discrepan, no se etiqueta (borrable luego
    con _olvidar_digito_aprendido si una etiqueta vieja falla)."""
    completas = [o for o in observaciones
                 if o.get("patron") and "?" not in o["patron"]]
    candidatos = {}  # id(glifo) -> (set digitos, glifo)
    for obs in observaciones:
        patron = obs.get("patron") or ""
        if "?" not in patron or not obs.get("glifos"):
            continue
        for ref in completas:
            esperado = int(ref["patron"]) - round(obs["t"] - ref["t"])
            texto = str(esperado)
            if esperado <= 0 or len(texto) != len(patron):
                continue
            if any(p != "?" and p != c for p, c in zip(patron, texto)):
                continue
            for p_, c, glifo in zip(patron, texto, obs["glifos"]):
                if p_ == "?":
                    ent = candidatos.setdefault(id(glifo), (set(), glifo))
                    ent[0].add(c)
    aprendidos = {}
    for digitos, glifo in candidatos.values():
        if len(digitos) == 1:
            aprendidos.setdefault(next(iter(digitos)), []).append(glifo)
    return aprendidos

def _consistencia_cooldown(previa, segundos, ahora,
                           jugo_desde=False):
    """Verificacion entre lecturas del banner. previa: dict
    {t, segundos, actividad} de la ultima lectura aceptada de
    ESA actividad. El cooldown baja 1/s: lo esperado ahora es
    previa.segundos - dt. Si la lectura nueva se aleja >4 s de
    lo esperado (salto arriba = banner de la otra o digito mal
    leido; salto abajo = digito mal leido) y no se jugo la
    actividad entre lecturas, es sospechosa: no se acepta hasta
    que una segunda lectura la confirme contando hacia abajo.
    Devuelve (ok, esperado|None, diferencia)."""
    if not previa or jugo_desde or segundos is None:
        return True, None, 0
    dt = ahora - float(previa.get("t") or ahora)
    if dt < 0 or dt > 180:
        return True, None, 0
    esperado = float(previa["segundos"]) - dt
    if esperado <= 0:
        return True, esperado, 0
    dif = float(segundos) - esperado
    return abs(dif) <= 4.0, esperado, dif

def _respuesta_ctrl(pulsaciones_t, serie, umbral):
    """Respuestas por pulsación: impactos visibles (inicios en la
    zona del golpe) atribuidos a cada pulsación, sin doble
    conteo. serie: [(t, dif)] o [(t, mov, flash)]."""
    if umbral is None:
        return 0
    onsets = _mineria_impactos_serie(serie, umbral)
    respuestas, _lat = _mineria_atribuir_impactos(
        pulsaciones_t, onsets)
    return respuestas

def _tasas_mineria(stats, ahora):
    """Totales y por hora desde que inició la corrida (F8), con
    el tiempo SOLO minando como denominador de las tasas."""
    tiempo = float(stats.get("tiempo_minando_s", 0.0))
    if stats.get("minando_desde"):
        tiempo += max(0.0, ahora - stats["minando_desde"])
    horas = tiempo / 3600.0
    # Jose 03:44: la fuente buena es el aviso abajo a la
    # izquierda (+N EXP / +N GOLD ORE), no contar drops: un drop
    # puede traer mas de 1 ore y la barra se lee tarde. Drops y
    # barra quedan de respaldo si nunca se leyo un aviso.
    if stats.get("avisos_leidos"):
        ores = int(stats.get("ores_avisos_total", 0))
        por_tipo = dict(stats.get("ores_avisos_por_tipo", {}))
        fuente_ores = "avisos abajo a la izquierda"
    else:
        ores = int(stats.get("ores_total", 0))
        por_tipo = dict(stats.get("ores_por_tipo", {}))
        fuente_ores = "drops recogidos (respaldo, sin avisos leidos)"
    xp_avisos = int(stats.get("xp_avisos_total", 0) or 0)
    xp_barra = stats.get("xp_ganada_barra", stats.get("xp_ganada"))
    # diag-1afa5b02: avisos EXP sumaron 5094 y la barra subio
    # 11191: el delta de avisos descarta +23 repetidos identicos
    # sin hueco visible entre lecturas. La barra es el contador
    # del juego: si supera a los avisos, manda la barra.
    if xp_barra is not None and int(xp_barra) > xp_avisos:
        xp = int(xp_barra)
        fuente_xp = "barra de XP (avisos subcuentan repetidos)"
    else:
        xp = xp_avisos if xp_avisos else xp_barra
        fuente_xp = ("avisos abajo a la izquierda" if xp_avisos
                     else "barra de XP (respaldo)")
    return {"tiempo_minando_s": round(tiempo, 1),
            "recursos_total": ores,
            "recursos_por_tipo": por_tipo,
            "recursos_hora": round(ores / horas, 1)
                if horas > 0.001 else None,
            "ores_total": ores,
            "ores_por_tipo": por_tipo,
            "fuente_ores": fuente_ores, "fuente_xp": fuente_xp,
            "avisos_leidos": int(stats.get("avisos_leidos", 0)),
            "drops_recogidos_respaldo": int(
                stats.get("ores_total", 0)),
            "ores_hora": round(ores / horas, 1) if horas > 0.001 else None,
            "xp_ganada": xp,
            "xp_hora": (round(xp / horas) if xp is not None
                        and horas > 0.001 else None)}


def _normalizar_tipo_ore(tipo):
    """diag-1afa5b02: los glifos leyeron OGOLD/GOD/HGOLD ORE
    (27 de 368 ores) y el desglose por tipo salia falso.
    Variantes con GOLD al final o GOD/GOL son GOLD ORE."""
    t = (tipo or "").upper().strip()
    base = t[:-4].strip() if t.endswith(" ORE") else t
    if base.endswith("GOLD") or base in ("GOD", "GOL", "GLD"):
        return "GOLD ORE"
    # diag-33: COPPER se leyó HOPPER/OOPPER/OPPER y el
    # desglose inventó minerales que no existen.
    if base.endswith("OPPER") or base in (
            "COPPE", "COPPR", "COPER", "HOPPER"):
        return "COPPER ORE"
    return t

# ---------- minar/talar: aprendizaje por lugar y recurso ----------
# Jose 2026-12-18: puede cambiar de lugar de minar, de ore, y
# tambien talar logs. La calibracion global mezclaba lugares:
# zona de golpe, umbrales y tabla de un sitio contaminaban otro
# (y un log ni se contaba: los avisos solo entendian ORE/EXP).
# Contexto = recurso leido del aviso (+N GOLD ORE / +N OAK LOG)
# + huella de la escena (lugar). Cada contexto aprende su zona,
# umbrales, tabla/elegido y estadisticas; volver a un lugar
# reusa lo aprendido ahi. Alternativas descartadas: selector
# manual (Jose: que aprenda solo), solo recurso (mismo ore en
# otro lugar confluye), solo huella (mismo lugar, otro nodo/
# arbol confluye), OCR de nombre de mapa (no hay nombre fiable
# en pantalla). Huella 16x9 cuantizada /16 sobre el contenido
# sin HUD/avisos: medido en frames reales diag-c3b343f6 misma
# escena dist max 0.158, personaje 0.29, banner encima 0.21,
# camara corrida 60px 0.56, otra escena min 4.19 -> umbral 0.45
# (auditoria-v49/exp_huella2.py).
MINAR_TALAR_UMBRAL_LUGAR = 0.45
MINAR_TALAR_MAX_PERFILES = 24
_RECURSO_SUFIJOS = ("ORE", "LOG", "LOGS", "FIBRES", "FIBERS",
                    "ROLLS", "HIVE", "LEAVES")

def _normalizar_tipo_recurso(tipo):
    """'OAK LOGS'/'oak log' -> 'OAK LOG'; ORE con sus variantes
    de glifos ya conocidas. Sin inventar: lo demas tal cual."""
    t = re.sub(r"\s+", " ", (tipo or "").upper().strip())
    if t.endswith(" ORE") or t == "ORE":
        return _normalizar_tipo_ore(t)
    if t.endswith(" LOGS"):
        return t[:-1]
    return t

def _familia_recurso(tipo):
    t = _normalizar_tipo_recurso(tipo)
    if t.endswith(" ORE"):
        return "minar"
    if t.endswith(" LOG") or t.endswith(" FIBRES") \
            or t.endswith(" FIBERS") or t.endswith(" LEAVES"):
        return "talar"
    return "recurso"

# Registro extensible de recoleccion (Jose 2026-12-18, spec
# completa Minar/Talar): una actividad futura (pesca, hierbas)
# se agrega aqui con sufijos/herramienta y hereda perfiles,
# calibracion por impactos, recogida y estadisticas sin
# reconstruir el modulo. Herramienta = inferida de la familia
# (el juego no la nombra en pantalla): se dice inferida.
ACTIVIDADES_RECOLECCION = {
    "minar": {"sufijos": ("ORE",), "herramienta": "pico",
              "etiqueta": "Minando"},
    "talar": {"sufijos": ("LOG", "FIBRES", "FIBERS", "LEAVES"),
              "herramienta": "hacha", "etiqueta": "Talando"},
    "recurso": {"sufijos": ("ROLLS", "HIVE"),
                "herramienta": "sin leer",
                "etiqueta": "Recolectando"},
}

def _confianza_perfil(perfil):
    """Confianza honesta del aprendizaje de un perfil 0-1:
    recurso leido, sesiones, tiempo, calibracion e impactos.
    Sin recurso no pasa de 0.3 aunque lleve mucho tiempo."""
    if not isinstance(perfil, dict):
        return 0.0
    c = 0.0
    if perfil.get("recurso"):
        c += 0.30
    c += 0.20 * min(1.0, int(perfil.get("sesiones", 0)) / 5.0)
    c += 0.20 * min(1.0, float(perfil.get("tiempo_s", 0)) / 1800.0)
    cal = perfil.get("cal") or {}
    c += {"alta": 0.20, "media": 0.12, "baja": 0.04}.get(
        cal.get("confianza"), 0.0)
    if cal.get("elegido"):
        c += 0.10
    if not perfil.get("recurso"):
        c = min(c, 0.30)
    return round(min(1.0, c), 3)

def _descriptor_drop(media_rgb, w, h, brillante):
    """Apariencia de un drop: color medio normalizado, tamano y
    brillo. Se aprende SOLO de drops verificados recogidos."""
    m = [float(v) for v in (media_rgb if media_rgb is not None else (0, 0, 0))][:3]
    return [round(v / 255.0, 3) for v in m] + [
        round(min(1.0, float(w) / 70.0), 3),
        round(min(1.0, float(h) / 36.0), 3),
        round(float(brillante), 3)]

def _distancia_descriptor(a, b):
    if not a or not b or len(a) != len(b):
        return None
    return round(sum(abs(float(x) - float(y))
                     for x, y in zip(a, b)) / len(a), 4)

def _evaluar_estrategias_produccion(estrategias,
                                    intervalo_actual=None):
    """Compara intervalos por produccion real medida en el
    perfil {intervalo: {tiempo_s, recursos, xp, impactos}}.
    Produccion = recursos/hora + XP/hora normalizada por la
    mediana de XP por recurso. Exige >=300 s por estrategia y
    ventaja >15% sobre la actual para recomendar cambio: con
    menos, el ruido de avisos manda y no se toca (la velocidad
    sigue eligiendose por impactos, regla de Jose; esto valida
    y solo corrige con evidencia fuerte)."""
    filas = []
    for k, v in (estrategias or {}).items():
        try:
            iv, t = float(k), float(v.get("tiempo_s", 0))
            rec, xp = float(v.get("recursos", 0)), float(
                v.get("xp", 0))
        except Exception:
            continue
        if t < 300 or iv <= 0:
            continue
        filas.append({"intervalo": iv, "tiempo_s": t,
                      "recursos_hora": rec / t * 3600,
                      "xp_hora": xp / t * 3600,
                      "impactos_s": (float(v.get("impactos", 0))
                                     / t if v.get("impactos")
                                     else None)})
    if len(filas) < 2:
        return {"recomendado": None, "filas": filas,
                "razon": "menos de 2 estrategias con >=300 s "
                         "medidos: no se decide produccion aun"}
    xp_por_rec = [f["xp_hora"] / f["recursos_hora"]
                   for f in filas if f["recursos_hora"] > 0]
    escala = (sorted(xp_por_rec)[len(xp_por_rec) // 2]
              if xp_por_rec else 0) or 1.0
    for f in filas:
        f["produccion"] = round(
            f["recursos_hora"] + f["xp_hora"] / escala, 2)
    mejor = max(filas, key=lambda f: f["produccion"])
    actual = next((f for f in filas if intervalo_actual
                   and abs(f["intervalo"] - intervalo_actual)
                   < 0.03), None)
    if actual is None or mejor is actual:
        return {"recomendado": None, "filas": filas,
                "razon": "la estrategia actual ya es la mejor "
                         "medida o no tiene medicion comparable"}
    ventaja = mejor["produccion"] / max(1e-9, actual["produccion"])
    if ventaja <= 1.15:
        return {"recomendado": None, "filas": filas,
                "razon": "ventaja %.0f%% <= 15%%: ruido, no se "
                         "cambia" % ((ventaja - 1) * 100)}
    return {"recomendado": mejor["intervalo"], "filas": filas,
            "razon": "produccion +%.0f%% medida en >=300 s por "
                     "estrategia" % ((ventaja - 1) * 100)}

def _frecuencia_recogida_s(drops_visibles, fallos_recientes=0):
    """Cada cuanto recoger: 10 s de Jose por defecto; antes si
    se acumulan drops (>=6: 5 s, no dejar tirados), despues si
    fallan clics (15 s, menos interrupcion). Acotado 5-15."""
    if fallos_recientes >= 2:
        return 15.0
    if drops_visibles >= 6:
        return 5.0
    return 10.0

def _huella_escena(frame):
    """Huella del lugar: rejilla 16x9 de colores cuantizados
    del contenido (sin bandas negras, HUD ni avisos). Lista de
    432 floats 0-15 o None sin frame valido."""
    try:
        H, W = frame.shape[:2]
        if H < 40 or W < 40:
            return None
        y0, y1 = _banda_contenido_y(W, H)
        alto = max(1.0, y1 - y0)
        c = frame[int(y0 + alto * 0.08):int(y0 + alto * 0.80),
                  int(W * 0.04):int(W * 0.96)]
        if c.size == 0:
            return None
        chico = cv2.resize(c, (16, 9),
                           interpolation=cv2.INTER_AREA)
        return [round(float(v), 3)
                for v in (chico.astype(float) / 16.0).flatten()]
    except Exception:
        return None

def _distancia_huella(a, b):
    if not a or not b or len(a) != len(b):
        return None
    return sum(abs(float(x) - float(y))
               for x, y in zip(a, b)) / len(a)

def _contexto_clave(recurso, huella, perfiles,
                    umbral=MINAR_TALAR_UMBRAL_LUGAR):
    """(clave, distancia) del perfil que corresponde, o
    (None, mejor_distancia) si es lugar/recurso nuevo. Con
    recurso conocido solo compiten perfiles de ese recurso;
    sin recurso, la huella puede heredar el de un perfil."""
    mejor, mejor_d = None, None
    for clave, perfil in (perfiles or {}).items():
        if not isinstance(perfil, dict):
            continue
        if recurso and perfil.get("recurso") not in (None, recurso):
            continue
        d = _distancia_huella(huella, perfil.get("huella"))
        if d is None:
            continue
        if mejor_d is None or d < mejor_d:
            mejor, mejor_d = clave, d
    if mejor is not None and mejor_d <= umbral:
        return mejor, mejor_d
    return None, mejor_d

def _parsear_avisos_texto(texto):
    """Avisos abajo a la izquierda desde texto OCR:
    '+23 EXP', '+1 GOLD ORE'. Devuelve lista de dicts."""
    avisos = []
    for linea in re.split(r"[\n;]+", texto or ""):
        limpio = re.sub(r"[^A-Z0-9+ ]", " ",
                        linea.upper()).strip()
        limpio = re.sub(r"\s+", " ", limpio)
        m = re.search(r"\+\s*(\d{1,6})\s*EXP\b", limpio)
        if m:
            avisos.append({"tipo": "EXP",
                           "cantidad": int(m.group(1)),
                           "texto": limpio})
            continue
        m = re.search(
            r"\+\s*(\d{1,4})\s+([A-Z]+(?:\s+[A-Z]+)?)\s+"
            r"(ORE|LOG|LOGS|FIBRES|FIBERS|ROLLS|HIVE|LEAVES)\b",
            limpio)
        if m:
            avisos.append({
                "tipo": _normalizar_tipo_recurso(
                    m.group(2) + " " + m.group(3)),
                "cantidad": int(m.group(1)), "texto": limpio})
    return avisos

def _delta_avisos(previos, actuales):
    """Cuanto sumo de nuevo sin contar dos veces el mismo aviso.

    previos/actuales: {tipo: [cantidades visibles]}. El aviso se
    queda segundos en pantalla y el de EXP se acumula en el
    sitio (+23 -> +68: sumo 45, no 68). Si desaparece y vuelve
    (+68 -> nada -> +23) sumo el nuevo completo. Si aparece una
    linea extra igual (+23 -> +23,+23) sumo esa linea."""
    deltas = {}
    for tipo in set(previos) | set(actuales):
        prev = sorted(previos.get(tipo, []))
        act = sorted(actuales.get(tipo, []))
        resto_prev, resto_act = list(prev), []
        for v in act:
            if v in resto_prev:
                resto_prev.remove(v)
            else:
                resto_act.append(v)
        delta = 0
        # lineas que cambiaron de valor en el sitio: parear
        for nuevo, viejo in zip(resto_act, resto_prev):
            delta += (nuevo - viejo) if nuevo > viejo else nuevo
        delta += sum(resto_act[len(resto_prev):])
        if delta:
            deltas[tipo] = delta
    return deltas

def _hash_perceptual(img_gris):
    """Hash perceptual 16x16 para descartar capturas casi
    identicas del diagnostico."""
    chico = cv2.resize(img_gris, (16, 16),
                       interpolation=cv2.INTER_AREA)
    return (chico > chico.mean()).flatten()

def _resumir_sonda(sonda):
    """Sonda sin cambios: solo lo nuevo + lo esencial. Las
    listas enormes de claves/rutas ya las tengo de corridas
    anteriores; re-mandarlas infla el zip sin aportar."""
    if not isinstance(sonda, dict):
        return sonda, {}
    cambios = sonda.get("cambios_desde_ultima_sonda") or {}
    sin_cambios = (not cambios.get("primera_vez")
                   and not cambios.get("claves_nuevas")
                   and not cambios.get("identificadores_nuevos")
                   and not cambios.get("asar_cambio")
                   and not cambios.get("puertos_ahora"))
    if not sin_cambios:
        return sonda, {}
    asar = ((sonda.get("instalacion") or {}).get("app_asar")
            or {})
    vias = sonda.get("vias_datos") or {}
    resumen = {
        "cuando": sonda.get("cuando"),
        "resumen": "sin cambios desde la corrida anterior; "
                   "listas completas omitidas (ya las tiene "
                   "Natalia)",
        "cambios_desde_ultima_sonda": cambios,
        "app_asar_bytes": asar.get("bytes"),
        "app_asar_total_archivos": asar.get("total_archivos"),
        "puertos": sonda.get("puertos"),
        "admin": sonda.get("admin"),
        "siguiente_paso_datos": vias.get("siguiente_paso"),
        "identificadores_cercanos_a_minijuegos":
            (vias.get("codigo_juego") or {}).get(
                "identificadores_cercanos_a_minijuegos"),
        "claves_plausibles":
            (sonda.get("claves_local_storage") or {}).get(
                "claves_plausibles"),
    }
    omitido = {"sonda_listas_completas_omitidas": 1}
    return {k: v for k, v in resumen.items() if v is not None}, omitido

def _sin_nulos(obj):
    """Quita campos nulos/vacios repetidos del JSON."""
    if isinstance(obj, dict):
        return {k: _sin_nulos(v) for k, v in obj.items()
                if v is not None and v != {} and v != []}
    if isinstance(obj, list):
        return [_sin_nulos(v) for v in obj]
    return obj


# ---------- recopilación ampliada (pedido de Jose) ----------
# Buffer circular acotado, sin bajar fps: eventos/detecciones
# crudas y rechazadas, entradas del modelo por frame, secuencia
# de frames de tiro/inicio (miniaturas JPEG), vuelo completo,
# timestamps finos de clic, tiempos por fase, serie fps/cpu,
# serie rects/solape/foco, avisos/XP crudos de minería, lecturas
# de cooldown con crop/glifos/candidatos, pasos WhatsApp y
# snapshots de estado. Se congela en tiro/fallo/loop/cooldown
# dudoso/envío. Todo con topes y manifiesto de qué se descartó
# y por qué (tope de eventos/frames/bytes), para que el zip no
# crezca sin control ni el bucle se frene guardando.
RECOP_MAX_EVENTOS = 4000
RECOP_MAX_FRAMES = 48
RECOP_MAX_BYTES_FRAMES = 6 * 1024 * 1024
RECOP_MAX_CONGELADOS = 6
RECOP_FRAME_ANCHO = 480

def _recop_sanear(obj, profundidad=0):
    """Datos JSON-seguros y acotados para la recopilación."""
    if obj is None or isinstance(obj, (bool, int)):
        return obj
    if isinstance(obj, float):
        return round(obj, 3) if math.isfinite(obj) else None
    if isinstance(obj, str):
        return obj[:300]
    if profundidad >= 4:
        return str(obj)[:120]
    if isinstance(obj, dict):
        return {str(k)[:60]: _recop_sanear(v, profundidad + 1)
                for k, v in list(obj.items())[:40]}
    if isinstance(obj, (list, tuple)):
        return [_recop_sanear(v, profundidad + 1)
                for v in list(obj)[:80]]
    # numpy y demás: escalar si se puede, si no texto corto
    try:
        return _recop_sanear(obj.item(), profundidad + 1)
    except Exception:
        return str(obj)[:120]

def _recop_familia(etiqueta):
    t = str(etiqueta).lower()
    if "vuelo" in t: return "vuelo"
    if "secuencia" in t: return "secuencia"
    if "banner" in t or "cooldown" in t: return "banner_cd"
    return "otro"
# Cuotas v48 (simulado sobre llegadas diag c3b343f6: 1384 vuelo,
# 474 secuencia, 55 banner -> antes 0/0/48 en buffer de 48).
_RECOP_CUOTAS_FRAMES = {"vuelo": 16, "secuencia": 14,
                        "banner_cd": 12, "otro": 6}

def _recop_protegido(tipo):
    """Evento/frame/motivo raro que NO debe salir del buffer
    antes que la rutina por frame. diag-63240a1a: el buffer de
    4000 eventos quedo lleno de modelo_entrada_frame (726 de
    los 1200 exportados) y vuelo_mirada (350), y salieron por
    tope cooldown_lectura (23), cooldown_relectura (97) y
    tiro_resultado (64); en congelados, tiro_* desalojo a
    cooldown_dudoso (8) y loop (1). La rutina sale primero."""
    t = str(tipo).lower()
    return any(k in t for k in (
        "cooldown", "banner", "mineria", "mineral", "drop",
        "fallo", "loop", "envio", "whatsapp", "tiro_resultado",
        "partida", "aviso", "parada", "atasco", "dudoso",
        "vuelo", "secuencia"))

class _Recopilacion:
    """Buffer circular de evidencia con manifiesto de descartes."""

    def __init__(self):
        self._lock = threading.RLock()
        self.eventos = []          # {t, hora, tipo, datos}
        self.frames = []           # {nombre,t,etiqueta,datos,jpeg}
        self.congelados = []       # snapshots al congelar
        self.descartados = {}      # "tipo:motivo" -> n
        self._seq_frame = 0
        self._ultimo_congelar = {}  # motivo -> t (anti-spam)
        self.serie_fps_cpu = []
        self.fases = {}            # fase -> {n,total_ms,max_ms}
        self.fases_serie = []
        self.serie_rects = []
        self.serie_avisos = []
        self.serie_xp = []
        self.snapshots = []

    def _descartar(self, tipo, motivo, n=1):
        clave = "%s:%s" % (tipo, motivo)
        self.descartados[clave] = self.descartados.get(clave, 0) + n

    def registrar(self, tipo, datos=None, t=None):
        t = time.time() if t is None else t
        with self._lock:
            self.eventos.append({
                "t": round(t, 3),
                "hora": datetime.datetime.fromtimestamp(t).strftime(
                    "%H:%M:%S.%f")[:-3],
                "tipo": str(tipo)[:60],
                "datos": _recop_sanear(datos or {})})
            while len(self.eventos) > RECOP_MAX_EVENTOS:
                idx = next(
                    (i for i, ev in enumerate(self.eventos)
                     if not _recop_protegido(ev["tipo"])), 0)
                self._descartar(
                    self.eventos[idx]["tipo"], "tope_eventos")
                del self.eventos[idx]

    def frame(self, frame_np, etiqueta, datos=None, t=None):
        """Miniatura JPEG de un frame (secuencia tiro/inicio,
        vuelo, crop de cooldown). Acotado por n.º y bytes; lo
        que sale del buffer se cuenta en el manifiesto."""
        if frame_np is None:
            return None
        t = time.time() if t is None else t
        try:
            img = frame_np
            h, w = img.shape[:2]
            if w > RECOP_FRAME_ANCHO:
                esc = RECOP_FRAME_ANCHO / float(w)
                img = cv2.resize(img, (RECOP_FRAME_ANCHO,
                                       max(2, int(h * esc))))
            ok, buf = cv2.imencode(
                ".jpg", cv2.cvtColor(img, cv2.COLOR_RGB2BGR),
                [cv2.IMWRITE_JPEG_QUALITY, 68])
            if not ok:
                self._descartar(etiqueta, "jpeg_fallo")
                return None
            jpeg = buf.tobytes()
        except Exception:
            self._descartar(etiqueta, "frame_ilegible")
            return None
        with self._lock:
            self._seq_frame += 1
            nombre = "%04d-%s.jpg" % (
                self._seq_frame,
                re.sub(r"[^a-z0-9]+", "-",
                       str(etiqueta).lower())[:40])
            self.frames.append({
                "nombre": nombre, "t": round(t, 3),
                "etiqueta": str(etiqueta)[:60],
                "datos": _recop_sanear(datos or {}),
                "jpeg": jpeg})
            while len(self.frames) > RECOP_MAX_FRAMES:
                # v48 cuotas por familia: sale el más viejo de la
                # familia que más excede su cuota; si ninguna
                # excede, rutina no protegida; último recurso 0.
                from collections import Counter as _Counter
                _conteo = _Counter(_recop_familia(f["etiqueta"])
                                   for f in self.frames)
                _exceso = {k: _conteo.get(k, 0) - v for k, v
                           in _RECOP_CUOTAS_FRAMES.items()}
                _fam = max(_exceso, key=_exceso.get)
                if _exceso[_fam] > 0:
                    idx = next(i for i, f in enumerate(self.frames)
                               if _recop_familia(f["etiqueta"]) == _fam)
                else:
                    idx = next(
                        (i for i, f in enumerate(self.frames)
                         if not _recop_protegido(f["etiqueta"])), 0)
                viejo = self.frames.pop(idx)
                self._descartar(viejo["etiqueta"], "tope_frames")
            while (sum(len(f["jpeg"]) for f in self.frames)
                   > RECOP_MAX_BYTES_FRAMES and len(self.frames) > 1):
                idx = next(
                    (i for i, f in enumerate(self.frames)
                     if not _recop_protegido(f["etiqueta"])), 0)
                viejo = self.frames.pop(idx)
                self._descartar(viejo["etiqueta"], "tope_bytes")
            return nombre

    def congelar(self, motivo, datos=None, min_intervalo_s=0.0):
        """Congela eventos+frames actuales (tiro/fallo/loop/
        cooldown dudoso/envío). Anti-spam por motivo."""
        ahora = time.time()
        with self._lock:
            if (min_intervalo_s and ahora - self._ultimo_congelar.get(
                    motivo, 0) < min_intervalo_s):
                self._descartar("congelar:" + str(motivo),
                                "anti_spam")
                return None
            self._ultimo_congelar[motivo] = ahora
            cong = {
                "motivo": str(motivo)[:60],
                "t": round(ahora, 3),
                "hora": datetime.datetime.fromtimestamp(
                    ahora).strftime("%Y-%m-%d %H:%M:%S"),
                "datos": _recop_sanear(datos or {}),
                "eventos": list(self.eventos[-800:]),
                "frames": list(self.frames)}
            self.congelados.append(cong)
            while len(self.congelados) > RECOP_MAX_CONGELADOS:
                idx = next(
                    (i for i, c in enumerate(self.congelados)
                     if not _recop_protegido(c["motivo"])), 0)
                viejo = self.congelados.pop(idx)
                self._descartar("congelado:" + viejo["motivo"],
                                "tope_congelados")
            return cong

    def fase(self, nombre, ms, t=None):
        t = time.time() if t is None else t
        with self._lock:
            f = self.fases.setdefault(
                nombre, {"n": 0, "total_ms": 0.0, "max_ms": 0.0,
                         "ultimo_ms": 0.0})
            f["n"] += 1
            f["total_ms"] += ms
            f["max_ms"] = max(f["max_ms"], ms)
            f["ultimo_ms"] = round(ms, 2)
            self.fases_serie.append(
                {"t": round(t, 3), "fase": nombre,
                 "ms": round(ms, 2)})
            exceso = len(self.fases_serie) - 600
            if exceso > 0:
                self._descartar("fases_serie", "tope_serie",
                                exceso)
                del self.fases_serie[:exceso]

    def serie(self, nombre, entrada, tope):
        with self._lock:
            lista = getattr(self, nombre)
            lista.append(_recop_sanear(entrada))
            exceso = len(lista) - tope
            if exceso > 0:
                self._descartar(nombre, "tope_serie", exceso)
                del lista[:exceso]

    def manifiesto(self):
        with self._lock:
            return {
                "topes": {"eventos": RECOP_MAX_EVENTOS,
                          "frames": RECOP_MAX_FRAMES,
                          "bytes_frames": RECOP_MAX_BYTES_FRAMES,
                          "congelados": RECOP_MAX_CONGELADOS,
                          "frame_ancho": RECOP_FRAME_ANCHO},
                "en_buffer": {
                    "eventos": len(self.eventos),
                    "frames": len(self.frames),
                    "bytes_frames": sum(
                        len(f["jpeg"]) for f in self.frames),
                    "congelados": len(self.congelados),
                    "serie_fps_cpu": len(self.serie_fps_cpu),
                    "fases_serie": len(self.fases_serie),
                    "serie_rects": len(self.serie_rects),
                    "serie_avisos": len(self.serie_avisos),
                    "serie_xp": len(self.serie_xp),
                    "snapshots": len(self.snapshots)},
                "frames_por_familia": {
                    fam: sum(1 for f in self.frames
                             if _recop_familia(f["etiqueta"]) == fam)
                    for fam in _RECOP_CUOTAS_FRAMES},
                "cuotas_frames": dict(_RECOP_CUOTAS_FRAMES),
                "descartado_y_por_que": dict(self.descartados),
                "nota": "buffer circular: lo viejo sale por "
                        "tope y queda contado aqui; congelados "
                        "conservan la ventana del tiro/fallo/"
                        "loop/cooldown dudoso/envio"}

    def fases_resumen(self):
        with self._lock:
            return {k: {"n": v["n"],
                        "medio_ms": round(
                            v["total_ms"] / max(v["n"], 1), 2),
                        "max_ms": round(v["max_ms"], 2),
                        "ultimo_ms": v["ultimo_ms"]}
                    for k, v in self.fases.items()}

    def para_diagnostico(self):
        with self._lock:
            # v48: protegido primero; rutina modelo<=300,
            # vuelo_mirada<=150 (antes últimos 1200: 71% rutina,
            # 0 cooldown protegido en diag c3b343f6).
            _prot = [e for e in self.eventos
                     if _recop_protegido(e["tipo"])]
            _rutina = [e for e in self.eventos
                       if not _recop_protegido(e["tipo"])]
            _modelo = [e for e in _rutina
                       if "modelo_entrada" in e["tipo"]][-300:]
            _mirada = [e for e in _rutina
                       if "vuelo_mirada" in e["tipo"]][-150:]
            _otra_rutina = [e for e in _rutina
                            if "modelo_entrada" not in e["tipo"]
                            and "vuelo_mirada" not in e["tipo"]][-300:]
            _exportados = sorted(
                _prot[-900:] + _modelo + _mirada + _otra_rutina,
                key=lambda e: e["t"])
            _ids = {id(e) for e in _exportados}
            return {
                "manifiesto": self.manifiesto(),
                "eventos": list(_exportados),
                "frames_en_buffer": [
                    {"nombre": f["nombre"], "t": f["t"],
                     "etiqueta": f["etiqueta"],
                     "datos": f["datos"],
                     "bytes": len(f["jpeg"])}
                    for f in self.frames],
                # Eventos del congelado que ya van en "eventos"
                # no se repiten: queda su ventana (t_ini/t_fin/n)
                # y solo los que ya salieron del buffer principal.
                "congelados": [
                    {"motivo": c["motivo"], "hora": c["hora"],
                     "datos": c["datos"],
                     "eventos_ventana": {
                         "n": len(c["eventos"][-400:]),
                         "t_ini": (c["eventos"][-400:][0]["t"]
                                   if c["eventos"] else None),
                         "t_fin": (c["eventos"][-1]["t"]
                                   if c["eventos"] else None),
                         "ya_en_eventos": sum(
                             1 for e in c["eventos"][-400:]
                             if id(e) in _ids)},
                     "eventos": [e for e in c["eventos"][-400:]
                                 if id(e) not in _ids],
                     "frames": [f["nombre"]
                                for f in c["frames"]]}
                    for c in self.congelados],
                "serie_fps_cpu": list(self.serie_fps_cpu[-300:]),
                "fases_resumen": self.fases_resumen(),
                "fases_serie": list(self.fases_serie),
                "serie_rects_solape_foco": list(
                    self.serie_rects[-200:]),
                "serie_avisos_crudos": list(
                    self.serie_avisos[-200:]),
                "serie_xp_crudos": list(self.serie_xp[-100:]),
                "snapshots_estado": list(self.snapshots[-100:])}

    def frames_para_zip(self, tope_bytes=6 * 1024 * 1024):
        """[(nombre, jpeg)] únicos de buffer+congelados,
        acotados; lo omitido va al manifiesto devuelto."""
        with self._lock:
            vistos, salida, total, omitidos = {}, [], 0, 0
            candidatos = list(self.frames)
            for c in self.congelados:
                candidatos += c["frames"]
            for f in candidatos:
                if f["nombre"] in vistos:
                    continue
                vistos[f["nombre"]] = True
                if total + len(f["jpeg"]) > tope_bytes:
                    omitidos += 1
                    continue
                total += len(f["jpeg"])
                salida.append((f["nombre"], f["jpeg"]))
            return salida, {"frames_zip_incluidos": len(salida),
                            "frames_zip_bytes": total,
                            "frames_zip_omitidos_tope_bytes":
                                omitidos}

# Detector de minerales: plantilla de bordes del drop real (oro y
# gris, capturas de Jose) sobre la captura normalizada a 960 de
# ancho. Drops reales 0.81/0.88, sintético recolocado 0.74,
# negativos (minijuegos, pilas de lingotes, inventario) <=0.36.
MINERAL_UMBRAL = 0.45


# Jose 2026-12-17: «saca bien capturas de cuando algo falle, como
# los loops, o cuando no acierte en el juego o no mande el
# whatsapp». Captura de fallo = ventana completa a resolucion
# real (sin bajar a 960: los digitos del banner y el texto de la
# Salida no se leian), banda arriba con motivo/hora/estado, y la
# optimizacion del diagnostico nunca la descarta por parecerse.
CAPTURA_FALLO_CLAVES = (
    "fallo", "loop", "atasco", "parada", "sin-avance",
    "no-observable", "sin-disparo", "sin-clic", "no-entro",
    "no-al-frente", "cooldown-ilegible", "cooldown-en-partida",
    "whatsapp", "error", "excepcion", "tiro-fallado",
    "jugando-sin-clic", "item-no-encontrado", "aviso-no",
    "juego-no-abierto", "inicio-dardos-no-arranca", "sin-mineral",
    "drop-no-recogido", "xp-sin-leer",
    # Frames de impacto del pico al calibrar Ctrl (v4): evidencia
    # para ver si el detector cuenta el golpe real.
    "impacto-pico",
    # Jose 2026-12-17: capturas de cada tiro e inicio para ver
    # que hace mal; protegidas en el diagnostico como fallo.
    "tiro-inicio", "tiro-antes", "tiro-clic", "tiro-resultado")


def _es_captura_fallo(tipo):
    t = str(tipo or "").lower()
    return any(k in t for k in CAPTURA_FALLO_CLAVES)


def _fuente_captura(ancho, grande=False):
    from PIL import ImageFont
    tam = max(20 if grande else 17,
              int(ancho / (42 if grande else 58)))
    for ruta in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "C:/Windows/Fonts/arialbd.ttf",
                 "C:/Windows/Fonts/segoeuib.ttf"):
        try:
            return ImageFont.truetype(ruta, tam)
        except Exception:
            continue
    return ImageFont.load_default()


def _difuminar_lista_whatsapp(img, rects=None):
    """diag-0b30: la captura de pantalla completa de una parada
    mostraba la lista de chats de WhatsApp sin difuminar (nombres
    y numeros). Si hay ventana de WhatsApp, difumina solo su
    lista (izquierda, bajo la barra superior); el resto de la
    pantalla (juego, programa, chat destino) se lee igual."""
    try:
        if rects is None:
            rects = []
            if os.name == "nt":
                import ctypes
                from ctypes import wintypes
                user32 = ctypes.windll.user32
                def _cb(hwnd, _):
                    if user32.IsWindowVisible(hwnd):
                        buf = ctypes.create_unicode_buffer(256)
                        user32.GetWindowTextW(hwnd, buf, 256)
                        if "whatsapp" in buf.value.lower():
                            r = wintypes.RECT()
                            if user32.GetWindowRect(hwnd, ctypes.byref(r)):
                                rects.append((r.left, r.top, r.right, r.bottom))
                    return True
                tipo_cb = ctypes.WINFUNCTYPE(
                    ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
                user32.EnumWindows(tipo_cb(_cb), 0)
        if not rects:
            return img
        import cv2 as _cv2
        out = img.copy()
        alto, ancho = out.shape[:2]
        for (x0, y0, x1, y1) in rects:
            lx1 = int(x0 + (x1 - x0) * 0.34)
            ly0 = int(y0 + min(90, (y1 - y0) * 0.12))
            ax0, ay0 = max(0, x0), max(0, ly0)
            ax1, ay1 = min(ancho, lx1), min(alto, y1)
            if ax1 - ax0 > 40 and ay1 - ay0 > 40:
                zona = out[ay0:ay1, ax0:ax1]
                out[ay0:ay1, ax0:ax1] = _cv2.GaussianBlur(
                    zona, (0, 0), 18)
        return out
    except Exception:
        return img


def _banda_captura(imagen, titulo, detalle=""):
    """Banda legible arriba de la captura: motivo + hora/estado.
    No tapa la ventana: se agrega alto, no se pinta encima."""
    from PIL import Image, ImageDraw
    im = imagen.convert("RGB")
    f1 = _fuente_captura(im.width, grande=True)
    f2 = _fuente_captura(im.width)
    lineas = [(str(titulo)[:110], f1, (255, 220, 120))]
    if detalle:
        # detalle en hasta 2 lineas cortadas por ancho aprox.
        texto = str(detalle).replace("\n", " ")
        corte = max(40, int(im.width / 11))
        while texto and len(lineas) < 3:
            lineas.append((texto[:corte], f2, (235, 235, 235)))
            texto = texto[corte:]
    alto = sum((getattr(f, "size", 18) + 10) for _, f, _ in lineas) + 12
    lienzo = Image.new("RGB", (im.width, im.height + alto),
                       (24, 24, 28))
    dibujo = ImageDraw.Draw(lienzo)
    y = 6
    for texto, fuente, color in lineas:
        dibujo.text((12, y), texto, font=fuente, fill=color)
        y += getattr(fuente, "size", 18) + 10
    lienzo.paste(im, (0, alto))
    return lienzo


def _componer_captura_envio(partes, ancho_max=1600, titulo="",
                            detalle=""):
    """Jose 2026-12-17: al mandar el archivo, también una captura
    de pantalla de su PC. Apila ventana del juego y ventana del
    programa con etiqueta, a resolucion real (tope 1600 de ancho
    solo si la ventana es mas grande; antes 960 y no se leia).
    partes=[(titulo, imagen RGB numpy)]. Devuelve PIL.Image."""
    from PIL import Image, ImageDraw
    bloques = []
    ancho = 0
    for titulo_parte, img in partes:
        im = Image.fromarray(img)
        if im.width > ancho_max:
            im = im.resize((ancho_max,
                            max(1, int(im.height * ancho_max
                                       / im.width))))
        ancho = max(ancho, im.width)
        bloques.append((titulo_parte, im))
    fuente = _fuente_captura(ancho, grande=True)
    alto_barra = getattr(fuente, "size", 20) + 16
    alto = sum(im.height + alto_barra for _, im in bloques)
    lienzo = Image.new("RGB", (ancho, alto), (24, 24, 28))
    dibujo = ImageDraw.Draw(lienzo)
    y = 0
    for titulo_parte, im in bloques:
        dibujo.text((12, y + 7), titulo_parte, font=fuente,
                    fill=(255, 220, 120))
        y += alto_barra
        lienzo.paste(im, (0, y))
        y += im.height
    if titulo:
        lienzo = _banda_captura(lienzo, titulo, detalle)
    return lienzo


def _texto_check_diagnostico(existe, mtime=None):
    """Indicador inferior de la ventana: check cuando ya hay un
    diagnostico-natalia.zip listo para mandar a Natalia."""
    if existe:
        hora = ""
        if mtime:
            hora = " (actualizado %s)" % datetime.datetime.fromtimestamp(
                mtime).strftime("%H:%M")
        return ("✓ Diagnóstico listo para Natalia" + hora, "#0a5")
    return ("○ Aún no hay diagnóstico para Natalia", "#888")

def _punto_obs(o, modo):
    try:
        if modo == "hoops":
            p = o["balon"]
            if isinstance(p, str):
                p = eval(p)  # recopilacion vieja: "[x, y]"
            return float(p[0]), float(p[1])
        return float(o["x"]), float(o["y"])
    except Exception:
        return None

def _limpiar_trayectoria(obs, modo):
    """Subsecuencia físicamente coherente de una trayectoria.

    diag-2475/1e716141: el dardo CLAVADO de tiros anteriores
    (862,149 / 860,401) se intercalaba en las observaciones del
    vuelo y la extrapolación inventaba cruces (error -213 con
    un solo punto real de vuelo). Igual en canastas con el
    icono/EXIT. Se queda la subsecuencia más larga con pasos
    plausibles (sin saltos imposibles ni retrocesos grandes;
    en canastas el rebote sí retrocede). Empate: la de mayor
    recorrido en x (un punto quieto repetido no es vuelo)."""
    pts = []
    for o in obs or []:
        p = _punto_obs(o, modo)
        if p is None:
            continue
        t = o.get("t") if isinstance(o, dict) else None
        pts.append((float(t) if t is not None else None, p, o))
    if len(pts) <= 1:
        return [o for _, _, o in pts]
    if all(t is not None for t, _, _ in pts):
        pts.sort(key=lambda z: z[0])
    retro_max = 130.0 if modo == "hoops" else 12.0
    n = len(pts)
    # DP: mejor cadena que termina en i (conteo, recorrido_x)
    mejor = [(1, 0.0, -1)] * n
    for i in range(n):
        ti, (xi, yi), _ = pts[i]
        cand = (1, 0.0, -1)
        for j in range(i):
            tj, (xj, yj), _ = pts[j]
            dx, dy = xi - xj, yi - yj
            if dx < -retro_max:
                continue
            if ti is not None and tj is not None:
                dt = ti - tj
                if dt <= 0:
                    continue
                if math.hypot(dx, dy) / dt > 2600.0:
                    continue
                # quieto mucho rato = objeto clavado/icono
                if abs(dx) <= 3 and abs(dy) <= 3 and dt > 0.35:
                    continue
            elif abs(dx) > 420 or abs(dy) > 420:
                continue
            c = (mejor[j][0] + 1,
                 mejor[j][1] + max(dx, 0.0), j)
            if (c[0], c[1]) > (cand[0], cand[1]):
                cand = c
        mejor[i] = cand
    fin = max(range(n), key=lambda i: (mejor[i][0], mejor[i][1]))
    cadena = []
    while fin >= 0:
        cadena.append(pts[fin][2])
        fin = mejor[fin][2]
    return list(reversed(cadena))

# Confirmación de aprendizaje (Jose 2026-12-17: «que sepa
# aprender cuando falla y cuando no»). Solo un acierto/fallo
# CONFIRMADO mueve objetivo/modelo/historial; no_observable,
# ambiguo o ruido no cuenta como acierto ni fallo y no
# enseña. Y el error que enseña tiene que ser MEDIDO: una
# cota sintética (rebote -18, distancia gruesa +24) confirma
# la dirección, no la magnitud, y no entra al modelo ni a
# la secante del historial.
_CONFIRMACIONES = {
    "score", "aro_teletransporte", "aro_teletransportado",
    "segmento", "vidas",
    "trayectoria_completa", "trayectoria_desaparicion",
    "rebote", "caida_fuera", "cruce_fiable", "cola_clavada"}
_ERRORES_MEDIDOS = {"cruce_aro", "max_x", "cruce_tablero",
                   "cola_clavada"}

def _aprendizaje_permitido(resultado, detalle):
    """(confirmado, error_medido, motivo) para un resultado."""
    d = detalle or {}
    if resultado in (None, "no_observable", "ambiguo"):
        return False, False, "sin_resultado_confirmado"
    conf = d.get("confirmacion")
    if conf is not None and conf not in _CONFIRMACIONES:
        return False, False, "confirmacion_no_valida:%s" % conf
    if conf is None and not d.get("confirmado"):
        # rutas viejas sin marca: solo se acepta si el propio
        # detalle trae evidencia (score/segmento); si no, no
        # se aprende de un resultado sin confirmar.
        if not (d.get("confirmado_por_score")
                or d.get("confirmado_por_aro")
                or d.get("segmento")):
            return False, False, "resultado_sin_confirmar"
    fuente = d.get("error_fuente")
    medido = fuente in _ERRORES_MEDIDOS
    return True, medido, ("confirmado_error_medido" if medido
                          else "confirmado_sin_error_medido")

def _clasificar_tiro_hoops_detalle(obs, aro):
    """Como _clasificar_tiro_hoops + confirmación y fuente
    del error (medido vs cota sintética) para el aprendizaje."""
    r, dist = _clasificar_tiro_hoops_crudo(obs, aro)
    limpias = _limpiar_trayectoria(obs, "hoops")
    out = {"resultado": r, "distancia_aro_px": dist,
           "observaciones_limpias": limpias,
           "confirmacion": None, "error_x": None,
           "error_fuente": None}
    if r is None or not aro:
        return out
    error_x, fuente = _error_cuantitativo_hoops_detalle(
        limpias, aro)
    out["error_x"] = error_x
    out["error_fuente"] = fuente
    if (r in ("corto", "paso") and error_x is not None
            and abs(float(error_x)) > 150.0):
        # Paso/corto enorme con trayectoria coherente: fallo
        # confirmado y direccion, magnitud censurada (no
        # no_observable ni ensena magnitud al modelo).
        out["error_fuente"] = "cota_censurada"
    pts = [_punto_obs(o, "hoops") for o in limpias]
    ax, ay, aw, ah = aro
    if r == "acierto":
        sale = any(cy > ay + ah and ax - 12 <= cx <= ax + aw + 12
                   for cx, cy in pts)
        out["confirmacion"] = ("trayectoria_completa" if sale
                               else "trayectoria_desaparicion")
    elif r == "corto" and fuente == "rebote_cota":
        out["confirmacion"] = "rebote"
    else:
        # corto/paso solo confirmado si el balón ya cayó a la
        # altura del aro o por debajo; si la trayectoria se
        # cortó en el aire, es ambiguo y no enseña.
        cayo = bool(pts) and (max(p[1] for p in pts) >= ay or (
            r == "paso" and len(pts) >= 3
            and pts[-1][0] > ax + aw + 12
            and pts[-1][1] >= ay - 12
            and pts[-1][1] > pts[-2][1]))
        out["confirmacion"] = "caida_fuera" if cayo else None
        if not cayo:
            out["resultado"] = None
    return out

def _clasificar_tiro_hoops(obs, aro):
    d = _clasificar_tiro_hoops_detalle(obs, aro)
    return d["resultado"], d["distancia_aro_px"]

def _clasificar_tiro_hoops_crudo(obs, aro):
    """Resultado de un tiro de canastas por trayectoria del balón.

    diag-0305: 3 «aciertos» contados con el Score en 0 — el balón
    pegaba en el aro y rebotaba a la izquierda, y la regla vieja
    (x máxima dentro del aro + caer bajo el aro en cualquier x)
    lo daba por dentro. Acierto de verdad: el balón baja por el
    interior del aro y sale bajo la red sin rebotar fuera. Rebote
    en el aro frontal = corto (hay que bajar el objetivo).
    Devuelve (resultado, distancia_aro_px) o (None, None)."""
    obs = _limpiar_trayectoria(obs, "hoops")
    if not obs or not aro or len(obs) < 3:
        return None, None
    ax, ay, aw, ah = aro
    pts = [_punto_obs(o, "hoops") for o in obs]
    xs = [p[0] for p in pts]
    if max(xs) - min(xs) < 60:
        return None, None       # sin trayectoria real
    # ¿bajó por el interior y salió bajo la red?
    for i, (cx, cy) in enumerate(pts):
        if ax + 6 <= cx <= ax + aw - 6 and ay - 5 <= cy <= ay + ah:
            for cx2, cy2 in pts[i + 1:]:
                if cx2 < ax - 25 and cy2 < ay + ah + 20:
                    break       # rebotó fuera antes de salir
                if cy2 > ay + ah and ax - 12 <= cx2 <= ax + aw + 12:
                    return "acierto", 0
    max_x = max(xs)
    # rebote: llegó al aro y se regresó a la izquierda
    i_max = xs.index(max_x)
    if max_x >= ax - 12 and any(
            p[0] <= max_x - 40 and p[1] < ay + ah + 20
            for p in pts[i_max + 1:]):
        return "corto", round(ax + aw / 2 - max_x) + 24
    if max_x < ax - 12:
        return "corto", round(ax - max_x)
    if max_x > ax + aw + 12:
        return "paso", round(max_x - (ax + aw))
    # cayó pegado al borde frontal del aro sin entrar (tiro 1 de
    # diag-0305: [580,328] con el aro en x=581): corto
    if pts[-1][1] > ay + ah and pts[-1][0] < ax + 6:
        return "corto", round(ax + aw / 2 - max_x) + 12
    # diag-0341: el último tiro entró (Score 1 -> 2) pero se contó
    # no observable: el balón se funde con el aro/red naranja y el
    # detector lo pierde justo al entrar, sin puntos bajo la red.
    # Si venía bajando empinado hacia el interior del aro y ahí
    # desapareció (sin puntos de rebote después), entró. El rebote
    # de diag-0305 sí dejó puntos regresando a la izquierda, así
    # que no cae en esta regla.
    # Desaparecer cerca del aro NO basta para acierto (puede ser
    # oclusión/detector): solo con trayectoria larga, bajada
    # empinada sostenida y último punto ya DENTRO del aro.
    if len(pts) >= 3:
        (x0, y0), (x1, y1) = pts[-2], pts[-1]
        bajadas = sum(1 for a, b in zip(pts, pts[1:]) if b[1] > a[1])
        # diag-0341 real: 3 puntos, último sobre el aro bajando
        # empinado hacia el interior y ahí se fundió con la red.
        # No basta desaparecer: bajada sostenida, pendiente fuerte,
        # último x dentro del aro y proyección cruzando el interior.
        # diag-fedee: aciertos reales retrocedieron 8 y 24 px
        # en x al fundirse con la red y se contaron
        # no_observable. Manda la bajada dentro del aro.
        if (bajadas >= 2 and y1 - y0 >= 6 and x1 >= x0 - 30
                and ay - 70 <= y1 <= ay + ah
                and ax + 8 <= x1 <= ax + aw - 8):
            return "acierto", 0
    return None, None

# diag-63da: tras 3 aciertos seguidos, tres «paso» con error
# +337/+344/+363 px (imposible: el balón no cruza 340 px pasado
# el centro del aro en una ventana de 960) contaminaron el
# modelo (error_tipico 207) y resetearon el objetivo. Un error
# así es detección falsa (otro objeto a la derecha), no un
# tiro: se rechaza como no_observable y no se aprende de él.
HOOPS_ERROR_MAX_PX = 150.0

def _hoops_resultado_imposible(error_x):
    return (error_x is not None
            and abs(float(error_x)) > HOOPS_ERROR_MAX_PX)

# Score del juego arriba a la izquierda («Score: n», blanco,
# diag-63da): SÍ se ve en capturas. Glifos 0-4 cosechados de
# las capturas reales de Jose (960x573, dígito 7x9 en x=49);
# 5-9 se aprenden por OCR de Windows y quedan en cfg. El Score
# confirma acierto aunque el balón no se vea (06:09:54: aro
# muy abajo, resultado no_observable pero Score subió a 4).
_SCORE_GLIFOS = {
    "0": ["0111110", "1100011", "1100011", "1100011", "1100011",
          "1100011", "1100011", "1100011", "0111110"],
    "1": ["001100", "011100", "101100", "001100", "001100",
          "001100", "001100", "001100", "111111"],
    "2": ["0111110", "1100011", "1100011", "0000111", "0001110",
          "0011100", "0111000", "1110000", "1111111"],
    "3": ["0111110", "1100011", "1100011", "0000011", "0001110",
          "0000011", "1100011", "1100011", "0111110"],
    "4": ["1100110", "1100110", "1100110", "1100110", "1111111",
          "0000110", "0000110", "0000110", "0000110"],
    # 5 y 6 cosechados de diag-2475 (Score 5/6 se leian 0)
    "5": ["1111111", "1100000", "1100000", "1111110", "1100011",
          "0000011", "1100011", "1100011", "0111110"],
    "6": ["0111110", "1100011", "1100001", "1111110", "1100011",
          "1100011", "1100011", "1100011", "0111110"],
    # 7 cosechado de diag-33 (score_digitos_aprendidos en cfg);
    # 8 = plantilla digito-banner-8, misma fuente 7x9 que
    # 0/1/4/6/9: sin esto Score 7/8/17/18/27/28 no se leia
    # hasta que el OCR lo aprendiera en esa PC.
    "7": ["1111111", "0000011", "0000011", "0000110", "0000110",
          "0001100", "0001100", "0011000", "0011000"],
    "8": ["0111110", "1100011", "1100011", "1100011", "0111110",
          "1100011", "1100011", "1100011", "0111110"],
    # 9 cosechado de diag-1e716141 (Score 19, ventana 960x1040)
    "9": ["0111110", "1100011", "1100011", "1100011", "1100011",
          "0111111", "1000011", "1100011", "0111110"],
}

def _segmentar_score(frame, glifos_extra=None):
    """(valor|None, info) leyendo «Score: n» arriba a la
    izquierda por glifos. Normaliza a 960 de ancho; la fila del
    Score es la de la S blanca (x~5) con letras de 6 px y el
    dígito a su derecha (x>=45 a 960). Sin dígito conocido:
    valor None y los glifos en info para etiquetarlos por OCR."""
    info = {"glifos": [], "candidatos": [], "fila_y": None}
    if frame is None:
        return None, info
    H, W = frame.shape[:2]
    if W != 960:
        # Jose cambia la resolución de la ventana: al ampliar,
        # INTER_NEAREST conserva el blanco de los glifos (el
        # resize suave lo difuminaba y la fila desaparecía a
        # 640/1280); al reducir, INTER_AREA.
        esc = 960.0 / max(W, 1)
        frame = cv2.resize(
            frame, (960, max(2, int(H * esc))),
            interpolation=(cv2.INTER_NEAREST if esc > 1
                           else cv2.INTER_AREA))
        H, W = frame.shape[:2]
    # diag-1e716141: ventana 960x1040 con el juego centrado
    # (bandas arriba/abajo): el Score queda a y~301 de 1040
    # (29% de H), fuera de la zona vieja 4-24%, y nunca se
    # leía. Se busca en el 48% superior y hasta 30% de ancho
    # (bandas laterales del video desplazan la fila a x~145).
    y0, y1 = 0, int(H * 0.48)
    zona = frame[y0:y1, :int(W * 0.30)]
    hsv = cv2.cvtColor(zona, cv2.COLOR_RGB2HSV)
    blanco = cv2.inRange(hsv, np.array([0, 0, 170]),
                         np.array([180, 70, 255]))
    comps = [c for c in _components(blanco)
             if c["area"] >= 4 and 5 <= c["h"] <= 11
             and c["w"] <= 16]
    # Filas candidatas: letras chicas (h 5-8) alineadas con un
    # dígito (h 8-11) a su derecha. Arriba va «Best: n» y
    # debajo «Score: n»: con dos filas parecidas manda la de
    # abajo; con una, esa.
    candidatas = []
    for c in sorted(comps, key=lambda c: (c["y"], c["x"])):
        if c["x"] > 175 or not (5 <= c["h"] <= 10):
            continue
        letras = [d for d in comps
                  if abs(d["y"] - c["y"]) <= 4
                  and c["x"] <= d["x"] <= c["x"] + 40
                  and 5 <= d["h"] <= 11 and d["w"] <= 9]
        if len(letras) < 3:
            continue
        fin = max(d["x"] + d["w"] for d in letras)
        digs = [d for d in comps
                if d["x"] >= fin - 2 and d["x"] <= c["x"] + 85
                and 8 <= d["h"] <= 11
                and abs(d["y"] - c["y"]) <= 5]
        if not digs:
            continue
        if any(abs(c["y"] - o["y"]) <= 4
               and abs(c["x"] - o["x"]) <= 30
               for o in candidatas):
            continue
        fila = dict(c)
        fila["_fin_letras"] = fin
        fila["_letras"] = len(letras)
        candidatas.append(fila)
    if not candidatas:
        info["motivo"] = "sin_fila_score"
        return None, info
    fila = candidatas[0]
    for o in candidatas[1:]:
        if (8 <= o["y"] - fila["y"] <= 28
                and abs(o["x"] - fila["x"]) <= 60):
            fila = o  # Score va debajo de Best
            break
    if len(candidatas) == 1:
        # Una sola fila corta de 4 letras = «Best: n» sin la
        # fila Score legible: devolver Best como Score
        # contaminaba score_antes/despues (aciertos por Score
        # imposibles). «Score» son 5 letras y más ancha.
        _ancho_letras = fila.get("_fin_letras", 0) - fila["x"]
        if fila.get("_letras", 0) <= 4 and _ancho_letras <= 26:
            info["motivo"] = "solo_fila_best"
            info["fila_y"] = int(y0 + fila["y"])
            return None, info
    info["fila_y"] = int(y0 + fila["y"])
    digitos = [c for c in comps
               if c["x"] >= fila.get("_fin_letras", 45) - 2
               and c["x"] <= fila["x"] + 85
               and 8 <= c["h"] <= 11
               and abs(c["y"] - fila["y"]) <= 5]
    digitos.sort(key=lambda c: c["x"])
    if not digitos:
        info["motivo"] = "sin_digito"
        return None, info
    plantillas = {}
    for d, filas in _SCORE_GLIFOS.items():
        plantillas[d] = [np.array(
            [[255 if ch == "1" else 0 for ch in fila_]
             for fila_ in filas], np.uint8)]
    for d, lista in (glifos_extra or {}).items():
        for filas in lista:
            try:
                plantillas.setdefault(str(d), []).append(np.array(
                    [[255 if ch == "1" else 0 for ch in fila_]
                     for fila_ in filas], np.uint8))
            except Exception:
                pass
    texto = ""
    for c in digitos[:3]:
        bmp = blanco[c["y"]:c["y"] + c["h"],
                     c["x"]:c["x"] + c["w"]]
        info["glifos"].append(
            ["".join("1" if v else "0" for v in fila_)
             for fila_ in (bmp > 0)])
        digito, conf = _clasificar_glifo(bmp, plantillas)
        info["candidatos"].append(
            {"digito": digito, "confianza": conf,
             "x": int(c["x"]), "y": int(y0 + c["y"])})
        texto += digito or "?"
    if "?" in texto:
        info["motivo"] = "digito_sin_plantilla"
        return None, info
    return int(texto), info

# ---------- barra superior de dardos: viento / Bust / +1 Life ----------
# Video de Jose 2026-12-17 (115 s, Score 49): la barra trae
# «Wind: None» o «Wind: 3 mph» con flecha celeste diagonal, la
# leyenda cambia +1 -> «Bust» («Bust now counts as a missed
# shot») y +5 -> «+1 Life», y hay banner «The wind has
# changed...». Nada de esto se leía: wind_mph siempre era 0.
# El mph/leyenda se leen por OCR de Windows en hilo aparte
# (recorte superior); la dirección sale del color/geometría de
# la flecha. Si algo no se lee queda None: no se inventa.
def _parsear_barra_dardos_ocr(texto):
    """Texto OCR del recorte superior -> viento/leyenda.
    Campo None = no se leyó en este texto (la ausencia de
    «Bust» en un OCR flojo NO prueba que la leyenda volvió
    a +1, así que bust/life solo se afirman al verlos)."""
    out = {"viento_mph": None, "banner_viento": False,
           "banner_bust": False, "bust_activo": None,
           "life_activo": None, "texto": (texto or "")[:200]}
    if not texto:
        return out
    t = texto.lower()
    m = re.search(r"(\d{1,2})\s*mph", t)
    if m:
        mph = int(m.group(1))
        if 0 <= mph <= 30:
            out["viento_mph"] = mph
    elif "wind" in t and re.search(r"\bnone\b", t):
        out["viento_mph"] = 0
    out["banner_viento"] = bool(
        re.search(r"wind\s+has\s+changed|wind.*\bchanged\b", t))
    out["banner_bust"] = "counts as a missed" in t
    if re.search(r"\bbust\b", t) or out["banner_bust"]:
        out["bust_activo"] = True
    if re.search(r"\+\s*1\s*life\b|\blife\b", t):
        out["life_activo"] = True
    return out

def _direccion_flecha_viento(frame):
    """Flecha celeste del viento (barra superior, x 45-78%,
    y <25%): componente cian mayor + eje principal; la punta
    es el tercio más ANCHO (la cabeza; en el video ↘, tercio
    de la punta ~21 px de ancho contra ~15 de la cola).
    Devuelve dict con viento_dir = signo vertical (+1 empuja
    hacia abajo, -1 hacia arriba, 0 horizontal) o None si no
    hay flecha legible: sin leer, no se inventa dirección."""
    if frame is None:
        return None
    H, W = frame.shape[:2]
    if W < 200 or H < 150:
        return None
    # bandas: con ventana alta el HUD baja (diag-1e716141
    # flecha a y~250 de 1040, fuera del 25% viejo: viento
    # 4 mph nunca leído); con bandas laterales se desplaza x.
    zona = frame[:int(H * 0.48), int(W * 0.35):int(W * 0.85)]
    hsv = cv2.cvtColor(zona, cv2.COLOR_RGB2HSV)
    cian = cv2.inRange(hsv, np.array([85, 80, 120]),
                       np.array([100, 255, 255]))
    _esc = _escala_juego(W)
    comps = [c for c in _components(cian)
             if c["area"] >= 55.0 * _esc * _esc
             and c["w"] <= W * 0.07 and c["h"] <= W * 0.06]
    if not comps:
        return None
    flecha = max(comps, key=lambda c: c["area"])
    ys, xs = np.where(cian[flecha["y"]:flecha["y"] + flecha["h"],
                           flecha["x"]:flecha["x"] + flecha["w"]] > 0)
    if len(xs) < 30:
        return None
    pts = np.column_stack([xs, ys]).astype(float)
    q = pts - pts.mean(axis=0)
    cov = q.T @ q / len(q)
    _vals, vecs = np.linalg.eigh(cov)
    eje = vecs[:, -1]
    proj = q @ eje
    perp = q @ np.array([-eje[1], eje[0]])
    corte = np.abs(proj).max() / 3.0
    anchos = []
    for mascara in (proj <= -corte, proj >= corte):
        anchos.append(float(perp[mascara].max()
                            - perp[mascara].min())
                      if mascara.sum() >= 5 else 0.0)
    if max(anchos) <= 0 or abs(anchos[1] - anchos[0]) \
            < 0.15 * max(anchos):
        return {"viento_dir": None, "viento_dir_x": None,
                "viento_angulo_deg": None,
                "flecha_px": int(flecha["area"]),
                "motivo": "punta_no_distinguible"}
    vec = eje if anchos[1] > anchos[0] else -eje
    # diag-1e716141: flecha real a 11 grados (derecha y
    # apenas abajo); el umbral 0.35 la daba horizontal.
    return {"viento_dir": (1 if vec[1] > 0.16 else
                           -1 if vec[1] < -0.16 else 0),
            "viento_dir_x": (1 if vec[0] > 0.16 else
                             -1 if vec[0] < -0.16 else 0),
            "viento_angulo_deg": round(
                math.degrees(math.atan2(vec[1], vec[0])), 1),
            "flecha_px": int(flecha["area"]),
            "flecha_bbox": [int(flecha["x"] + W * 0.35),
                            int(flecha["y"]),
                            int(flecha["w"]), int(flecha["h"])]}

def _bust_visual(frame, rojo_cy=None, dist_px=None):
    """Leyenda «Bust» leida de la pantalla (Jose 2026-12-17:
    tras unos tiros el gris ya no cuenta acierto, cuenta
    error). En el video la leyenda +1 (blanca) cambia a
    «Bust» salmon bajo el icono gris al llegar a Score 27,
    con banner «now counts as a missed shot!». El OCR casi
    nunca lo leia y el gris se contaba acierto. Zona anclada
    al tablero: x 24-33% y 0.30-0.42*distancia sobre el
    rojo; pixeles salmon del texto (sin bust: <=7 en el diag
    61170143; con bust: 55 en el video)."""
    if frame is None or not rojo_cy or not dist_px:
        return False
    H, W = frame.shape[:2]
    esc = _escala_juego(W)
    y0 = int(rojo_cy - 0.42 * dist_px)
    y1 = int(rojo_cy - 0.30 * dist_px)
    z = frame[max(0, y0):max(0, y1),
              int(W * 0.24):int(W * 0.33)].astype(int)
    if z.size == 0:
        return False
    R, G, B = z[:, :, 0], z[:, :, 1], z[:, :, 2]
    salmon = ((R > 175) & (R < 245) & (G > 105) & (G < 180)
              & (B > 95) & (B < 175) & (R - G > 40))
    return int(salmon.sum()) >= 25 * esc * esc

def _banner_gris_dardos(frame, hud_y=None):
    """Banner gris-azulado bajo la barra («The wind has
    changed...» / «...now counts as a missed shot»). Solo
    dispara la relectura OCR; el texto lo confirma OCR.
    diag-1e716141: con bandas el bosque de fondo daba
    px_norm 83-120 (falso presente permanente) contando
    píxeles sueltos: el banner real es un componente ANCHO
    y bajo, el bosque son manchas. Se exige componente de
    ancho >=18% de W y alto <=6% de W en la mitad superior,
    con px normalizados por escala del juego (W/960)."""
    if frame is None:
        return {"presente": False, "px_norm": 0}
    H, W = frame.shape[:2]
    esc0 = _escala_juego(W)
    if hud_y is not None:
        # Bajo el HUD (fila Score): sin ancla, el bosque y
        # el tablero daban falso presente permanente.
        y0 = int(hud_y + 10 * esc0)
        y1 = int(hud_y + 85 * esc0)
    else:
        y0, y1 = int(32 * esc0), int(H * 0.55)
    zona = frame[max(0, y0):max(0, y1),
                 int(W * 0.04):int(W * 0.78)]
    if zona.size == 0:
        return {"presente": False, "px_norm": 0}
    hsv = cv2.cvtColor(zona, cv2.COLOR_RGB2HSV)
    gris = cv2.inRange(hsv, np.array([90, 10, 70]),
                       np.array([115, 90, 190]))
    escala = max(W / 960.0, 0.2)
    px = float((gris > 0).sum()) / escala ** 2
    anchos = [c for c in _components(gris)
              if W * 0.18 <= c["w"] <= W * 0.75
              and c["h"] <= W * 0.07
              and c["area"] >= 90 * escala ** 2]
    # video: banner de texto da px_norm ~143 contra ~83 sin
    # banner (componentes de letras, no un rectangulo lleno)
    presente = bool(anchos) or px > (70 if hud_y is not None
                                     else 115)
    return {"presente": presente, "px_norm": round(px),
            "componentes_anchos": len(anchos)}

def _segmento_dardos_en(frame, x, y):
    """Color del segmento del tablero en (x, y) por HSV
    (mismos rangos que detect_tablero_dardos): azul = +1/Bust,
    beige = +2, verde = +3, rojo = +5/+1 Life. None si el
    píxel no es de ningún segmento (fuera del tablero)."""
    if frame is None or x is None or y is None:
        return None
    H, W = frame.shape[:2]
    xi, yi = int(round(x)), int(round(y))
    if not (0 <= xi < W and 0 <= yi < H):
        return None
    r = max(1, int(round(3 * W / 960.0)))
    parche = frame[max(0, yi - r):yi + r + 1,
                   max(0, xi - r - 1):xi + r + 2]
    if parche.size == 0:
        return None
    med = np.median(parche.reshape(-1, 3), axis=0).astype(np.uint8)
    h, sat, v = cv2.cvtColor(
        med.reshape(1, 1, 3), cv2.COLOR_RGB2HSV)[0, 0]
    h, sat, v = int(h), int(sat), int(v)
    # rojo brillante del segmento; la pared marrón (V~122)
    # no debe pasar por rojo fuera del tablero
    if (h <= 8 or h >= 172) and sat >= 165 and v >= 165:
        return "rojo"
    if 45 <= h <= 88 and sat >= 120 and v >= 70:
        return "verde"
    if 14 <= h <= 32 and 60 <= sat <= 175 and v >= 195:
        return "beige"
    if 95 <= h <= 130 and 30 <= sat <= 125 and 100 <= v <= 225:
        return "azul"
    return None

def _contar_vidas(frame):
    """Corazones rojos «Lives Left» arriba a la derecha, en
    dardos Y canastas (Jose 2026-12-17: leer vidas de
    pantalla en los dos y usarlas en el desempeno).
    Anclado a la fila Score: los corazones van bajo el
    titulo (SWISHY/THROWY...), cuyas letras rojas el
    contador viejo contaba como 3 vidas en canastas.
    None si no se ve ninguno: sin leer no se inventa 0;
    «No Lives Left» sin corazones tambien da None y el
    Game over lo confirma por su texto."""
    if frame is None:
        return None
    H, W = frame.shape[:2]
    if W != 960:
        frame = cv2.resize(
            frame, (960, max(1, int(H * 960 / W))),
            interpolation=cv2.INTER_NEAREST)
        H, W = frame.shape[:2]
    # diag-63240a1a: anclar a la fila Score fallaba (fila_y
    # de Best/otra fila) y vidas salia None o contaba letras
    # del titulo. Geometria real del contenido 960x573
    # centrado: corazones x~850+, y contenido 70-96, bajo el
    # titulo (y 48-60) y a la derecha de «Lives Left:».
    _sj = min(W / 960.0, H / 573.0)
    _top = max(0.0, (H - 573.0 * _sj) / 2.0)
    # zona principal (ventana Jose) y respaldo ancho (video
    # telefono, otra relacion de aspecto)
    for (y0, y1, x0, area_min, w_min, h_min) in (
            (int(_top + 58 * _sj), int(_top + 118 * _sj),
             int(W * 0.83), 60, 9, 8),
            (0, int(H * 0.18), int(W * 0.78), 35, 8, 7)):
        y0, y1 = max(0, y0), min(H, y1)
        zona = frame[y0:y1, x0:int(W * 0.97)]
        if zona.size == 0:
            continue
        hsv = cv2.cvtColor(zona, cv2.COLOR_RGB2HSV)
        rojo = cv2.inRange(hsv, np.array([0, 140, 120]),
                           np.array([8, 255, 255])) | cv2.inRange(
            hsv, np.array([172, 140, 120]),
            np.array([180, 255, 255]))
        corazones = [c for c in _components(rojo)
                     if c["area"] >= area_min
                     and w_min <= c["w"] <= 20 and h_min <= c["h"] <= 18
                     and c["area"] / max(c["w"] * c["h"], 1) >= 0.45]
        if not corazones:
            continue
        mejor = None
        for c in corazones:
            fila = [d for d in corazones
                    if abs(d["cy"] - c["cy"]) <= 8
                    and abs(d["w"] - c["w"]) <= 8]
            if mejor is None or len(fila) > len(mejor):
                mejor = fila
        if mejor and len(mejor) <= 10:
            return len(mejor)
    return None

def _contar_vidas_dardos(frame):
    return _contar_vidas(frame)

def _clasificar_resultado_dardos(segmento, bust_activo,
                                 life_activo, score_antes,
                                 score_despues, vidas_antes,
                                 vidas_despues, error_y, tol):
    """(resultado, extra) con las reglas del video: caer en
    el segmento azul con la leyenda en «Bust» cuenta como
    tiro fallado (bust_miss, descuenta vida); caer en el rojo
    con «+1 Life» (o ver subir los corazones) es acierto que
    suma vida y NO descuenta, aunque el Score no suba. Sin
    leyenda leída (None) el azul sigue siendo +1: no se
    inventa un bust."""
    score_subio = (score_antes is not None
                   and score_despues is not None
                   and score_despues > score_antes)
    vidas_subio = (vidas_antes is not None
                   and vidas_despues is not None
                   and vidas_despues > vidas_antes)
    vidas_bajo = (vidas_antes is not None
                  and vidas_despues is not None
                  and vidas_despues < vidas_antes)
    extra = {"segmento": segmento, "bust_activo": bust_activo,
             "life_activo": life_activo,
             "score_subio": bool(score_subio),
             "vidas_subio": bool(vidas_subio),
             "vidas_bajo": bool(vidas_bajo),
             "confirmado_por_vidas": bool(vidas_subio
                                          or vidas_bajo),
             "suma_vida": False, "descuenta_vida": False}
    # Segunda pasada: los deltas de resultado (Score/vidas)
    # mandan sobre el color del segmento estimado. Si se
    # contradicen entre si, una lectura esta mal: ambiguo,
    # no cuenta ni ensena (antes ganaba la primera rama).
    if score_subio and vidas_bajo:
        extra.update(confirmacion=None,
                     motivo="contradiccion: Score subio y "
                            "vidas bajaron")
        return "ambiguo", extra
    if segmento == "azul" and bust_activo and (
            vidas_subio or score_subio):
        extra.update(confirmacion=None,
                     motivo="contradiccion: segmento Bust "
                            "con Score/vidas subiendo")
        return "ambiguo", extra
    if vidas_bajo and segmento in ("azul", "beige",
                                    "verde", "rojo") and not (
            segmento == "azul" and bust_activo):
        # Pegar en segmento no descuenta vida: si los
        # corazones bajaron, el cruce/color se leyo mal o
        # el azul ya era Bust aunque la leyenda no se
        # hubiera leido. Manda el resultado en pantalla.
        extra.update(descuenta_vida=True,
                     confirmacion="vidas",
                     bust_deducido=bool(segmento == "azul"),
                     motivo="vidas bajaron pese a segmento "
                            "%s: fallo confirmado" % segmento)
        if segmento == "azul":
            return "bust_miss", extra
        return ("fallo_arriba" if error_y is not None
                and float(error_y) < 0 else
                "fallo_abajo" if error_y is not None
                else "fallo"), extra
    if segmento == "azul" and bust_activo and not vidas_subio:
        extra.update(descuenta_vida=True, confirmacion="segmento",
                     motivo="segmento Bust: cuenta como miss")
        return "bust_miss", extra
    if vidas_subio or (segmento == "rojo" and life_activo):
        extra.update(confirmacion=("vidas" if vidas_subio
                                   else "segmento"),
                     # +1 Life suma aunque el Score tambien
                     # suba; corazones subiendo en beige/
                     # verde no inventan vida extra.
                     suma_vida=bool(
                         (segmento == "rojo" and (
                             life_activo or vidas_subio))
                         or (vidas_subio
                             and segmento is None)),
                     motivo="segmento +1 Life: no descuenta")
        return "acierto", extra
    if score_subio:
        extra["confirmacion"] = "score"
        return "acierto", extra
    if vidas_bajo and segmento not in ("azul", "beige",
                                       "verde", "rojo"):
        # Los corazones de pantalla bajaron: fallo confirmado
        # por vidas aunque el cruce no se viera claro.
        extra.update(descuenta_vida=True, confirmacion="vidas",
                     motivo="vidas bajaron en pantalla: "
                            "fallo confirmado")
        return ("fallo_arriba" if error_y is not None
                and float(error_y) < 0 else
                "fallo_abajo" if error_y is not None
                else "fallo"), extra
    if segmento in ("azul", "beige", "verde", "rojo"):
        # diag-2475: pego en el tablero (+1/+2, Score 0->6) y se
        # conto fallo_arriba descontando vida estimada. Pegar
        # en un segmento suma puntos y no quita vida; el error_y
        # igual ensena al modelo a acercarse al rojo.
        extra["motivo"] = "pego en segmento %s: suma, no descuenta" % segmento
        # diag-33: sin confirmacion, tiros 3-5 no enseñaban al
        # modelo aunque el segmento confirmaba el acierto.
        extra["confirmacion"] = "segmento"
        return "acierto", extra
    if error_y is not None and abs(float(error_y)) <= tol:
        return "acierto", extra
    extra["descuenta_vida"] = True
    return ("fallo_arriba" if error_y is not None
            and float(error_y) < 0 else
            "fallo_abajo" if error_y is not None
            else "fallo"), extra

def _error_cuantitativo_hoops(obs, aro):
    return _error_cuantitativo_hoops_detalle(obs, aro)[0]

def _error_cuantitativo_hoops_detalle(obs, aro):
    """(error_x, fuente): cruce_aro/max_x = medido;
    rebote_cota = dirección confirmada, magnitud cota."""
    """Error firmado del tiro en px respecto al centro del aro:
    negativo = quedó corto (a la izquierda), positivo = se pasó.
    Se interpola dónde bajó el balón a la altura del aro; si rebotó
    antes de bajar a esa altura, manda su x máxima. Es la magnitud
    que permite corregir de un salto proporcional, no de a poquito
    (diag-0305: tiro 1 llegó a x=580 con centro del aro en 616:
    error -36 px, no un «corto» genérico)."""
    obs = _limpiar_trayectoria(obs, "hoops")
    if not obs or not aro or len(obs) < 2:
        return None, None
    ax, ay, aw, ah = aro
    centro = ax + aw / 2.0
    pts = [_punto_obs(o, "hoops") for o in obs]
    max_x = max(p[0] for p in pts)
    i_max = [p[0] for p in pts].index(max_x)
    if any(p[0] <= max_x - 40 for p in pts[i_max + 1:]):
        # Rebotó en el aro: llegó pero no entró. Error corto según
        # cuánto le faltó al centro, con un mínimo de -18 px aunque
        # la x máxima pase el centro (pegó en el aro trasero).
        return (round(min(max_x, centro) - centro - 18.0, 1),
                "rebote_cota")
    # Bajada a la altura del aro (antes de cualquier rebote: el
    # primer cruce descendente de y=ay con x avanzando).
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if y0 < ay <= y1 and x1 >= x0 - 5:
            f = (ay - y0) / max(y1 - y0, 1.0)
            return (round(x0 + (x1 - x0) * f - centro, 1),
                    "cruce_aro")
    return (round(max(p[0] for p in pts) - centro, 1),
            "max_x")

def _correccion_rapida(control_disparo, error, historial,
                       pendiente_defecto, pendiente_min, pendiente_max,
                       ganancia=0.9, delta_max=30.0,
                       secante_min=0.25):
    """Nuevo objetivo de un salto proporcional al error observado.

    control_disparo = valor REAL con el que se disparó (ángulo del
    dardo / dy predicha), no el objetivo: corregir desde el objetivo
    arrastra el error de puntería del clic. La pendiente
    error/control se estima por secante con el tiro anterior del
    historial [[control, error], ...] si es plausible; si no, la de
    la evidencia. Si el error cambió de signo respecto al tiro
    anterior (nos pasamos de lado), la ganancia se amortigua para
    no oscilar. Devuelve (nuevo, pendiente_usada, amortiguado)."""
    pendiente = pendiente_defecto
    hist = [h for h in (historial or [])
            if isinstance(h, (list, tuple)) and len(h) == 2]
    if hist:
        c0, e0 = float(hist[-1][0]), float(hist[-1][1])
        if abs(control_disparo - c0) >= 1.0:
            secante = (error - e0) / (control_disparo - c0)
            lo, hi = sorted((pendiente_min, pendiente_max))
            if lo <= secante <= hi and abs(secante) >= secante_min:
                pendiente = secante
    amortiguado = bool(hist and float(hist[-1][1]) * error < 0
                       and abs(error) >= 8)
    if amortiguado:
        ganancia *= 0.55
    delta = -ganancia * error / pendiente
    delta = max(-delta_max, min(delta_max, delta))
    return control_disparo + delta, pendiente, amortiguado


# ---------- modelo completo de tiro (Jose 2026-12-17) ----------
# Auditoria de metodo: un solo angulo objetivo no dice si el dardo
# va subiendo o bajando ni a que velocidad, y eso cambia el tiro.
# Modelo: error_y = b0 + b1*(angulo_predicho+45) + b2*(omega/50)
#   + b3*direccion + b4*((latencia_total_ms-105)/50)
# angulo_predicho ya incluye omega*latencia (donde estara el dardo
# cuando el clic presione); b2/b3/b4 aprenden el residuo que la
# direccion, la velocidad y la latencia dejan sobre el impacto.
# Error normalizado a dist=514 px para que el modelo sirva igual
# con otra ventana. Ridge hacia el prior (objetivo aprendido,
# pendiente 12 px/grado de la evidencia) para no dispararse con
# pocos tiros; cada tiro observado entra al historial guardado.
def _resolver_lineal(A, b):
    n = len(b)
    M = [list(A[i]) + [b[i]] for i in range(n)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(M[r][c]))
        if abs(M[piv][c]) < 1e-12:
            return None
        M[c], M[piv] = M[piv], M[c]
        d = M[c][c]
        M[c] = [v / d for v in M[c]]
        for r in range(n):
            if r != c and M[r][c]:
                f = M[r][c]
                M[r] = [v - f * w for v, w in zip(M[r], M[c])]
    return [M[i][n] for i in range(n)]

def _darts_mano_rel_y(mano_y, rojo_cy=None):
    """Altura de la mano RELATIVA al rojo. diag-1e716141:
    ventana 960x1040 con bandas, mano_y absoluta 477-600
    contra 254-372 a 960x573: la feature absoluta extrapolaba
    y contaminaba el modelo entre resoluciones. Filas viejas
    sin rojo_cy: se infiere la época por la altura (rojo a
    558 con bandas, 325 sin bandas, a escala 960)."""
    if mano_y is None:
        return None
    if rojo_cy is None:
        rojo_cy = 558.0 if float(mano_y) > 430 else 325.0
    return float(mano_y) - float(rojo_cy)

def _darts_features(pred_deg, omega_deg_s, lat_total_ms,
                    viento_mph=0, viento_dir=0, mano=None,
                    dist_px=None, rojo_cy=None, mano_vy=None,
                    mano_rel_y=None):
    """Entradas del modelo, normalizadas por escala/distancia
    para que el historial sirva entre resoluciones:
    [1, ángulo, omega, dirección, latencia, viento,
     velocidad vertical de la plataforma, mano relativa al
     rojo, distancia]. La plataforma se mueve en vertical y
     su velocidad al disparar mueve el impacto; la mano
     absoluta no (bandas). Historial viejo sin campo = 0."""
    direccion = 1.0 if omega_deg_s > 10 else (-1.0 if omega_deg_s < -10 else 0.0)
    try:
        viento = float(viento_mph or 0) * float(viento_dir or 0)
    except Exception:
        viento = 0.0
    escala = float(dist_px) / 514.0 if dist_px else 1.0
    rel = mano_rel_y
    if rel is None and mano is not None:
        try:
            rel = _darts_mano_rel_y(mano[1], rojo_cy)
        except Exception:
            rel = None
    mano_y_f = (float(rel) / (150.0 * escala)
                if rel is not None else 0.0)
    mano_vy_f = (float(mano_vy) / (150.0 * escala)
                 if mano_vy is not None else 0.0)
    dist_f = ((float(dist_px) - 514.0) / 200.0
              if dist_px else 0.0)
    return [1.0, float(pred_deg) + 45.0,
            float(omega_deg_s) / 50.0, direccion,
            (float(lat_total_ms) - 160.0) / 50.0,
            viento, mano_vy_f, mano_y_f, dist_f]

def _darts_fila_aprendible(h):
    """Filas viejas sin confirmar no enseñan: fallo sin
    segmento y error enorme era el cruce inventado desde el
    dardo clavado (diag-1e716141, error -206..-214)."""
    if h.get("error_fuente") in ("sintetico", "rebote_cota",
                                 "no_fiable"):
        return False
    # diag-f8732837: 24/39 filas sin confirmacion enseñaban
    # (incl. inicio con residuo +269). Solo confirmado+resultado.
    if h.get("inicio"):
        return False
    return h.get("confirmacion") in _CONFIRMACIONES

def _darts_modelo_ajustar(hist, objetivo_deg):
    """beta[9] ridge con pendiente de ángulo LIBRE de signo:
    forzarla >=4 (prior +12) hacía imposible aprender de la
    evidencia real (residuos -90..-190 tiro tras tiro, beta
    clavada en el tope 4.0 en diag-2475/1e716141). Prior
    débil +6 y mano relativa con prior físico (~0.5 px de
    impacto por px de plataforma)."""
    # diag-61170143: beta quedo [-105, -0.019, ...] y la
    # prediccion era -130 px constante a cualquier angulo:
    # pendiente colapsada a ~0, eso es lo insano, no el
    # signo. diag-63240a1a (47 filas aprendibles): beta[1]
    # +2.2..+7.1 en todo walk-forward y corr(pred_deg,
    # error)=+0.58: mas tendido (angulo menos negativo) =
    # impacto mas ABAJO, pendiente POSITIVA ~+3.5. El prior
    # -3.5 peleaba contra cada tiro y la compuerta de
    # disparo rechazaba el modelo siempre (ver _step_darts).
    # Prior +3.5 con intercepto que predice 0 en el objetivo.
    prior = [-3.5 * (float(objetivo_deg) + 45.0), 3.5, 0.0,
             0.0, 0.0, 2.9, 0.0, 20.0, 0.0]
    lam = [0.05, 15.0, 3.0, 3.0, 4.0, 1.0, 2.0, 6.0, 4.0]
    A = [[0.0] * 9 for _ in range(9)]
    b = [0.0] * 9
    filas = [h for h in (hist or [])
             if isinstance(h, dict) and _darts_fila_aprendible(h)]
    con_mano = [h for h in filas if h.get("mano_x") is not None]
    if len(con_mano) >= 4:
        filas = con_mano
    for i, h in enumerate(filas):
        try:
            mano_h = ([h["mano_x"], h["mano_y"]]
                      if h.get("mano_x") is not None
                      and h.get("mano_y") is not None else None)
            x = _darts_features(
                h["pred_deg"], h["omega"], h["lat_ms"],
                viento_mph=h.get("viento_mph"),
                viento_dir=h.get("viento_dir"), mano=mano_h,
                dist_px=h.get("dist_px"),
                rojo_cy=h.get("rojo_cy"),
                mano_vy=h.get("mano_vy_px_s"),
                mano_rel_y=h.get("mano_rel_y"))
            y = float(h["error_norm"])
        except Exception:
            continue
        if not all(math.isfinite(v) for v in x + [y]) or abs(y) > 600:
            continue
        w = 0.97 ** (len(filas) - 1 - i)  # diag-c3b343f6 walk-forward MAE 52.8->48.9; 0.88 vida media ~5 tiros, un outlier mandaba
        for r in range(9):
            b[r] += w * x[r] * y
            for c in range(9):
                A[r][c] += w * x[r] * x[c]
    for i in range(9):
        A[i][i] += lam[i]
        b[i] += lam[i] * prior[i]
    beta = _resolver_lineal(A, b) or prior
    topes = [(-600, 600), (-30.0, 30.0), (-90, 90), (-90, 90),
             (-90, 90), (-15, 15), (-120, 120), (-180, 180),
             (-60, 60)]
    return [max(lo, min(hi, float(v)))
            for v, (lo, hi) in zip(beta, topes)]

def _darts_modelo_predecir(beta, pred_deg, omega_deg_s,
                           lat_total_ms, dist_px=514.0,
                           viento_mph=0, viento_dir=0,
                           mano=None, rojo_cy=None,
                           mano_vy=None, mano_rel_y=None):
    x = _darts_features(pred_deg, omega_deg_s, lat_total_ms,
                        viento_mph=viento_mph,
                        viento_dir=viento_dir, mano=mano,
                        dist_px=dist_px, rojo_cy=rojo_cy,
                        mano_vy=mano_vy, mano_rel_y=mano_rel_y)
    x = x[:len(beta)]
    norm = sum(bi * xi for bi, xi in zip(beta, x))
    return norm * float(dist_px or 514.0) / 514.0

def _modelo_confianza(hist, residuos):
    """Honesta: pocos tiros o residuos grandes = baja, aunque el
    modelo ya dispare con el. Direcciones vistas cuentan."""
    n = len(hist or [])
    rmse = (math.sqrt(sum(r * r for r in residuos) / len(residuos))
            if residuos else None)
    dirs = set()
    for h in hist or []:
        try:
            dirs.add(1 if float(h["omega"]) > 10 else
                     (-1 if float(h["omega"]) < -10 else 0))
        except Exception:
            pass
    if n < 5 or rmse is None:
        nivel = "baja"
    elif n >= 15 and rmse <= 35 and len(dirs - {0}) >= 2:
        nivel = "alta"
    elif rmse <= 60:
        nivel = "media"
    else:
        nivel = "baja"
    return {"nivel": nivel, "tiros": n,
            "error_tipico_px": round(rmse, 1) if rmse is not None else None,
            "direcciones_vistas": sorted(dirs)}

# Canastas, mismo criterio: error_x = b0 + b1*dy_predicha
#   + b2*(velocidad/100). dy_predicha ya incluye vel*latencia;
# b2 aprende el residuo de velocidad (diag-0341: bajando rapido
# quedaba corto aunque la dy predicha era la del objetivo).
# Jose 2026-12-17: el aro cambia de lugar y en nivel mas
# alto se mueve de lado a lado. Tiempo de vuelo estimado del
# balon hasta el aro: la distancia que manda es la predicha
# a la llegada (distancia actual + vx_aro * vuelo), no la
# del instante del clic.
HOOPS_TIEMPO_VUELO_S = 0.85

def _hoops_features(pred_dy, vel_px_s, distancia_x_aro=None,
                    escala=1.0, aro_vx_px_s=None):
    """Entradas normalizadas a escala 960: dy, velocidad y
    distancia plataforma-aro en px de esa escala, más
    interacción dy*velocidad. Sin distancia, tiros con el aro
    a otra distancia/altura se mezclaban y la pendiente se
    clavaba en el tope (beta -0.5, error típico 80-90 px).
    Sexta entrada: velocidad lateral del aro (Jose: en nivel
    alto se mueve lado a lado); si el aro se aleja durante el
    vuelo el balon queda corto en x, y eso se aprende."""
    esc = float(escala or 1.0)
    dy = float(pred_dy) / esc
    vel = float(vel_px_s) / esc
    dist_f = ((float(distancia_x_aro) / esc - 520.0) / 60.0
              if distancia_x_aro else 0.0)
    aro_vx = float(aro_vx_px_s or 0.0) / esc
    return [1.0, dy, vel / 100.0, dist_f,
            (dy / 100.0) * (vel / 100.0), aro_vx / 100.0]

def _hoops_fila_norm(h):
    """(pred_dy, vel, error, distancia, escala, aro_vx) en
    px escala 960. Filas viejas sin aro_vx: 0 (aro quieto)."""
    esc = float(h.get("escala_juego") or 1.0)
    pred = h.get("pred_dy_norm")
    if pred is None:
        pred = float(h["pred_dy"]) / esc
    vel = h.get("vel_norm")
    if vel is None:
        vel = float(h["vel"]) / esc
    error = h.get("error_norm")
    if error is None:
        error = float(h["error_x"]) / esc
    aro_vx = h.get("aro_vx_norm")
    if aro_vx is None:
        aro_vx = float(h.get("aro_vx_px_s") or 0.0) / esc
    dist = h.get("distancia_x_aro_predicha")
    if dist is None:
        dist = h.get("distancia_x_aro")
    return float(pred), float(vel), float(error), dist, esc, \
        float(aro_vx)

def _hoops_modelo_ajustar(hist, objetivo_dy):
    """beta[5], pendiente libre de signo y errores
    normalizados: el historial no se contamina entre
    resoluciones. Filas con error sintético/no confirmado
    no enseñan."""
    # Prior fisico aro lateral: error -= vx_aro * vuelo
    # (feature vx/100 -> beta ~ -85); se aprende desde ahi.
    prior = [1.0 * float(objetivo_dy), -1.0, 0.0, 0.0, 0.0,
             -60.0]
    lam = [0.05, 0.35, 1.0, 2.0, 3.0, 0.8]
    A = [[0.0] * 6 for _ in range(6)]
    b = [0.0] * 6
    filas = [h for h in (hist or []) if isinstance(h, dict)
             and h.get("error_fuente") not in
             ("sintetico", "rebote_cota", "no_fiable")
             and h.get("confirmacion") in _CONFIRMACIONES]
    for i, h in enumerate(filas):
        try:
            pred, vel, y, dist, esc, aro_vx = _hoops_fila_norm(h)
            x = _hoops_features(pred, vel, dist, escala=1.0,
                                aro_vx_px_s=aro_vx)
        except Exception:
            continue
        if not all(math.isfinite(v) for v in x + [y]) \
                or _hoops_resultado_imposible(y):
            continue
        w = 0.97 ** (len(filas) - 1 - i)
        for r in range(6):
            b[r] += w * x[r] * y
            for c in range(6):
                A[r][c] += w * x[r] * x[c]
    for i in range(6):
        A[i][i] += lam[i]
        b[i] += lam[i] * prior[i]
    beta = _resolver_lineal(A, b) or prior
    topes = [(-300, 300), (-6.0, 6.0), (-120, 120),
             (-90, 90), (-70, 70), (-140, 20)]
    return [max(lo, min(hi, float(v)))
            for v, (lo, hi) in zip(beta, topes)]

def _hoops_modelo_predecir(beta, pred_dy, vel_px_s,
                           distancia_x_aro=None, escala=1.0,
                           aro_vx_px_s=None):
    """Error predicho en px de la escala actual. Beta viejo
    de 5 (guardado/pruebas) sigue valiendo: la sexta entrada
    solo suma si el beta la trae."""
    esc = float(escala or 1.0)
    x = _hoops_features(pred_dy, vel_px_s, distancia_x_aro,
                        escala=esc, aro_vx_px_s=aro_vx_px_s)
    return sum(bi * xi for bi, xi in zip(beta, x[:len(beta)])) * esc

def _parsear_banner_ocr(texto):
    """(segundos|None, actividad|None) del texto OCR del banner.
    Lee el título (Darts/Basketball) y «wait another N seconds»
    (también minutos, y confusiones típicas O->0, l/I->1)."""
    if not texto:
        return None, None
    import re as _re
    t = texto.lower()
    actividad = None
    if "basket" in t or "bask" in t:
        actividad = "hoops"
    elif "dart" in t:
        actividad = "darts"
    def _num(tok):
        return int(tok.translate(str.maketrans(
            {"o": "0", "l": "1", "i": "1", "|": "1"})))
    segundos = None
    m = _re.search(r"([0-9oil|]{1,4})\s*(?:minutes?|minutos?)", t)
    if m:
        segundos = _num(m.group(1)) * 60
    m = _re.search(r"([0-9oil|]{1,4})\s*(?:seconds?|secs?|segundos?)", t)
    if m:
        segundos = (segundos or 0) + _num(m.group(1))
    if segundos is None and "wait" in t:
        m = _re.search(r"another\s+([0-9oil|]{1,4})", t)
        if m:
            segundos = _num(m.group(1))
    if segundos is not None and not (0 < segundos <= 1200):
        segundos = None
    return segundos, actividad

# Pantalla inicial de dardos: el clic ES un lanzamiento; si no pega en
# el tablero la partida no empieza. Mecánica según Jose (2026-12-17):
# «no se trata de dar click en el color, el dardo sube y baja y es
# como apuntas, al dar click se dispara a la altura que vaya el
# dardo». El clic puede ser en cualquier parte de la ventana: lo que
# importa es el MOMENTO según el ángulo del dardo. Nada de probar
# puntos de clic: un solo punto seguro y disparar cuando el ángulo
# detectado llega al objetivo aprendido.
# Evidencia diag-0227 (16 lanzamientos, texto nunca desapareció): el
# clic SÍ dispara (dardo visible volando en cada captura tras clic),
# pero disparando a ángulo detectado ~-20° el dardo ya va ~160 px
# por debajo de la línea predicha a mitad de vuelo (cola en ~(660,388)
# en 960x573) y cae bajo el tablero. La caída real es mucho mayor que
# el drop_px del modelo: hay que disparar con el dardo más arriba
# (ángulo del dardo más negativo; oscila entre ~-18° y ~-58°) y aprender
# el ángulo objetivo observando dónde cruza el dardo el tablero.
INICIO_DARDOS_MAX_LANZAMIENTOS = 8  # con observación y ajuste, no a ciegas
DARTS_ANGULO_OBJETIVO_INICIAL = -45.0  # grados detectados, ver arriba
SIN_CLIC_AVISO_S = 6.0  # diag-0311: 45 s sin disparar es demasiado

DEFAULTS = {
    "darts_hand": None, "darts_red": None,
    "hoops_platform": None, "hoops_rim": None,
    # wind_dir: signo vertical leído de la flecha (+1 abajo,
    # -1 arriba, 0 sin viento/horizontal, None mph leído pero
    # dirección sin leer: no se aplica ni se inventa).
    "wind_mph": 0, "wind_dir": 0, "wind_px": 6,
    "darts_bust_activo": None, "darts_life_activo": None,
    "darts_vidas_est": 3,
    "drop_px": 25, "latency_ms": 35, "darts_tol": 14,
    "hoops_target_dy": 0, "hoops_tol": 8, "hacer": {"minar": True, "darts": True, "hoops": True},
    # Ángulo detectado (grados) al que disparar para pegar en el rojo,
    # aprendido de la trayectoria observada de cada lanzamiento.
    # None = aún no aprendido: se parte de DARTS_ANGULO_OBJETIVO_INICIAL.
    "darts_angulo_objetivo": None,
    # Historial del modelo completo (angulo/direccion/velocidad/
    # latencia -> error) y del de canastas (dy/velocidad -> error).
    "darts_modelo_hist": [], "hoops_modelo_hist": [],
    # Modo desarrollo (Jose 2026-12-17): manda el diagnóstico solo
    # al repo privado cuando hay datos suficientes, pasa a solo
    # minar y se actualiza solo con la versión nueva de GitHub.
    "desarrollo": {"activo": False, "ultimo_envio_t": 0,
                   "aprendizaje_enviado": 0, "hacer_previo": None,
                   "esperando_actualizacion": False,
                   "autoarranque": False,
                   "pausa_manual": False, "motivo_pausa": "",
                   "chat_whatsapp": ""},
}

def _tamano_ventana(req_w, req_h, pantalla_w, pantalla_h, guardado=None):
    """Tamaño inicial de la ventana: todo el contenido visible,
    sin pasarse de la pantalla (Jose 2026-12-17: salía cortada y
    la tuvo que hacer más grande). Si Jose dejó un tamaño mayor,
    se respeta; si dejó uno menor que el contenido, manda el
    contenido para que nada quede cortado. Si ni así cabe en la
    pantalla, se topa al 96% y el scroll muestra el resto."""
    cap_w = max(320, int(pantalla_w * 0.96))
    cap_h = max(320, int(pantalla_h * 0.96))
    w, h = int(req_w), int(req_h)
    if isinstance(guardado, dict):
        try:
            w = max(w, int(guardado.get("ancho") or 0))
            h = max(h, int(guardado.get("alto") or 0))
        except Exception:
            pass
    return min(w, cap_w), min(h, cap_h)


def _area_trabajo(pantalla_w, pantalla_h):
    """Area util sin barra de tareas (Windows SPI_GETWORKAREA);
    fuera de Windows, la pantalla completa."""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            r = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(
                    0x0030, 0, ctypes.byref(r), 0):
                return (r.left, r.top, r.right - r.left,
                        r.bottom - r.top)
        except Exception:
            pass
    return (0, 0, int(pantalla_w), int(pantalla_h))


def _area_trabajo_para_rect(rect):
    """Area de trabajo del monitor donde esta rect (x,y,w,h),
    no siempre el primario (SPI_GETWORKAREA). None si no se
    puede: el caller usa el area primaria de siempre."""
    if os.name != "nt" or not rect:
        return None
    try:
        import ctypes
        from ctypes import wintypes
        u32 = ctypes.windll.user32
        class _MI(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD),
                        ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD)]
        pt = wintypes.POINT(int(rect[0] + rect[2] // 2),
                            int(rect[1] + rect[3] // 2))
        mon = u32.MonitorFromPoint(pt, 2)  # NEAREST
        if not mon:
            return None
        mi = _MI()
        mi.cbSize = ctypes.sizeof(_MI)
        if not u32.GetMonitorInfoW(mon, ctypes.byref(mi)):
            return None
        r = mi.rcWork
        return (r.left, r.top, r.right - r.left,
                r.bottom - r.top)
    except Exception:
        return None


def _geometria_media_pantalla(pantalla_w, pantalla_h):
    """Jose 2026-12-17 (foto): al iniciar, ventana en la mitad
    izquierda, alto completo del area de trabajo sin tapar la
    barra de tareas, todo visible sin scroll. El tamano guardado
    viejo no la desacomoda."""
    x, y, w, h = _area_trabajo(pantalla_w, pantalla_h)
    return (max(320, w // 2), max(320, h), x, y)


def load_cfg():
    cfg = copy.deepcopy(DEFAULTS)
    if os.path.exists(CFG_PATH):
        try:
            with open(CFG_PATH, encoding="utf-8") as fh:
                guardado = json.load(fh)
            if not isinstance(guardado, dict):
                raise ValueError("calibracion.json no es un objeto")
            cfg.update(copy.deepcopy(guardado))
        except Exception:
            # No perder la evidencia ni arrancar con datos a medias:
            # copia del archivo dañado y valores por defecto.
            try:
                copia = CFG_PATH + ".corrupta-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
                if not os.path.exists(copia):
                    with open(CFG_PATH, "rb") as a, open(copia, "wb") as b:
                        b.write(a.read())
            except Exception:
                pass
            cfg = copy.deepcopy(DEFAULTS)
    # Concepto viejo (ronda de puntos de clic): el punto no importa,
    # importa el ángulo del dardo. Fuera de calibracion.json.
    cfg.pop("darts_inicio_clic", None)
    # diag-0223/0236: hoops_target_dy quedó contaminado en 45 por
    # falsos «paso» del icono de recompensa; el aprendizaje topa a
    # +-30, así que un valor guardado fuera de ahí no es válido.
    try:
        cfg["hoops_target_dy"] = max(-30.0, min(30.0,
                                                float(cfg["hoops_target_dy"])))
    except Exception:
        cfg["hoops_target_dy"] = 0.0
    # diag-0305: el objetivo quedó clavado en el tope 30 y los
    # rebotes en el aro se contaban como aciertos, así que nunca
    # bajaba (Score 0 con 3 «aciertos»). Un valor en el tope de esa
    # época está contaminado: se reinicia una vez y el aprendizaje
    # con la clasificación corregida lo vuelve a encontrar.
    if not cfg.get("hoops_objetivo_v2"):
        cfg["hoops_objetivo_v2"] = True
        if cfg["hoops_target_dy"] >= 29.9:
            cfg["hoops_target_dy"] = 0.0
    # diag-0311: el ángulo objetivo quedó en -31.75°, inalcanzable en
    # partida (el dardo llega a -24.6° ahí; -30.75° era de la
    # pantalla inicial, con el personaje en otro sitio). La
    # corrección vieja usaba el modelo geométrico (~9 px/grado)
    # cuando la sensibilidad real medida es ~39 px/grado: a -26°
    # cruzó 103 px arriba del rojo y a -18.7° cruzó 188 px abajo,
    # así que el ángulo bueno interpolado es ~-23.4°. Un objetivo
    # guardado más arriba de -27° está contaminado: se repara una
    # vez con esa evidencia y el aprendizaje rápido lo afina.
    if not cfg.get("darts_objetivo_v2"):
        cfg["darts_objetivo_v2"] = True
        v = cfg.get("darts_angulo_objetivo")
        if v is not None and float(v) < -27.0:
            cfg["darts_angulo_objetivo"] = -23.5
    # Jose 2026-12-17: es el DARDO el que sube y baja, no el brazo.
    # El ángulo ahora se mide directo del dardo (cola amarilla + eje,
    # rango visto -18..-58°); el objetivo e historial guardados eran
    # del proxy de píxeles blancos del cuerpo y ya no sirven en esta
    # escala: se reinician una vez y el aprendizaje los reencuentra.
    if not cfg.get("darts_objetivo_v3"):
        cfg["darts_objetivo_v3"] = True
        cfg["darts_angulo_objetivo"] = None
        cfg["darts_hand"] = None
        hist = cfg.get("aprendizaje_hist")
        if isinstance(hist, dict):
            hist["darts"] = []
    hacer = cfg.get("hacer")
    if not isinstance(hacer, dict):
        hacer = {}
    cfg["hacer"] = {k: bool(hacer.get(k, True)) for k in CHECKS_HACER}
    if not isinstance(cfg.get("aprendizaje_hist"), dict):
        cfg["aprendizaje_hist"] = {"darts": [], "hoops": []}
    for modo in ("darts", "hoops"):
        if not isinstance(cfg["aprendizaje_hist"].get(modo), list):
            cfg["aprendizaje_hist"][modo] = []
    dev = cfg.get("desarrollo")
    if not isinstance(dev, dict):
        dev = {}
    base_dev = copy.deepcopy(DEFAULTS["desarrollo"]); base_dev.update(dev)
    cfg["desarrollo"] = base_dev
    for clave, defecto, lo, hi in (
            ("latency_ms", 35, 0, 500), ("darts_tol", 14, 1, 60),
            ("hoops_tol", 8, 1, 40), ("drop_px", 25, -200, 200)):
        try:
            cfg[clave] = max(lo, min(hi, float(cfg.get(clave, defecto))))
        except Exception:
            cfg[clave] = defecto
    for clave in ("darts_hand", "darts_red", "hoops_platform", "hoops_rim"):
        v = cfg.get(clave)
        if v is not None:
            try:
                cfg[clave] = [float(v[0]), float(v[1])]
            except Exception:
                cfg[clave] = None
    if not isinstance(cfg.get("cooldown_hasta"), dict):
        cfg["cooldown_hasta"] = {}
    cfg["cooldown_hasta"] = {k: float(v) for k, v in cfg["cooldown_hasta"].items()
                             if k in ("darts", "hoops") and _es_numero(v)}
    try:
        cfg["wind_mph"] = max(0.0, min(30.0,
                                       float(cfg.get("wind_mph") or 0)))
    except Exception:
        cfg["wind_mph"] = 0
    if cfg.get("wind_dir") not in (-1, 0, 1, None):
        cfg["wind_dir"] = None
    if not cfg["wind_mph"]:
        cfg["wind_dir"] = 0
    for clave in ("darts_bust_activo", "darts_life_activo"):
        if cfg.get(clave) not in (True, False, None):
            cfg[clave] = None
    try:
        cfg["darts_vidas_est"] = max(0, min(5, int(
            cfg.get("darts_vidas_est"))))
    except Exception:
        cfg["darts_vidas_est"] = 3
    for clave in ("darts_modelo_hist", "hoops_modelo_hist"):
        v = cfg.get(clave)
        cfg[clave] = [h for h in v if isinstance(h, dict)][-60:] \
            if isinstance(v, list) else []
    if not isinstance(cfg.get("intentos"), dict):
        cfg["intentos"] = {}
    return cfg

def _es_numero(v):
    try:
        return math.isfinite(float(v))
    except Exception:
        return False

def save_cfg(cfg):
    """Atómico, con lock y copia profunda: ningún hilo guarda un
    dict a medio mutar ni deja calibracion.json truncado."""
    with _cfg_lock:
        datos = copy.deepcopy(cfg)
        _escribir_json_atomico(CFG_PATH, datos, indent=1)

# ---------- detección (frame RGB uint8, puede ser un ROI o frame reducido) ----------
# origin=(x0,y0) del ROI en la pantalla completa; full=(ancho,alto) de pantalla;
# esc = escala del frame respecto a pantalla (1.0 normal, 0.5 sin calibrar).
# Las coordenadas devueltas SIEMPRE van en píxeles de pantalla completa.
def _components(mask, origin=(0, 0), esc=1.0):
    n, lab, stats, cent = cv2.connectedComponentsWithStats(mask, 8)
    ox, oy = origin
    out = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        out.append(dict(x=int(round(ox + x / esc)), y=int(round(oy + y / esc)),
                        w=int(round(w / esc)), h=int(round(h / esc)),
                        area=int(round(area / esc ** 2)),
                        cx=float(ox + cent[i][0] / esc), cy=float(oy + cent[i][1] / esc)))
    return out

def _banda_contenido_y(W, H, margen=40.0):
    """(y0, y1) del contenido 960x573 centrado + margen, para
    capturar ROI sin las bandas negras de una ventana alta
    (960x1040: la franja era 0..1040 y plataforma/aro/rojo viven
    en el contenido). Ventana con aspecto del contenido: banda
    completa, sin cambio."""
    sj = min(float(W) / 960.0, float(H) / 573.0)
    top = max(0.0, (float(H) - 573.0 * sj) / 2.0)
    return (max(0, int(top - margen * sj)),
            min(int(H), int(top + (573.0 + margen) * sj)))


def _escala_juego(W):
    """Escala del lienzo del juego respecto a 960 de ancho.
    Todo umbral en px de dardos/canastas se multiplica por
    esto (Jose cambia la resolución de la ventana); las
    fracciones de H no sirven con bandas (960x1040)."""
    return max(0.3, float(W) / 960.0)

def _mask_zero(mask, origin, esc, full, x_lo=None, x_hi=None, y_lo=None, y_hi=None):
    """Apaga en la máscara lo que en pantalla completa quede fuera de la franja dada
    (mismos cortes relativos que antes, pero sobre el ROI)."""
    ox, oy = origin
    mh, mw = mask.shape
    if x_lo is not None:  # apagar x_global < x_lo
        mask[:, :max(0, min(mw, int((x_lo - ox) * esc)))] = 0
    if x_hi is not None:  # apagar x_global >= x_hi
        mask[:, max(0, min(mw, int((x_hi - ox) * esc))):] = 0
    if y_lo is not None:
        mask[:max(0, min(mh, int((y_lo - oy) * esc))), :] = 0
    if y_hi is not None:
        mask[max(0, min(mh, int((y_hi - oy) * esc))):, :] = 0

def detect_red(frame, near=None, origin=(0, 0), esc=1.0, full=None):
    """Segmento rojo +5 del tablero: componente rojo alto y angosto a la derecha."""
    h, w = frame.shape[:2]
    W, H = full or (int(w / esc), int(h / esc))
    hsv = cv2.cvtColor(frame, cv2.COLOR_RGB2HSV)
    # Rojo brillante del segmento +5 (H~0, S~200, V~228 en captura real).
    # El fondo de franjas marrones (H~11, V~170) quedaba dentro del rango
    # viejo y se detectaba como un «rojo» gigante: fuera.
    m1 = cv2.inRange(hsv, np.array([0, 165, 165]), np.array([7, 255, 255]))
    m2 = cv2.inRange(hsv, np.array([173, 165, 165]), np.array([180, 255, 255]))
    mask = cv2.bitwise_or(m1, m2)
    _mask_zero(mask, origin, esc, (W, H), x_lo=W * 0.72)
    _s = _escala_juego(W)
    cands = [c for c in _components(mask, origin, esc)
             if c["area"] >= 40 * _s * _s and c["h"] >= c["w"] * 0.8
             and c["h"] >= 12 * _s and c["w"] <= W * 0.07]
    if not cands:
        return None
    if near:
        cands.sort(key=lambda c: (c["cx"] - near[0]) ** 2 + (c["cy"] - near[1]) ** 2)
    else:
        cands.sort(key=lambda c: -c["area"])
    return cands[0]

def detect_dart_angle_detalle(frame, hand_hint, origin=(0, 0), esc=1.0, full=None, excluir_deg=None):
    """(resultado|None, info) del ángulo del DARDO que sube y baja en la mano (Jose 2026-12-17:
    es el dardo el que oscila, el dardo del personaje está quieto).
    Localiza la cola amarilla del dardo cerca de la mano y mide la
    dirección de su eje (píxeles grises/blancos del vástago) con un
    barrido de rayos desde la cola. Devuelve (ángulo_rad, cola_xy
    en pantalla) o None. El detector anterior medía píxeles blancos
    del cuerpo/dardo cerca de la mano: un proxy indirecto cuyo
    objetivo aprendido (-28°) quedaba inalcanzable en partida."""
    info = {"candidatos": [], "rechazados": [],
            "excluidos_deg": list(excluir_deg or [])}
    h, w = frame.shape[:2]
    W, H = full or (int(w / esc), int(h / esc))
    ox, oy = origin
    if hand_hint:
        hx, hy = (hand_hint[0] - ox) * esc, (hand_hint[1] - oy) * esc
    else:
        hx, hy = w * 0.5, h * 0.5
    R = max(90, int(W * 0.11)) * esc
    x0, x1 = max(0, int(hx - R)), min(w, int(hx + R))
    y0, y1 = max(0, int(hy - R)), min(h, int(hy + R))
    if x1 - x0 < 20 or y1 - y0 < 20:
        return None, info
    crop = frame[y0:y1, x0:x1]
    hsv = cv2.cvtColor(crop, cv2.COLOR_RGB2HSV)
    yellow = cv2.inRange(hsv, np.array([18, 120, 140]),
                         np.array([38, 255, 255]))
    n, lab, stats, cents = cv2.connectedComponentsWithStats(yellow, 8)
    cands = []
    for i in range(1, n):
        area, bw, bh = stats[i][4], stats[i][2], stats[i][3]
        _sj = _escala_juego(W)
        if area < 20 * (esc * _sj) ** 2 or bw > 45 * esc * _sj or bh > 45 * esc * _sj:
            continue
        cx, cy = cents[i][0] + x0, cents[i][1] + y0
        dist = math.hypot(cx - hx, cy - hy)
        # La cola en la mano queda cerca de la pista; un dardo ya en
        # vuelo (cola lejos) no es el dardo que oscila.
        if dist <= max(58.0 * _sj, W * 0.06) * esc:
            cands.append((dist, cx, cy))
    if not cands:
        return None, info
    cands.sort()
    tx, ty = cands[0][1], cands[0][2]
    lx, ly = tx - x0, ty - y0
    # Vástago del dardo: gris/blanco de baja saturación. Las franjas
    # beige del fondo tienen más saturación y no cuentan.
    shaft = ((hsv[:, :, 1] < 55) & (hsv[:, :, 2] > 90)).astype(np.float32)
    # Barrido vectorizado: el bucle python (192 angulos x ~28
    # puntos, hasta 6 veces por frame con los respaldos) era la
    # causa principal de fps=4/cpu=91 en la foto v22.
    angs = np.arange(-78.0, 18.0, 0.5)
    dists = np.arange(14.0, 68.1, 2.0) * esc * _escala_juego(W)
    xs = np.round(lx + np.outer(np.cos(np.radians(angs)), dists)).astype(int)
    ys = np.round(ly + np.outer(np.sin(np.radians(angs)), dists)).astype(int)
    validos = (xs >= 0) & (xs < crop.shape[1]) & (ys >= 0) & (ys < crop.shape[0])
    xc = np.clip(xs, 0, crop.shape[1] - 1)
    yc = np.clip(ys, 0, crop.shape[0] - 1)
    vals = shaft[yc, xc]
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            vals = np.maximum(vals, shaft[np.clip(yc + dy, 0, crop.shape[0] - 1),
                                          np.clip(xc + dx, 0, crop.shape[1] - 1)])
    vals = np.where(validos, vals, 0.0)
    cnt = validos.sum(axis=1)
    medias = np.where(cnt > 0, vals.sum(axis=1) / np.maximum(cnt, 1), 0.0)
    scores = [(float(a), float(m)) for a, m in zip(angs, medias)]
    # Picos locales del barrido (candidatos crudos, para el
    # diagnóstico) y elección SOLO entre picos válidos.
    # diag-63da: un cluster constante en +16.5° (fondo/mano, en
    # el borde del barrido) ganaba siempre: ang_max ~+16.5 y
    # error +800 en sin_clic, y el dardo real era el segundo
    # pico. El dardo oscila aprox. -64..-8: un pico >-5° (o
    # <-70°) no es el dardo, se ignora ese cluster y se busca
    # el siguiente pico válido; igual con ángulos excluidos por
    # constantes en el tiempo (los pasa _step_darts).
    picos = []
    for k, (d, sc) in enumerate(scores):
        izq = scores[k - 1][1] if k else -1.0
        der = scores[k + 1][1] if k + 1 < len(scores) else -1.0
        if sc >= izq and sc >= der and sc > 0.2:
            picos.append((d, sc))
    if not picos:
        picos = [max(scores, key=lambda t: t[1])]
    picos.sort(key=lambda t: -t[1])
    # fusionar picos pegados (mismo cluster)
    fusionados = []
    for d, sc in picos:
        if any(abs(d - d0) <= 6.0 for d0, _ in fusionados):
            continue
        fusionados.append((d, sc))
    info["candidatos"] = [
        {"angulo_deg": round(d, 1), "score": round(sc, 3)}
        for d, sc in fusionados[:6]]
    info["cola"] = [round(float(ox + tx / esc), 1),
                    round(float(oy + ty / esc), 1)]
    validos = []
    for d, sc in fusionados:
        # diag-1afa5b02: la oscilacion real llega a +17 grados
        # con la misma cola amarilla y score 0.86-0.89; la puerta
        # <=-5 descartaba media oscilacion (deteccion 7.8%).
        # Hasta +20 solo alimenta tracking/omega: el objetivo de
        # disparo sigue topado a [-64,-8] y la compuerta al rojo
        # no deja gastar vida con angulo positivo.
        if not (-70.0 <= d <= 20.0):
            info["rechazados"].append(
                {"angulo_deg": round(d, 1),
                 "score": round(sc, 3),
                 "motivo": "cluster_fuera_de_oscilacion"})
        elif any(abs(d - e) <= 6.0
                 for e in (excluir_deg or [])):
            info["rechazados"].append(
                {"angulo_deg": round(d, 1),
                 "score": round(sc, 3),
                 "motivo": "cluster_constante_excluido"})
        else:
            validos.append((d, sc))
    if not validos:
        return None, info
    best_deg, best_score = validos[0]
    if best_score < 0.45:
        info["rechazados"].append(
            {"angulo_deg": round(best_deg, 1),
             "score": round(best_score, 3),
             "motivo": "score_bajo"})
        return None, info
    # Margen sobre el mejor pico válido lejano: sin margen es
    # ambiguo (fondo/personaje), no se inventa un ángulo. El
    # cluster rechazado no cuenta para el margen: era el que
    # tapaba al dardo real en diag-63da.
    segundo = max((sc for d, sc in validos
                   if abs(d - best_deg) > 6.0), default=0.0)
    info["margen"] = round(best_score - segundo, 3)
    if best_score - segundo < 0.07:
        info["rechazados"].append(
            {"angulo_deg": round(best_deg, 1),
             "score": round(best_score, 3),
             "motivo": "sin_margen_sobre_segundo_pico"})
        return None, info
    # Refinar con el centroide de los ángulos cercanos al pico.
    cerca = [(d, sc) for d, sc in scores
             if abs(d - best_deg) <= 3.0 and sc >= best_score - 0.15]
    peso = sum(sc for _, sc in cerca)
    if peso > 0:
        best_deg = sum(d * sc for d, sc in cerca) / peso
    info["elegido_deg"] = round(best_deg, 2)
    info["elegido_score"] = round(best_score, 3)
    tail = (float(ox + tx / esc), float(oy + ty / esc))
    return (math.radians(best_deg), tail), info


def detect_dart_angle(frame, hand_hint, origin=(0, 0), esc=1.0,
                      full=None, excluir_deg=None):
    """Ángulo del dardo o None (ver detect_dart_angle_detalle:
    ignora el cluster constante fuera de la oscilación y busca
    el siguiente pico válido)."""
    resultado, _info = detect_dart_angle_detalle(
        frame, hand_hint, origin, esc, full,
        excluir_deg=excluir_deg)
    return resultado

def _zona_icono_chat(x, y, W, H):
    """Zona del icono de chat de IdleOn o None (Jose
    2026-12-18: a veces el clic cae en el icono de chat).
    Coordenadas de ventana; el contenido 960x573 va centrado
    con bandas, así que se mide desde el contenido, no con
    fracciones de H. Medido en capturas diag-33: burbuja
    abajo a la izquierda (x 3-28, y contenido 482-509, sobre
    la barra inferior) y burbuja al pie del panel de chat
    abierto (x ~275-300, y contenido ~150-170)."""
    if not W or not H or x is None or y is None:
        return None
    sj = min(float(W) / 960.0, float(H) / 573.0)
    if sj <= 0:
        return None
    rx = float(x) - (float(W) - 960.0 * sj) / 2.0
    ry = float(y) - (float(H) - 573.0 * sj) / 2.0
    if rx <= 52.0 * sj and 460.0 * sj <= ry <= 528.0 * sj:
        return "icono_chat"
    if (255.0 * sj <= rx <= 320.0 * sj
            and 130.0 * sj <= ry <= 190.0 * sj):
        return "burbuja_panel_chat"
    return None


def detect_platform(frame, near=None, origin=(0, 0), esc=1.0, full=None):
    """Plataforma amarilla/dorada a la izquierda (Hoops). y=borde superior."""
    h, w = frame.shape[:2]
    W, H = full or (int(w / esc), int(h / esc))
    hsv = cv2.cvtColor(frame, cv2.COLOR_RGB2HSV)
    mask = cv2.inRange(hsv, np.array([15, 110, 120]), np.array([42, 255, 255]))
    _mask_zero(mask, origin, esc, (W, H), x_hi=W * 0.55)
    _s = _escala_juego(W)
    crudos = [c for c in _components(mask, origin, esc)
              if c["area"] >= 120 * _s * _s and c["w"] >= 30 * _s
              and c["w"] > c["h"] * 0.9]
    # La plataforma amarilla queda partida en dos por las piernas del
    # personaje (visto en las capturas reales: izq w=47 + der w=50 a la
    # misma altura, y el corte x<0.42W dejaba cada mitad <60px -> no
    # detectaba). Fusionar componentes alineados en y y cercanos en x.
    fusionados = []
    for c in sorted(crudos, key=lambda c: c["x"]):
        puesto = False
        for f in fusionados:
            if abs(f["y"] - c["y"]) <= 14 * _s and c["x"] - (f["x"] + f["w"]) <= 90 * _s:
                x2 = max(f["x"] + f["w"], c["x"] + c["w"])
                y2 = max(f["y"] + f["h"], c["y"] + c["h"])
                tot = f["area"] + c["area"]
                f["cx"] = (f["cx"] * f["area"] + c["cx"] * c["area"]) / tot
                f["cy"] = (f["cy"] * f["area"] + c["cy"] * c["area"]) / tot
                f["x"], f["y"] = min(f["x"], c["x"]), min(f["y"], c["y"])
                f["w"], f["h"], f["area"] = x2 - f["x"], y2 - f["y"], tot
                puesto = True
                break
        if not puesto:
            fusionados.append(dict(c))
    cands = [c for c in fusionados
             if c["area"] >= 250 * _s * _s and c["w"] >= 55 * _s
             and c["w"] > c["h"]]
    if not cands:
        return None
    if near:
        cands.sort(key=lambda c: abs(c["cy"] - near[1]) + abs(c["cx"] - near[0]) * 0.3)
    else:
        cands.sort(key=lambda c: -c["area"])
    return cands[0]

def detect_rim(frame, near=None, origin=(0, 0), esc=1.0, full=None):
    """Red blanca del aro a la derecha (Hoops): componente blanco mediano."""
    h, w = frame.shape[:2]
    W, H = full or (int(w / esc), int(h / esc))
    hsv = cv2.cvtColor(frame, cv2.COLOR_RGB2HSV)
    mask = cv2.inRange(hsv, np.array([0, 0, 215]), np.array([180, 50, 255]))
    # diag-fa1a: el aro baja hasta casi el borde inferior (red en
    # y=537 de 573) y el corte y_hi=0.95H dejaba solo fragmentos:
    # aro invisible, partida viva dada por perdida. Sin corte
    # inferior; x_hi excluye las letras blancas de EXIT.
    # Aro lateral en extremos (Jose: se mueve lado a lado):
    # el corte viejo x 0.50-0.92W recortaba la red en ambos
    # extremos (centro sesgado, ancho/escala falsos). Se abre
    # a 0.38-0.985W y EXIT se excluye por zona, no por corte.
    _mask_zero(mask, origin, esc, (W, H), x_lo=W * 0.38,
               x_hi=W * 0.985)
    _s = _escala_juego(W)
    _sj_r = min(float(W) / 960.0, float(H) / 573.0)
    _top_r = max(0.0, (float(H) - 573.0 * _sj_r) / 2.0)
    cands = [c for c in _components(mask, origin, esc)
             if c["area"] >= 250 * _s * _s and 25 * _s <= c["w"] <= W * 0.22
             and 25 * _s <= c["h"] <= W * 0.12
             and not (c["cx"] >= W * 0.88
                      and c["cy"] >= _top_r + 500.0 * _sj_r)]
    if not cands:
        return None
    if near:
        cands.sort(key=lambda c: (c["cx"] - near[0]) ** 2 + (c["cy"] - near[1]) ** 2)
    else:
        cands.sort(key=lambda c: -c["area"])
    return cands[0]


def detect_tablero_dardos(frame, origin=(0, 0), esc=1.0, full=None):
    """Tablero de Throwy Darts: pila vertical de segmentos de colores
    pegada al borde derecho (azul/beige/verde/ROJO/verde/beige/azul,
    verificado en la captura real 960x573 de Jose: rojo en (926,324),
    verdes arriba/abajo alineados, beige y azul más afuera). Esa pila
    no existe en el mapa de minería (panel de misiones) ni en canastas.
    Devuelve dict con red/click/bbox o None. Solo geometría+color: el
    movimiento (o su ausencia en la pantalla inicial) lo juzga _aprender."""
    h, w = frame.shape[:2]
    W, H = full or (int(w / esc), int(h / esc))
    hsv = cv2.cvtColor(frame, cv2.COLOR_RGB2HSV)
    rangos = {
        "rojo": [([0, 165, 165], [7, 255, 255]),
                 ([173, 165, 165], [180, 255, 255])],
        "verde": [([50, 140, 90], [85, 255, 255])],
        "beige": [([16, 70, 180], [30, 160, 255])],
        "azul": [([100, 35, 110], [125, 110, 210])],
    }
    comps = {}
    for nombre, pares in rangos.items():
        mask = None
        for lo, hi in pares:
            m = cv2.inRange(hsv, np.array(lo), np.array(hi))
            mask = m if mask is None else cv2.bitwise_or(mask, m)
        _mask_zero(mask, origin, esc, (W, H), x_lo=W * 0.80)
        _sj = _escala_juego(W)
        comps[nombre] = [c for c in _components(mask, origin, esc)
                         if c["area"] >= 60 * _sj * _sj
                         and c["w"] <= W * 0.06
                         and c["h"] >= 14 * _sj]
    for red in sorted(comps["rojo"], key=lambda c: -c["area"]):
        # bandas laterales (video 1054: rojo cx=0.877W) y
        # verticales (960x1040: rojo cy=0.54H): la pila
        # completa manda, no fracciones fijas de ventana.
        if not (red["cx"] >= W * 0.82
                and red["h"] <= W * 0.09):
            continue
        def alineados(nombre):
            return [c for c in comps[nombre]
                    if abs(c["cx"] - red["cx"]) <= max(14.0, W * 0.02)]
        verdes = alineados("verde")
        arriba = [c for c in verdes if c["y"] + c["h"] <= red["y"] + W * 0.03]
        abajo = [c for c in verdes if c["y"] >= red["y"] + red["h"] - W * 0.03]
        if not arriba or not abajo:
            continue
        extras = alineados("beige") + alineados("azul")
        if not extras:
            continue
        pila = [red] + verdes + extras
        cx = float(np.median([c["cx"] for c in pila]))
        return {"red": red, "verdes": verdes, "extras": len(extras),
                "click": [cx, float(red["cy"])],
                "bbox": [min(c["x"] for c in pila), min(c["y"] for c in pila),
                         max(c["x"] + c["w"] for c in pila),
                         max(c["y"] + c["h"] for c in pila)]}
    return None


def detect_texto_inicio(frame, origin=(0, 0), esc=1.0, full=None):
    """Texto blanco «Hit the board to start the game!» centro-arriba de
    la pantalla inicial de dardos (captura real 960x573: ~1250 px
    blancos y 44 componentes-letra en la zona x 25-72%, y 12-23%;
    en minería esa zona da 30 px / 7 comp). El dardo OSCILA también
    en pantalla inicial (ángulo -29..-18° en el log de Jose, impacto
    siempre 150-292 px arriba del rojo): sin este texto el programa
    «aprendía» y pasaba a jugando sin que la partida empezara.
    Devuelve dict con métricas o None."""
    h, w = frame.shape[:2]
    W, H = full or (int(w / esc), int(h / esc))
    ox, oy = origin
    x0 = max(0, int((W * 0.25 - ox) * esc)); x1 = min(w, int((W * 0.72 - ox) * esc))
    y0 = max(0, int((H * 0.03 - oy) * esc)); y1 = min(h, int((H * 0.50 - oy) * esc))
    if x1 - x0 < 40 or y1 - y0 < 10:
        return None
    zona = frame[y0:y1, x0:x1]
    hsv = cv2.cvtColor(zona, cv2.COLOR_RGB2HSV)
    blanco = cv2.inRange(hsv, np.array([0, 0, 215]), np.array([180, 45, 255]))
    # métricas normalizadas a ventana 960x573
    escala_area = (960.0 / max(float(W), 1.0)) ** 2
    px = float((blanco > 0).sum()) / max(esc ** 2, 1e-6) * escala_area
    comps = [c for c in _components(blanco) if c["area"] >= 3]
    # diag-33: el toast «The wind has changed...» dio px=984 y
    # 26 componentes: cualquier texto blanco pasaba por inicio.
    # «Hit the board...» es una fila ancha y centrada de letras;
    # el toast es una fila corta a la derecha (cx~.56, ancho
    # ~.16W). Exigir fila de letras ancha/centrada, no solo px.
    letras = [c for c in comps
              if c["area"] / max(esc ** 2, 1e-6) <= 90
              and c["h"] / max(esc, 1e-6) <= 18]
    filas = []
    for c in sorted(letras, key=lambda c: c["cy"]):
        for fila in filas:
            if abs(fila[0]["cy"] - c["cy"]) <= max(3.0, 6.0 * esc):
                fila.append(c)
                break
        else:
            filas.append([c])
    for fila in filas:
        if len(fila) < 18:
            continue
        x_ini = min(c["x"] for c in fila)
        x_fin = max(c["x"] + c["w"] for c in fila)
        cx_fila = (ox + (x0 + (x_ini + x_fin) / 2.0)
                   / max(esc, 1e-6)) / W
        ancho_fila = (x_fin - x_ini) / max(esc, 1e-6) / W
        if 0.44 <= cx_fila <= 0.56 and ancho_fila >= 0.20:
            return {"px_blancos_norm": round(px),
                    "componentes": len(comps),
                    "fila_cx": round(cx_fila, 3),
                    "fila_ancho": round(ancho_fila, 3),
                    "fila_letras": len(fila)}
    return None


def detect_game_over(frame, origin=(0, 0), esc=1.0, full=None):
    """«Game over! / Exit to claim your points... come back soon!»:
    DOS filas de texto blanco centradas, pegadas (centros a ~0.035H).
    Canastas (diag-0236): filas y 43-53 y 63-74 de 573. Dardos
    (diag-769d, Score 5): filas y 104-114 y 128-139, mas abajo por
    el HUD; la zona vieja (y 8-23%, umbral 800 px) cortaba la
    segunda fila de dardos (762 px) y nunca lo detectaba: la
    pantalla estatica se rechazaba como falso positivo y el flujo
    alternaba buscando_item <-> aprendiendo hasta el loop.
    Las pantallas iniciales tienen UNA fila («Hit the board...» /
    «Make a shot...»): en dardos la otra fila blanca es el HUD
    (Wind), a 0.073H de distancia, no cuenta como par. Exigir el
    par de filas pegadas distingue fin de inicio en ambas."""
    h, w = frame.shape[:2]
    W, H = full or (int(w / esc), int(h / esc))
    ox, oy = origin
    x0 = max(0, int((W * 0.25 - ox) * esc)); x1 = min(w, int((W * 0.72 - ox) * esc))
    y0 = max(0, int((H * 0.03 - oy) * esc)); y1 = min(h, int((H * 0.52 - oy) * esc))
    if x1 - x0 < 40 or y1 - y0 < 10:
        return None
    zona = frame[y0:y1, x0:x1]
    hsv = cv2.cvtColor(zona, cv2.COLOR_RGB2HSV)
    blanco = cv2.inRange(hsv, np.array([0, 0, 200]), np.array([180, 45, 255]))
    escala_area = (960.0 / max(float(W), 1.0)) ** 2
    norm = escala_area / max(esc ** 2, 1e-6)
    # filas de texto: corridas de renglones con blanco, uniendo
    # huecos de 1-2 renglones (descendentes/puntos)
    por_renglon = (blanco > 0).sum(axis=1)
    minimo = max(2.0, 5.0 * esc)
    filas = []
    y = 0
    while y < len(por_renglon):
        if por_renglon[y] < minimo:
            y += 1
            continue
        ini_f = y
        hueco = 0
        while y < len(por_renglon) and hueco <= max(1, int(3 * esc)):
            hueco = hueco + 1 if por_renglon[y] < minimo else 0
            y += 1
        fin_f = y - hueco
        sub = blanco[ini_f:fin_f]
        px = float((sub > 0).sum()) * norm
        alto = (fin_f - ini_f) / max(esc, 1e-6) / (W * 573.0 / 960.0)
        cols = np.where((sub > 0).any(axis=0))[0]
        if len(cols) and px >= 170 and 0.008 <= alto <= 0.05:
            # Geometría del CONTENIDO 960x573 centrado: con
            # bandas laterales W crece y normalizar por W
            # achicaba cy/separación hasta perder el par.
            _sj_go = min(float(W) / 960.0, float(H) / 573.0)
            _cw_go, _ch_go = 960.0 * _sj_go, 573.0 * _sj_go
            _left_go = (float(W) - _cw_go) / 2.0
            _top_go = (float(H) - _ch_go) / 2.0
            cx = ((ox + (x0 + (cols[0] + cols[-1]) / 2.0)
                   / max(esc, 1e-6)) - _left_go) / _cw_go
            ancho = ((cols[-1] - cols[0])
                     / max(esc, 1e-6)) / _cw_go
            # diag-33 (2026-12-18): el aviso «The wind has
            # changed...» + personaje dieron filas cy .888/.927
            # cx .415/.397 y se salió de dardos con 3 vidas y
            # Score 25. Game over real en capturas previas:
            # cx ~0.50 y cy <=0.64 (con bandas negras). Fuera
            # de eso no es fin de partida, es texto del juego.
            cy_norm = ((oy + (y0 + (ini_f + fin_f) / 2.0)
                        / max(esc, 1e-6)) - _top_go) / _ch_go
            if 0.44 <= cx <= 0.56 and ancho <= 0.40 \
                    and cy_norm <= 0.70:
                filas.append({
                    "cy": round(cy_norm, 3),
                    "px": round(px), "cx": round(cx, 3),
                    "ancho": round(ancho, 3)})
    for a, b in zip(filas, filas[1:]):
        # Separación real del par ~0.035-0.042 del contenido;
        # se abre a 0.018-0.065 (escalas distintas) pero la
        # segunda fila («Exit to claim your points...») es
        # mucho más ancha que «Game over!»: un aviso de dos
        # líneas parecidas no es fin de partida.
        if (0.018 <= b["cy"] - a["cy"] <= 0.065
                and b.get("ancho", 0) >= 0.16
                and b.get("ancho", 0) >= a.get("ancho", 0) * 1.25):
            return {"px_blancos_norm": a["px"] + b["px"],
                    "componentes": len(filas), "filas": [a, b]}
    return None

def detect_dialogo_si_no(frame):
    """Diálogo «Wanna shoot some hoops?» (foto real de Jose 2026-12-17
    02:18, ventana 960x573): caja negra con texto blanco arriba y dos
    opciones de TEXTO, verde brillante a la izquierda («You know it!»,
    x~55-215, y~340-372) y roja a la derecha («Nahhh...», x~295-395,
    misma fila). No es un botón verde lleno: el detector viejo pedía
    un componente verde de >=1500 px y >=28 de alto, que el texto no
    cumple, y por eso nunca clicaba. Se busca el par verde+rojo en la
    misma fila dentro de una caja oscura; devuelve el centro de la
    opción verde (la afirmativa) o None."""
    H, W = frame.shape[:2]
    if W < 200 or H < 150:
        return None
    hsv = cv2.cvtColor(frame, cv2.COLOR_RGB2HSV)
    verde = cv2.inRange(hsv, np.array([32, 90, 80]), np.array([88, 255, 255]))
    rojo = cv2.bitwise_or(
        cv2.inRange(hsv, np.array([0, 90, 80]), np.array([12, 255, 255])),
        cv2.inRange(hsv, np.array([168, 90, 80]), np.array([180, 255, 255])))
    # cerrar horizontal para unir las letras de cada opción en un bloque
    kx = max(5, int(W * 0.018))
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (kx, 3))
    verde_c = cv2.morphologyEx(verde, cv2.MORPH_CLOSE, kernel)
    rojo_c = cv2.morphologyEx(rojo, cv2.MORPH_CLOSE, kernel)

    def _bloques(mask_c, mask):
        out = []
        for c in _components(mask_c):
            if not (W * 0.05 <= c["w"] <= W * 0.45):
                continue
            if not (W * 0.012 <= c["h"] <= W * 0.09):
                continue
            x0, y0 = max(0, c["x"]), max(0, c["y"])
            x1, y1 = min(W, c["x"] + c["w"]), min(H, c["y"] + c["h"])
            px = int((mask[y0:y1, x0:x1] > 0).sum())
            if px >= max(120.0, W * W * 0.00021):
                out.append({**c, "px": px})
        return out

    verdes = _bloques(verde_c, verde)
    rojos = _bloques(rojo_c, rojo)
    gris = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)
    mejor = None
    for v in verdes:
        for r in rojos:
            if v["cx"] >= r["cx"]:
                continue
            # diag-a156: en el mapa de minería el aura/nombre
            # verde del personaje (x=0,w=128,y=283,h=19) y la
            # barra de HP roja (x=115,w=429,y=240,h=53) pasaban
            # como diálogo y clicaba al personaje en loop. El
            # diálogo real: dos textos en la MISMA fila, alturas
            # parecidas, sin solaparse y sin tocar el borde.
            if v["x"] < W * 0.02 or r["w"] > W * 0.30:
                continue
            if r["x"] < v["x"] + v["w"] + W * 0.02:
                continue
            if abs(v["y"] - r["y"]) > max(6.0, H * 0.02):
                continue
            if max(v["h"], r["h"]) > 1.7 * min(v["h"], r["h"]):
                continue
            if abs(v["cy"] - r["cy"]) > max(18.0, H * 0.045):
                continue
            if not (W * 0.06 <= r["cx"] - v["cx"] <= W * 0.60):
                continue
            # caja oscura alrededor del par (el diálogo es negro)
            x0 = max(0, int(min(v["x"], r["x"]) - W * 0.03))
            x1 = min(W, int(max(v["x"] + v["w"], r["x"] + r["w"]) + W * 0.03))
            y0 = max(0, int(min(v["y"], r["y"]) - H * 0.16))
            y1 = min(H, int(max(v["y"] + v["h"], r["y"] + r["h"]) + H * 0.03))
            caja = gris[y0:y1, x0:x1]
            if caja.size == 0 or float((caja < 60).mean()) < 0.45:
                continue
            puntaje = v["px"] + r["px"]
            if mejor is None or puntaje > mejor[0]:
                mejor = (puntaje, v, r)
    if mejor is None:
        return None
    _, v, r = mejor
    return {"x": float(v["cx"]), "y": float(v["cy"]),
            "verde": [int(v["x"]), int(v["y"]), int(v["w"]), int(v["h"])],
            "rojo": [int(r["x"]), int(r["y"]), int(r["w"]), int(r["h"])],
            "px_verde": v["px"], "px_rojo": r["px"]}



# ---------- administrador: NUNCA se pide (Jose 2026-12-17) ----------
# Nada de UAC: el programa no se eleva en ningun caso. Captura,
# clics, teclas, OCR y la sonda de solo lectura funcionan sin
# admin; si el juego corre elevado y Windows bloquea los
# clics/teclas o partes de la sonda, se sigue sin elevar y el
# motivo queda en Errores y en el diagnostico.
def _es_admin():
    """True/False si este programa corre como administrador; None si
    no se pudo saber (no Windows o error)."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return None

def _proceso_elevado(pid):
    """(elevado, error): True/False si el proceso corre elevado
    (token con elevación), None si no se pudo saber. Solo lectura:
    OpenProcess con QUERY_LIMITED + GetTokenInformation."""
    if os.name != "nt":
        return None, "no es Windows"
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32
        adv = ctypes.windll.advapi32
        h = k32.OpenProcess(0x1000, False, int(pid))  # QUERY_LIMITED
        if not h:
            return None, f"OpenProcess error {k32.GetLastError()}"
        try:
            tok = wintypes.HANDLE()
            if not adv.OpenProcessToken(h, 0x0008, ctypes.byref(tok)):
                return None, f"OpenProcessToken error {k32.GetLastError()}"
            try:
                elev = wintypes.DWORD(0)
                ret = wintypes.DWORD(0)
                # TokenElevation = 20
                if not adv.GetTokenInformation(tok, 20, ctypes.byref(elev),
                                               ctypes.sizeof(elev),
                                               ctypes.byref(ret)):
                    return None, f"GetTokenInformation error {k32.GetLastError()}"
                return bool(elev.value), None
            finally:
                k32.CloseHandle(tok)
        finally:
            k32.CloseHandle(h)
    except Exception as e:
        return None, str(e)[:200]

def _decision_admin(es_admin, juego_elevado, ya_pedido=False,
                    clics_no_llegan=False, sonda_bloqueada=False):
    """Decision pura: NUNCA pedir administrador (Jose
    2026-12-17). Solo se anota el motivo del posible bloqueo por
    permisos para Errores/diagnostico; la accion siempre es
    seguir sin elevar."""
    bloqueos = []
    if es_admin is False and juego_elevado:
        bloqueos.append("juego_elevado")
    if es_admin is False and clics_no_llegan:
        bloqueos.append("clics_no_llegan")
    if es_admin is False and sonda_bloqueada:
        bloqueos.append("sonda_bloqueada")
    return {"accion": "ninguna",
            "razon": "nunca_pedir_admin",
            "bloqueos_por_permisos": bloqueos}

def _info_admin(procesos_juego):
    """Estado admin programa/juego para el diagnóstico. La sonda de
    solo lectura no necesita admin; si alguna parte falló por
    permisos queda anotada en partes_con_error en vez de pedir UAC."""
    detalle = []
    errores = []
    for pr in procesos_juego or []:
        detalle.append({"pid": pr.get("pid"), "nombre": pr.get("nombre"),
                        "elevado": pr.get("elevado")})
        if pr.get("elevado_error"):
            errores.append({"parte": "elevacion_proceso_juego",
                            "pid": pr.get("pid"),
                            "error": pr["elevado_error"]})
        if pr.get("linea_comandos_error"):
            errores.append({"parte": "linea_comandos_juego",
                            "pid": pr.get("pid"),
                            "error": pr["linea_comandos_error"]})
    elevados = [d["elevado"] for d in detalle]
    if any(e is True for e in elevados):
        juego_elevado = True
    elif elevados and all(e is False for e in elevados):
        juego_elevado = False
    else:
        juego_elevado = None
    es_admin = _es_admin()
    return {"programa_admin": es_admin,
            "nunca_pedir_admin": True,
            "juego_elevado": juego_elevado,
            "procesos_juego": detalle,
            "decision": _decision_admin(es_admin, juego_elevado),
            "sonda_sin_admin": ("la sonda de solo lectura (procesos, "
                                "linea de comandos, puertos, asar y "
                                "claves de AppData del propio usuario) "
                                "funciona sin administrador"),
            "partes_con_error": errores}

# ---------- sonda de datos del juego (SOLO LECTURA, no modifica nada) ----------
def _procesos():
    """Lista procesos (pid, nombre, ruta si se puede). Windows y Linux."""
    out = []
    if os.name == "nt":
        try:
            r = subprocess.run(["tasklist", "/fo", "csv", "/nh"],
                               capture_output=True, text=True, timeout=15,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            import csv, io
            for fila in csv.reader(io.StringIO(r.stdout)):
                if len(fila) >= 2:
                    out.append({"pid": fila[1], "nombre": fila[0], "ruta": None})
        except Exception:
            pass
        # ruta del ejecutable vía ctypes para los que parezcan el juego
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.windll.kernel32
            for pr in out:
                if any(k in pr["nombre"].lower() for k in ("idleon", "legends")):
                    h = k32.OpenProcess(0x1000, False, int(pr["pid"]))
                    if h:
                        buf = ctypes.create_unicode_buffer(1024)
                        size = wintypes.DWORD(1024)
                        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                            pr["ruta"] = buf.value
                        k32.CloseHandle(h)
        except Exception:
            pass
        for pr in out:
            if any(k in pr["nombre"].lower() for k in ("idleon", "legends")):
                pr["elevado"], pr["elevado_error"] = _proceso_elevado(pr["pid"])
    else:
        try:
            for pid in os.listdir("/proc"):
                if not pid.isdigit():
                    continue
                try:
                    nombre = open(f"/proc/{pid}/comm").read().strip()
                    ruta = os.readlink(f"/proc/{pid}/exe")
                except Exception:
                    continue
                out.append({"pid": pid, "nombre": nombre, "ruta": ruta})
        except Exception:
            pass
    _linea_comandos_juego(out)
    return out

def _sanear_linea_comandos(cmd):
    """Línea de comandos saneada COMPLETA: solo ejecutable (nombre)
    y opciones de depuración seguras (con puerto numérico). Todo
    valor de argumento, URL, ticket o ruta se redacta."""
    import re as _re
    if not cmd:
        return None
    texto = str(cmd)
    seguras = []
    for op in ("--remote-debugging-port", "--inspect", "--inspect-brk"):
        m = _re.search(_re.escape(op) + r"[= ](\d{2,5})\b", texto)
        if m:
            seguras.append("%s=%s" % (op, m.group(1)))
    for op in ("--remote-debugging-pipe", "--devtools",
               "--enable-logging", "--disable-gpu"):
        if op in texto.lower():
            seguras.append(op)
    exe = _re.search(r"([A-Za-z0-9_.-]+\.exe)", texto, _re.I)
    base = exe.group(1) if exe else "proceso"
    n_args = max(0, len(texto.split()) - 1)
    return base + (" " + " ".join(seguras) if seguras else "") + \
        " [otros %d argumentos redactados]" % max(0, n_args - len(seguras))

def _opciones_depuracion(cmd):
    if not cmd:
        return []
    bajo = str(cmd).lower()
    return [op for op in ("--remote-debugging-port", "--remote-debugging-pipe",
                          "--inspect", "--inspect-brk", "--devtools")
            if op in bajo]

def _linea_comandos_juego(procesos):
    """Añade linea_comandos/opciones_depuracion a los procesos del
    juego (solo esos). Windows: CIM vía PowerShell; Linux: /proc.
    Solo lectura; si falla, lo anota y sigue."""
    juego = [pr for pr in procesos
             if any(k in (pr.get("nombre") or "").lower()
                    for k in ("idleon", "legends"))]
    if not juego:
        return
    if os.name == "nt":
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                 "Get-CimInstance Win32_Process | Where-Object "
                 "{$_.Name -match 'Idleon|Legends'} | "
                 "Select-Object ProcessId,CommandLine | "
                 "ConvertTo-Json -Compress"],
                capture_output=True, text=True, timeout=20,
                creationflags=getattr(subprocess,
                                      "CREATE_NO_WINDOW", 0))
            datos = json.loads(r.stdout) if r.stdout.strip() else []
            if isinstance(datos, dict):
                datos = [datos]
            por_pid = {str(d.get("ProcessId")): d.get("CommandLine")
                       for d in datos if isinstance(d, dict)}
            for pr in juego:
                cmd = _sanear_linea_comandos(por_pid.get(str(pr["pid"])))
                pr["linea_comandos"] = cmd
                pr["opciones_depuracion"] = _opciones_depuracion(cmd)
        except Exception as e:
            for pr in juego:
                pr["linea_comandos_error"] = str(e)[:200]
    else:
        for pr in juego:
            try:
                crudo = open(f"/proc/{pr['pid']}/cmdline", "rb").read()
                cmd = _sanear_linea_comandos(
                    crudo.replace(b"\x00", b" ").decode("utf-8", "ignore").strip())
            except Exception:
                cmd = None
            pr["linea_comandos"] = cmd
            pr["opciones_depuracion"] = _opciones_depuracion(cmd)

def _ventanas_juego():
    """Ventanas visibles con IdleOn en el título + cuál tiene el foco (Windows)."""
    res = {"ventanas": [], "foco_titulo": None, "es_admin": None}
    if os.name != "nt":
        return res
    try:
        import ctypes
        from ctypes import wintypes
        u32 = ctypes.windll.user32
        res["es_admin"] = _es_admin()
        fg = u32.GetForegroundWindow()
        buf = ctypes.create_unicode_buffer(512)
        if fg and u32.GetWindowTextW(fg, buf, 512):
            res["foco_titulo"] = buf.value
        encontradas = []
        def cb(hwnd, _):
            if not u32.IsWindowVisible(hwnd):
                return True
            b = ctypes.create_unicode_buffer(512)
            if u32.GetWindowTextW(hwnd, b, 512) and "legends" in b.value.lower() and "idleon" in b.value.lower():
                rect = wintypes.RECT()
                u32.GetWindowRect(hwnd, ctypes.byref(rect))
                encontradas.append({"titulo": b.value, "hwnd": int(hwnd),
                                    "rect": [rect.left, rect.top, rect.right, rect.bottom],
                                    "enfocada": int(hwnd) == int(fg)})
            return True
        CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        u32.EnumWindows(CB(cb), 0)
        res["ventanas"] = encontradas
    except Exception:
        pass
    return res

def _clasificar_carpeta(carpeta):
    """Inventario de archivos + tipo de tecnología probable. Solo nombres/tamaños."""
    info = {"carpeta": carpeta, "archivos": [], "tecnologia_probable": "desconocida"}
    try:
        nombres = sorted(os.listdir(carpeta))[:120]
    except Exception as e:
        info["error"] = str(e); return info
    for n in nombres:
        ruta = os.path.join(carpeta, n)
        try:
            info["archivos"].append({"nombre": n,
                "bytes": os.path.getsize(ruta) if os.path.isfile(ruta) else None,
                "es_carpeta": os.path.isdir(ruta)})
        except Exception:
            info["archivos"].append({"nombre": n})
    # contenido de resources/ (un nivel): saber si hay app.asar. Solo lectura.
    carpeta_res = os.path.join(carpeta, "resources")
    if os.path.isdir(carpeta_res):
        res = []
        try:
            for n in sorted(os.listdir(carpeta_res))[:80]:
                ruta = os.path.join(carpeta_res, n)
                try:
                    res.append({"nombre": n,
                                "bytes": os.path.getsize(ruta) if os.path.isfile(ruta) else None,
                                "es_carpeta": os.path.isdir(ruta)})
                except Exception:
                    res.append({"nombre": n})
        except Exception as e:
            info["resources_error"] = str(e)
        info["resources"] = res
        info["hay_app_asar"] = os.path.isfile(os.path.join(carpeta_res, "app.asar"))
        if info["hay_app_asar"]:
            info["app_asar"] = _inventario_asar(
                os.path.join(carpeta_res, "app.asar"))
    bajos = [n.lower() for n in nombres]
    if any(n == "unityplayer.dll" or n.endswith("_data") for n in bajos):
        info["tecnologia_probable"] = "Unity"
    elif os.path.isdir(os.path.join(carpeta, "resources")) and (
            "electron" in " ".join(bajos) or
            os.path.exists(os.path.join(carpeta, "resources", "app.asar")) or
            os.path.isdir(os.path.join(carpeta, "resources", "app"))):
        info["tecnologia_probable"] = "Electron"
    elif any(n in ("package.nw", "nw.dll", "nw.pak") for n in bajos):
        info["tecnologia_probable"] = "NW.js"
    elif any(n.endswith(".pak") for n in bajos):
        info["tecnologia_probable"] = "con .pak (Chromium/Electron/UE?)"
    return info

def _inventario_asar(ruta):
    """Nombres/tamaños internos de un app.asar parseando SOLO su header
    JSON (formato Chromium Pickle). No extrae ni modifica nada: sirve
    para decidir la vía de datos (qué JS trae el juego). Si el parseo
    falla, lo anota y sigue."""
    info = {"ruta": ruta}
    try:
        info["bytes"] = os.path.getsize(ruta)
        with open(ruta, "rb") as f:
            cab = f.read(262144)
        # header: u32 pickle_size, u32 header_size, u32 json_size, JSON...
        arbol = None
        if len(cab) >= 16:
            json_size = struct.unpack_from("<I", cab, 8)[0]
            if 0 < json_size <= len(cab) - 16:
                try:
                    arbol = json.loads(cab[16:16 + json_size].decode("utf-8"))
                except Exception:
                    arbol = None
        if arbol is None:  # respaldo: buscar el JSON del header
            i = cab.find(b'{"files"')
            if i >= 0:
                arbol, _ = json.JSONDecoder().raw_decode(
                    cab[i:].decode("utf-8", "ignore"))
        if not isinstance(arbol, dict) or "files" not in arbol:
            info["error"] = "header asar no reconocido"
            return info
        archivos = []
        def caminar(nodo, prefijo):
            for nombre, datos in (nodo.get("files") or {}).items():
                ruta_int = prefijo + nombre
                if isinstance(datos, dict) and "files" in datos:
                    caminar(datos, ruta_int + "/")
                elif isinstance(datos, dict):
                    try:
                        off = int(datos.get("offset"))
                    except (TypeError, ValueError):
                        off = None
                    archivos.append({"ruta": ruta_int,
                                     "bytes": datos.get("size"),
                                     "unpacked": bool(datos.get("unpacked")),
                                     "_offset": off})
        caminar(arbol, "")
        info["total_archivos"] = len(archivos)
        info["nivel_superior"] = sorted((arbol.get("files") or {}).keys())[:60]
        info["mas_grandes"] = sorted(
            archivos, key=lambda a: -(a["bytes"] or 0))[:30]
        claves = ("main", "index", "game", "app", "bundle", "idleon")
        info["rutas_clave"] = [a for a in archivos
                               if any(k in a["ruta"].lower() for k in claves)][:60]
        # base de datos del asar: 8 bytes de pickle + header_size
        header_size = struct.unpack_from("<I", cab, 4)[0] if len(cab) >= 8 else 0
        info["busqueda_minijuegos"] = _buscar_en_asar(
            ruta, archivos, 8 + header_size)
        info["config_electron"] = _config_electron(
            ruta, archivos, 8 + header_size)
        for a in archivos:
            a.pop("_offset", None)
        exts = {}
        for a in archivos:
            ext = os.path.splitext(a["ruta"])[1].lower() or "(sin ext)"
            exts[ext] = exts.get(ext, 0) + 1
        info["extensiones"] = dict(sorted(exts.items(),
                                          key=lambda kv: -kv[1])[:25])
    except Exception as e:
        info["error"] = str(e)
    return info

# Términos para decidir la vía de datos directos: minijuegos + cómo
# está armado Electron (¿depuración remota? ¿nodeIntegration?).
TERMINOS_ASAR = ("wanna shoot", "you know it", "hit the board",
                 "make a shot", "you have to wait another",
                 "seconds to play", "lives left", "current reward",
                 "throwy", "swishy", "minigame", "darts", "hoops",
                 "basketball", "cooldown", "minigameplays",
                 "minigamehiscores", "daily_minigame_plays",
                 "basketball1", "dartplat", "hoopsbg",
                 "remote-debugging",
                 "webpreferences", "nodeintegration", "contextisolation",
                 "contextbridge", "exposeinmainworld", "devtools",
                 "isdevelopment", "localstorage", "indexeddb",
                 "setitem", "getitem", "savegame", "cloudsave",
                 "preload")
# Términos con contexto ancho: son los que deciden la vía de datos.
TERMINOS_CLAVE_ASAR = ("wanna shoot", "you know it", "hit the board",
                       "make a shot", "you have to wait another",
                       "seconds to play", "lives left",
                       "minigameplays", "minigamehiscores",
                       "daily_minigame_plays",
                       "remote-debugging", "contextbridge",
                       "exposeinmainworld", "devtools")
ASAR_BUSQUEDA_MAX_BYTES = 34 * 1024 * 1024   # N.js solo ya pesa ~26 MB
ASAR_BUSQUEDA_MAX_S = 25.0

def _buscar_en_asar(ruta, archivos, base_datos):
    """Busca términos de minijuegos/Electron en los JS principales
    DENTRO del app.asar, en solo lectura y sin extraer nada a disco:
    se lee cada archivo por su offset en trozos de 1 MB con solape.
    Reporta conteos por término/archivo y fragmentos cortos de
    contexto, para decidir si se pueden leer variables del juego
    (ángulo/cooldown exactos) por depuración remota o estado guardado.
    Límites duros de bytes leídos y de tiempo; si se alcanzan, se
    anota y se corta (el bundle es minificado y enorme)."""
    def prioridad(a):
        r = a["ruta"].lower()
        if r.startswith("node_modules/"): return 9  # ruido, no es el juego
        if r == "package.json": return 0
        if r.startswith("src/main/"): return 1
        if r.endswith("static/game/n.js"): return 2
        if r.endswith("bundle.js"): return 3
        if r.endswith((".js", ".html")): return 4
        return 9
    cands = [a for a in archivos
             if not a.get("unpacked") and a.get("_offset") is not None
             and (a.get("bytes") or 0) > 0 and prioridad(a) < 9]
    cands.sort(key=lambda a: (prioridad(a), -(a.get("bytes") or 0)))
    terminos = [t.encode() for t in TERMINOS_ASAR]
    conteos, fragmentos = {}, []
    # Nombres internos (variables/atributos) cerca de los diálogos de
    # minijuego: es la evidencia que permitiría buscar el cooldown/
    # puntos/vidas por su nombre si algún día hay depuración remota.
    import re as _re
    patron_id = _re.compile(rb"[A-Za-z_$][A-Za-z0-9_$]{2,48}")
    interes_id = ("dart", "hoop", "minigame", "cooldown", "basket",
                  "score", "lives", "reward", "save", "cloud",
                  "localstorage", "indexeddb", "setitem", "getitem")
    identificadores, ventanas_id = {}, 0
    leidos, limite, t0 = 0, None, time.time()
    revisados = []
    try:
        f = open(ruta, "rb")
    except Exception as e:
        return {"error": str(e)}
    with f:
        for a in cands:
            if leidos >= ASAR_BUSQUEDA_MAX_BYTES:
                limite = f"tope de {ASAR_BUSQUEDA_MAX_BYTES // 1048576} MB leídos"
                break
            if time.time() - t0 > ASAR_BUSQUEDA_MAX_S:
                limite = f"tope de {ASAR_BUSQUEDA_MAX_S:.0f} s de búsqueda"
                break
            tam = min(a["bytes"], ASAR_BUSQUEDA_MAX_BYTES - leidos)
            revisados.append({"ruta": a["ruta"], "bytes": a["bytes"],
                              "bytes_leidos": tam})
            try:
                f.seek(base_datos + a["_offset"])
            except Exception:
                continue
            resto, pos = b"", 0
            while pos < tam:
                trozo = f.read(min(1048576, tam - pos))
                if not trozo:
                    break
                datos = resto + trozo
                bajo = datos.lower()
                base_pos = pos - len(resto)
                for term_b, term in zip(terminos, TERMINOS_ASAR):
                    i = bajo.find(term_b)
                    while i >= 0:
                        if base_pos + i + len(term_b) <= pos:
                            # ya contado en el trozo anterior (solape)
                            i = bajo.find(term_b, i + 1)
                            continue
                        clave = f"{term} en {a['ruta']}"
                        conteos[clave] = conteos.get(clave, 0) + 1
                        ya = sum(1 for fr in fragmentos
                                 if fr["termino"] == term)
                        tope = 8 if term in TERMINOS_CLAVE_ASAR else 3
                        if ya < tope and len(fragmentos) < 90:
                            ancho = 550 if term in TERMINOS_CLAVE_ASAR else 100
                            ini = max(0, i - ancho)
                            ctx = datos[ini:i + len(term_b) + ancho]
                            ctx = "".join(chr(c) if 32 <= c < 127 else " "
                                          for c in ctx)
                            fragmentos.append({
                                "termino": term, "archivo": a["ruta"],
                                "offset_en_archivo": base_pos + i,
                                "contexto": " ".join(ctx.split())[:1150]})
                            if term in TERMINOS_CLAVE_ASAR and ventanas_id < 60:
                                ventanas_id += 1
                                ini2 = max(0, i - 2500)
                                ventana = datos[ini2:i + len(term_b) + 2500]
                                for mm in patron_id.finditer(ventana):
                                    nombre = mm.group(0).decode("ascii", "ignore")
                                    if any(k in nombre.lower() for k in interes_id):
                                        identificadores[nombre] = \
                                            identificadores.get(nombre, 0) + 1
                        i = bajo.find(term_b, i + len(term_b))
                resto = datos[-256:]
                pos += len(trozo); leidos += len(trozo)
                if time.time() - t0 > ASAR_BUSQUEDA_MAX_S:
                    limite = f"tope de {ASAR_BUSQUEDA_MAX_S:.0f} s de búsqueda"
                    break
    return {"terminos": list(TERMINOS_ASAR),
            "archivos_revisados": revisados,
            "bytes_leidos": leidos,
            "segundos": round(time.time() - t0, 1),
            "limite_alcanzado": limite,
            "conteos": dict(sorted(conteos.items(), key=lambda kv: -kv[1])[:80]),
            "fragmentos": fragmentos,
            "identificadores_cercanos": [
                {"nombre": n, "veces_cerca": v} for n, v in
                sorted(identificadores.items(), key=lambda kv: -kv[1])[:80]],
            "ventanas_identificadores": ventanas_id,
            "nota": "solo lectura dentro del asar, sin extraer ni "
                    "modificar; sirve para decidir depuración remota "
                    "de Electron o estado guardado"}

def _carpetas_datos():
    """Carpetas AppData relacionadas + archivos recientes. Solo inventario."""
    raices = []
    for var in ("APPDATA", "LOCALAPPDATA"):
        if os.environ.get(var):
            raices.append(os.environ[var])
            raices.append(os.path.join(os.path.dirname(os.environ[var]), "LocalLow"))
    if not raices:
        raices = [os.path.expanduser("~/.config"), os.path.expanduser("~/.local/share")]
    hallazgos = []
    ahora = time.time()
    for raiz in dict.fromkeys(raices):
        try:
            entradas = os.listdir(raiz)
        except Exception:
            continue
        for n in entradas:
            if not any(k in n.lower() for k in ("idleon", "legends", "steam")):
                continue
            carpeta = os.path.join(raiz, n)
            recientes = []
            try:
                for dirpath, dirnames, filenames in os.walk(carpeta):
                    dirnames[:] = dirnames[:20]
                    if dirpath.count(os.sep) - carpeta.count(os.sep) > 2:
                        dirnames[:] = []
                    for fn in filenames[:200]:
                        r = os.path.join(dirpath, fn)
                        try:
                            st = os.stat(r)
                        except Exception:
                            continue
                        if ahora - st.st_mtime < 7 * 86400:
                            recientes.append({"ruta": os.path.relpath(r, carpeta),
                                              "bytes": st.st_size,
                                              "modificado_hace_h": round((ahora - st.st_mtime) / 3600, 1)})
                    if len(recientes) > 60:
                        break
            except Exception:
                pass
            hallazgos.append({"carpeta": carpeta,
                              "recientes": sorted(recientes, key=lambda x: x["modificado_hace_h"])[:40]})
    return hallazgos

def _verificar_cdp(puerto):
    """True solo si /json/version responde como CDP/Chromium."""
    try:
        import urllib.request as _u
        req = _u.Request("http://127.0.0.1:%d/json/version" % puerto)
        with _u.urlopen(req, timeout=0.6) as r:
            datos = json.loads(r.read(8192))
        return bool(datos.get("webSocketDebuggerUrl")
                    or datos.get("Browser"))
    except Exception:
        return False


# ---------- lectura CDP de SOLO LECTURA (permiso de Jose 2026-12-17) ----------
# Jose autorizó relanzar IdleOn UNA vez con depuración remota
# (--remote-debugging-port=9222 en opciones de lanzamiento de
# Steam, lo hace él a mano) para leer datos directos. Reglas:
# el programa NUNCA cierra ni reabre el juego solo (Jose,
# 2026-12-17), nunca escribe en el juego: la única expresión que
# se evalúa es fija, sin asignaciones y sin llamar funciones del
# juego; solo lee nombres/tipos de globales que parezcan de
# minijuego/cooldown, valores primitivos cortos de esas globales,
# nombres de claves de localStorage que parezcan de minijuego con
# el largo de su valor (nunca el valor: puede ser el guardado),
# título, tamaño de ventana y canvas. Si el puerto no abre o no
# expone nada útil, se sigue jugando por pantalla igual que antes.
_CDP_EXPR_LECTURA = (
    "(()=>{const re=/minigame|dart|hoop|basketball|cooldown|mining|chopping|woodcutting|ore|log|skill|exp/i;"
    "const g={};let _n=0;"
    "for(const k of Object.keys(window).slice(0,3000)){"
    "if(_n>=40)break;"
    "if(!re.test(k))continue;let v;try{v=window[k]}catch(e){continue}"
    "_n++;"
    "const t=typeof v;"
    "g[k]=(t==='number'||t==='boolean')?v:"
    "(t==='string'&&v.length<=80)?v:t;}"
    "const ls={};try{for(let i=0;i<Math.min(localStorage.length,500);i++){"
    "const k=localStorage.key(i);if(k&&re.test(k))"
    "ls[k]=(localStorage.getItem(k)||'').length;}}catch(e){}"
    "const cv=[...document.querySelectorAll('canvas')]"
    ".map(c=>[c.width,c.height]);"
    "return{title:document.title,"
    "href:location.protocol+'//'+location.host+location.pathname,"
    "inner:[window.innerWidth,window.innerHeight],canvas:cv,"
    "globales_minijuego:g,localstorage_minijuego_largos:ls};})()")


def _ws_evaluar_cdp(ws_url, expresion, timeout=4.0):
    """Runtime.evaluate por websocket con cliente mínimo stdlib.
    Solo para la expresión fija de lectura de arriba."""
    import base64 as _b64
    import hashlib as _hl
    m = re.match(r"ws://([^/:]+):(\d+)(/.*)?$", ws_url or "")
    if not m:
        raise ValueError("webSocketDebuggerUrl no local: %r" % ws_url)
    host, puerto, ruta = m.group(1), int(m.group(2)), m.group(3) or "/"
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("CDP no local, no se toca: %s" % host)
    sk = socket.create_connection((host, puerto), timeout=timeout)
    try:
        sk.settimeout(timeout)
        clave = _b64.b64encode(os.urandom(16)).decode()
        sk.sendall((
            "GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\n"
            "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
            % (ruta, host, puerto, clave)).encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            trozo = sk.recv(4096)
            if not trozo:
                raise ConnectionError("CDP cerró en el handshake")
            buf += trozo
            if len(buf) > 65536:
                raise ConnectionError("handshake CDP demasiado grande")
        cab, buf = buf.split(b"\r\n\r\n", 1)
        if b" 101" not in cab.split(b"\r\n")[0]:
            raise ConnectionError("handshake CDP rechazado: %s"
                                  % cab.split(b"\r\n")[0][:120])
        esperado = _b64.b64encode(_hl.sha1(
            (clave + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11")
            .encode()).digest()).decode()
        if esperado.encode() not in cab:
            raise ConnectionError("Sec-WebSocket-Accept no cuadra")

        def _enviar(opcode, datos):
            mascara = os.urandom(4)
            n = len(datos)
            if n < 126:
                cab2 = bytes([0x80 | opcode, 0x80 | n])
            elif n < 65536:
                cab2 = bytes([0x80 | opcode, 0x80 | 126]) \
                    + struct.pack(">H", n)
            else:
                cab2 = bytes([0x80 | opcode, 0x80 | 127]) \
                    + struct.pack(">Q", n)
            sk.sendall(cab2 + mascara + bytes(
                b ^ mascara[i % 4] for i, b in enumerate(datos)))

        def _recibir_exacto(n):
            nonlocal buf
            while len(buf) < n:
                trozo = sk.recv(65536)
                if not trozo:
                    raise ConnectionError("CDP cerró la conexión")
                buf += trozo
            salida, buf = buf[:n], buf[n:]
            return salida

        peticion = json.dumps({
            "id": 1, "method": "Runtime.evaluate",
            "params": {"expression": expresion,
                       "returnByValue": True}}).encode()
        _enviar(1, peticion)
        mensaje = b""
        limite = time.time() + timeout
        while time.time() < limite:
            b0, b1 = _recibir_exacto(2)
            fin, opcode = b0 & 0x80, b0 & 0x0F
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", _recibir_exacto(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", _recibir_exacto(8))[0]
            if n > 1048576:
                raise ConnectionError("respuesta CDP demasiado grande")
            mascara = _recibir_exacto(4) if b1 & 0x80 else None
            datos = _recibir_exacto(n) if n else b""
            if mascara:
                datos = bytes(b ^ mascara[i % 4]
                              for i, b in enumerate(datos))
            if opcode == 9:      # ping -> pong, sin tocar el juego
                _enviar(10, datos)
                continue
            if opcode == 8:
                raise ConnectionError("CDP cerró con close frame")
            mensaje += datos
            if len(mensaje) > 1048576:
                raise ConnectionError(
                    "mensaje CDP fragmentado demasiado grande")
            if not fin:
                continue
            try:
                resp = json.loads(mensaje.decode("utf-8", "ignore"))
            except Exception:
                mensaje = b""
                continue
            mensaje = b""
            if resp.get("id") != 1:
                continue    # evento CDP ajeno: se ignora
            if resp.get("error"):
                raise ConnectionError("CDP error: %s" % resp["error"])
            resultado = (resp.get("result") or {}).get("result") or {}
            if (resp.get("result") or {}).get("exceptionDetails"):
                raise ConnectionError(
                    "la expresión de lectura falló en la página")
            return resultado.get("value")
        raise TimeoutError("CDP no respondió en %.0f s" % timeout)
    finally:
        try:
            sk.close()
        except Exception:
            pass


def leer_cdp_solo_lectura(puertos):
    """Lee estado por CDP si Jose relanzó el juego con depuración.
    Solo lectura (ver _CDP_EXPR_LECTURA); cualquier fallo queda
    anotado y la vía por pantalla sigue igual."""
    puertos = list(puertos or [])[:8]
    salida = {"puertos": puertos, "paginas": [],
              "errores": [], "nota": "solo lectura; el programa no "
              "cierra ni reabre el juego, Jose lo relanza a mano "
              "una vez con --remote-debugging-port=9222 en Steam"}
    _deadline_cdp = time.time() + 8.0
    for puerto in puertos:
        if time.time() > _deadline_cdp:
            salida["errores"].append(
                {"error": "deadline CDP total 8 s"})
            break
        try:
            import urllib.request as _u
            req = _u.Request("http://127.0.0.1:%d/json/list" % puerto)
            with _u.urlopen(req, timeout=1.5) as r:
                objetivos = json.loads(r.read(262144))
        except Exception as e:
            salida["errores"].append(
                {"puerto": puerto, "error": str(e)[:200]})
            continue
        for obj in (objetivos or [])[:20]:
            if time.time() > _deadline_cdp:
                break
            if obj.get("type") != "page":
                continue
            _titulo = str(obj.get("title") or "")
            _url = str(obj.get("url") or "").split("?")[0][:200]
            if not any(k in (_titulo + " " + _url).lower()
                       for k in ("idleon", "legends")):
                # Otro Chromium local (Chrome/WhatsApp/VSCode)
                # con depuracion: no se evalua nada ahi.
                salida["errores"].append(
                    {"puerto": puerto,
                     "error": "pagina CDP no es IdleOn: omitida"})
                continue
            pagina = {"puerto": puerto,
                      "title": _titulo[:120], "url": _url}
            try:
                pagina["lectura"] = _ws_evaluar_cdp(
                    obj.get("webSocketDebuggerUrl"),
                    _CDP_EXPR_LECTURA)
            except Exception as e:
                pagina["error"] = str(e)[:200]
            salida["paginas"].append(pagina)
            if len(salida["paginas"]) >= 4:
                return salida
    return salida


def _puertos_locales(pids_juego):
    """Puertos abiertos vs CDP VERIFICADO (solo el verificado es
    vía viable). Listening del proceso por netstat."""
    abiertos, cdp = [], []
    for puerto in (9222, 9229, 8315, 9230, 27015, 8080, 3000):
        sk = socket.socket(); sk.settimeout(0.15)
        try:
            if sk.connect_ex(("127.0.0.1", puerto)) == 0:
                abiertos.append(puerto)
                if _verificar_cdp(puerto):
                    cdp.append(puerto)
        except Exception:
            pass
        finally:
            sk.close()
    del_proceso = []
    if os.name == "nt" and pids_juego:
        try:
            r = subprocess.run(["netstat", "-ano", "-p", "tcp"],
                               capture_output=True, text=True, timeout=15,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            for linea in r.stdout.splitlines():
                partes = linea.split()
                if len(partes) >= 5 and partes[-1] in pids_juego and "LISTEN" in linea.upper():
                    del_proceso.append(linea.strip()[:160])
        except Exception:
            pass
    return {"depuracion_abiertos": abiertos,
            "cdp_verificados": cdp,
            "abiertos_sin_verificar": [x for x in abiertos if x not in cdp],
            "listening_del_juego": del_proceso[:20]}

def _config_electron(ruta_asar, archivos, base_datos):
    """Líneas de configuración Electron de los archivos chicos del
    asar (package.json, src/main/*.js): webPreferences, preload,
    devTools, contextBridge... Es configuración del programa, no
    datos de Jose. Solo lectura, con topes; error anotado."""
    claves = ("webpreferences", "nodeintegration", "contextisolation",
              "preload", "devtools", "contextbridge", "exposeinmainworld",
              "remote-debugging", "backgroundthrottling", "\"main\"")
    salida = {"archivos": {}, "error": None}
    try:
        with open(ruta_asar, "rb") as f:
            for a in archivos:
                r = a["ruta"]
                if not (r == "package.json" or r.startswith("src/main/")):
                    continue
                if a.get("unpacked") or a.get("_offset") is None:
                    continue
                if not a.get("bytes") or a["bytes"] > 131072:
                    continue
                f.seek(base_datos + a["_offset"])
                texto = f.read(a["bytes"]).decode("utf-8", "ignore")
                lineas = []
                for ln in texto.splitlines():
                    if any(k in ln.lower() for k in claves):
                        lineas.append(" ".join(ln.split())[:220])
                    if len(lineas) >= 25:
                        break
                if lineas:
                    salida["archivos"][r] = lineas
    except Exception as e:
        salida["error"] = str(e)
    return salida


def _claves_local_storage(carpetas):
    """Nombres de clave guardados en Local Storage (leveldb) que
    parezcan de minijuegos/cooldown. Solo nombres tipo clave
    ([A-Za-z0-9_.-]{3,60} con el término), nunca valores ni el
    guardado completo. Solo lectura, topes de bytes/tiempo."""
    import re as _re
    terminos = ("dart", "hoop", "minigame", "cooldown", "basketball")
    patron = _re.compile(rb"[A-Za-z0-9_.\-]{3,60}")
    halladas, leidos, t0 = {}, 0, time.time()
    errores = []
    for c in carpetas or []:
        base = os.path.join(c.get("carpeta", ""), "Local Storage", "leveldb")
        if not os.path.isdir(base):
            continue
        try:
            nombres = sorted(os.listdir(base))
        except Exception as e:
            errores.append(str(e)); continue
        for nombre in nombres:
            if not nombre.endswith((".log", ".ldb")):
                continue
            if leidos >= 16 * 1048576 or time.time() - t0 > 10:
                break
            ruta = os.path.join(base, nombre)
            try:
                with open(ruta, "rb") as f:
                    datos = f.read(16 * 1048576 - leidos)
            except Exception as e:
                errores.append(f"{nombre}: {e}"); continue
            leidos += len(datos)
            for m in patron.finditer(datos):
                s = m.group(0).decode("ascii", "ignore")
                bajo = s.lower()
                if any(t in bajo for t in terminos) and s not in halladas:
                    halladas[s] = nombre
                    if len(halladas) >= 60:
                        break
    import re as _re2
    plausibles = [k for k in sorted(halladas)
                  if _re2.fullmatch(r"[A-Za-z][A-Za-z0-9_]{2,32}", k)]
    return {"claves_candidatas": sorted(halladas)[:60],
            "claves_plausibles": plausibles[:60],
            "archivo_por_clave": {k: halladas[k] for k in sorted(halladas)[:60]},
            "bytes_leidos": leidos, "errores": errores[:5],
            "nota": "solo nombres de clave, sin valores; si el cooldown "
                    "vive en el guardado, aquí se vería su clave"}


def _metadatos_appdata(carpetas):
    """Solo metadatos (ruta relativa, bytes, fecha) de las carpetas
    de datos del juego, para ver qué archivos cambian entre corridas
    sin leer su contenido. Topes de profundidad y cantidad."""
    salida = {}
    for c in carpetas or []:
        base = c.get("carpeta", "")
        if not base or not os.path.isdir(base):
            continue
        etiqueta = os.path.basename(base.rstrip("/\\")) or base
        for dirpath, dirnames, filenames in os.walk(base):
            prof = dirpath.count(os.sep) - base.count(os.sep)
            if prof >= 3:
                dirnames[:] = []
            dirnames[:] = sorted(dirnames)[:30]
            for fn in sorted(filenames)[:200]:
                r = os.path.join(dirpath, fn)
                try:
                    st = os.stat(r)
                except Exception:
                    continue
                rel = etiqueta + "/" + os.path.relpath(r, base).replace("\\", "/")
                salida[rel] = [st.st_size, int(st.st_mtime)]
                if len(salida) >= 600:
                    return salida
    return salida

def _comparar_con_anterior(estado, ruta_estado):
    """Compara el estado de esta sonda con el guardado de la corrida
    anterior (archivo propio del programa, en data/) y guarda el
    actual para la próxima. Así cada diagnóstico dice qué cambió:
    claves nuevas, identificadores nuevos, archivos de AppData que
    cambiaron de tamaño/fecha, puertos y tamaño del asar."""
    anterior = None
    if ruta_estado:
        try:
            anterior = json.load(open(ruta_estado, encoding="utf-8"))
        except Exception:
            anterior = None
    if not isinstance(anterior, dict):
        cambios = {"primera_vez": True,
                   "nota": "sin sonda anterior guardada; esta queda "
                           "como base para comparar la próxima"}
    else:
        arch_a = anterior.get("archivos_appdata") or {}
        arch_n = estado.get("archivos_appdata") or {}
        modificados = []
        for rel in sorted(set(arch_a) & set(arch_n)):
            if arch_a[rel] != arch_n[rel]:
                modificados.append({
                    "ruta": rel, "bytes_antes": arch_a[rel][0],
                    "bytes_ahora": arch_n[rel][0],
                    "delta_bytes": arch_n[rel][0] - arch_a[rel][0]})
        cambios = {
            "primera_vez": False,
            "desde": anterior.get("cuando"),
            "claves_nuevas": sorted(set(estado.get("claves") or [])
                                    - set(anterior.get("claves") or []))[:40],
            "identificadores_nuevos": sorted(
                set(estado.get("identificadores") or [])
                - set(anterior.get("identificadores") or []))[:40],
            "archivos_appdata_nuevos": sorted(
                set(arch_n) - set(arch_a))[:40],
            "archivos_appdata_borrados": sorted(
                set(arch_a) - set(arch_n))[:40],
            "archivos_appdata_modificados": modificados[:40],
            "asar_bytes_antes": anterior.get("asar_bytes"),
            "asar_bytes_ahora": estado.get("asar_bytes"),
            "asar_cambio": anterior.get("asar_bytes") != estado.get("asar_bytes"),
            "puertos_antes": anterior.get("puertos"),
            "puertos_ahora": estado.get("puertos")}
    if ruta_estado:
        try:
            _escribir_json_atomico(ruta_estado, estado, indent=None)
        except Exception as e:
            cambios["error_guardando_estado"] = str(e)[:200]
    return cambios

def _vias_datos(reporte):
    """Resumen honesto de vías de datos directos según la evidencia
    de esta sonda, qué cambió desde la anterior y el siguiente paso
    concreto. Jose ya dio permiso (2026-12-17) para relanzar una
    vez con depuración remota solo lectura, a mano por él; el
    programa nunca cierra ni reabre el juego solo y la visión de
    pantalla es el respaldo."""
    puertos = (reporte.get("puertos") or {}).get("cdp_verificados") or []
    inst = reporte.get("instalacion") or {}
    asar = inst.get("app_asar") or {}
    config = asar.get("config_electron") or {}
    texto_config = " ".join(
        ln for lineas in (config.get("archivos") or {}).values()
        for ln in lineas).lower()
    claves_info = reporte.get("claves_local_storage") or {}
    claves = claves_info.get("claves_candidatas") or []
    plausibles = claves_info.get("claves_plausibles") or []
    busqueda = asar.get("busqueda_minijuegos") or {}
    identificadores = [d.get("nombre") for d in
                       busqueda.get("identificadores_cercanos") or []]
    opciones = sorted({op for pr in reporte.get("procesos_juego") or []
                       for op in pr.get("opciones_depuracion") or []})
    cambios = reporte.get("cambios_desde_ultima_sonda") or {}
    cdp = reporte.get("cdp_lectura") or {}
    cdp_paginas = [p for p in cdp.get("paginas") or []
                   if isinstance(p.get("lectura"), dict)]
    if cdp_paginas:
        siguiente = ("CDP leído en solo lectura: revisar "
                     "cdp_lectura.paginas[].lectura (globales y claves "
                     "de minijuego) y usar lo útil como dato directo; "
                     "pantalla sigue de respaldo")
    elif puertos:
        siguiente = ("hay puerto de depuración abierto pero la "
                     "lectura CDP no devolvió páginas útiles: revisar "
                     "cdp_lectura.errores; pantalla sigue de respaldo")
    elif opciones:
        siguiente = ("el juego ya corre con opción de depuración "
                     f"({', '.join(opciones)}) pero sin puerto abierto "
                     "detectado: revisar por qué no escucha")
    elif cambios.get("claves_nuevas"):
        siguiente = ("aparecieron claves nuevas en el guardado "
                     f"({', '.join(cambios['claves_nuevas'][:5])}): "
                     "comprobar si alguna es el cooldown de minijuego "
                     "antes de pensar en leer su valor")
    elif plausibles:
        siguiente = ("sin puerto ni claves nuevas; quedan las claves "
                     "plausibles ya conocidas y los identificadores "
                     "del código. El paso que destraba es relanzar con "
                     "--remote-debugging-port=9222 (permiso ya dado; lo pone Jose a mano en Steam)")
    else:
        siguiente = ("sin puerto, sin claves plausibles nuevas: seguir "
                     "por pantalla y comparar la próxima sonda "
                     "(archivos que cambien al jugar dirán dónde se "
                     "guarda el estado)")
    return {
        "depuracion_remota": {
            "puertos_cdp_verificados": puertos,
            "puertos_abiertos_sin_verificar": (reporte.get("puertos") or {}).get("abiertos_sin_verificar") or [],
            "opciones_en_linea_comandos": opciones,
            "viable_ahora": bool(puertos),
            "permiso_jose": "sí, 2026-12-17: relanzar una vez con "
                            "depuración remota solo lectura; el "
                            "programa nunca cierra ni reabre el "
                            "juego solo, Jose lo relanza a mano",
            "lectura": cdp or None,
            "falta": ("nada: hay puerto abierto y se lee en solo "
                      "lectura" if puertos else
                      "Jose ya dio permiso: falta que él ponga "
                      "--remote-debugging-port=9222 en Steam > "
                      "IdleOn > Propiedades > Opciones de "
                      "lanzamiento, cierre y reabra el juego una "
                      "vez a mano y lo deje a mitad de pantalla; "
                      "para quitarlo, borrar esa opción y "
                      "reiniciar el juego")},
        "electron": {
            "node_integration_false": "nodeintegration: false" in texto_config,
            "context_isolation_true": "contextisolation: true" in texto_config,
            "preload": "preload" in texto_config,
            "devtools_solo_desarrollo": "isdevelopment" in texto_config,
            "nota": "sin nodeIntegration y con contextIsolation, el "
                    "renderer no expone Node; las variables del juego "
                    "viven en el JS minificado (N.js), no accesibles "
                    "desde fuera sin depuración remota"},
        "codigo_juego": {
            "identificadores_cercanos_a_minijuegos": identificadores[:40],
            "nota": "nombres internos cerca de los diálogos de "
                    "minijuego en N.js; si algún día hay depuración "
                    "remota, estos son los nombres a buscar para "
                    "cooldown/puntos/vidas"},
        "estado_guardado": {
            "claves_minijuego_en_local_storage": claves,
            "claves_plausibles": plausibles,
            "claves_nuevas_desde_ultima_sonda":
                cambios.get("claves_nuevas"),
            "archivos_appdata_modificados":
                cambios.get("archivos_appdata_modificados"),
            "viable_ahora": bool(plausibles),
            "falta": ("comprobar cuál clave plausible es el cooldown "
                      "antes de leer ningún valor" if plausibles else
                      "no apareció clave plausible de minijuego/"
                      "cooldown en Local Storage (lo hallado es texto "
                      "incrustado del guardado); el cooldown puede "
                      "vivir solo en memoria o en el servidor")},
        "cambios_desde_ultima_sonda": cambios,
        "siguiente_paso": siguiente,
        "respaldo": "visión de pantalla (la vía en uso)"}


def sonda_datos_juego(patrones=("idleon", "legends"), ruta_estado=None):
    """Reporte de solo lectura para decidir la vía precisa de datos.
    NO modifica el juego, su memoria ni sus archivos."""
    procesos = _procesos()
    juego = [p for p in procesos
             if any(k in (p["nombre"] or "").lower() or k in (p["ruta"] or "").lower()
                    for k in patrones)]
    reporte = {"cuando": datetime.datetime.now().isoformat(timespec="seconds"),
               "procesos_juego": juego,
               "total_procesos": len(procesos),
               "ventanas": _ventanas_juego(),
               "instalacion": None,
               "carpetas_datos": _carpetas_datos(),
               "puertos": _puertos_locales({str(p["pid"]) for p in juego})}
    for p in juego:
        if p.get("ruta"):
            try:
                reporte["instalacion"] = _clasificar_carpeta(
                    os.path.dirname(p["ruta"]))
            except Exception as e:
                reporte["instalacion"] = {"error": str(e)}
            break
    try:
        reporte["claves_local_storage"] = _claves_local_storage(
            reporte["carpetas_datos"])
    except Exception as e:
        reporte["claves_local_storage"] = {"error": str(e)}
    # Depuración remota SOLO LECTURA (permiso de Jose 2026-12-17):
    # si él relanzó el juego con --remote-debugging-port=9222, el
    # puerto CDP verificado se lee sin escribir nada en el juego.
    # El programa nunca cierra ni reabre el juego solo.
    try:
        reporte["cdp_lectura"] = leer_cdp_solo_lectura(
            (reporte.get("puertos") or {}).get("cdp_verificados"))
    except Exception as e:
        reporte["cdp_lectura"] = {"error": str(e)[:200]}
    try:
        asar = (reporte.get("instalacion") or {}).get("app_asar") or {}
        estado = {
            "cuando": reporte["cuando"],
            "claves": (reporte.get("claves_local_storage") or {}).get(
                "claves_candidatas") or [],
            "identificadores": [d.get("nombre") for d in
                                (asar.get("busqueda_minijuegos") or {}).get(
                                    "identificadores_cercanos") or []],
            "archivos_appdata": _metadatos_appdata(
                reporte["carpetas_datos"]),
            "asar_bytes": asar.get("bytes"),
            "puertos": reporte["puertos"].get("depuracion_abiertos")}
        if ruta_estado is None:
            ruta_estado = os.path.join(DATA_DIR, "sonda-estado-anterior.json")
        reporte["cambios_desde_ultima_sonda"] = _comparar_con_anterior(
            estado, ruta_estado or None)
    except Exception as e:
        reporte["cambios_desde_ultima_sonda"] = {"error": str(e)}
    try:
        reporte["admin"] = _info_admin(juego)
        # Si alguna parte de la sonda falló (permisos u otro motivo)
        # sin admin, queda anotada cuál y por qué; no se pide UAC.
        for parte in ("instalacion", "claves_local_storage"):
            err = (reporte.get(parte) or {}).get("error")
            if err:
                reporte["admin"]["partes_con_error"].append(
                    {"parte": parte, "error": str(err)[:300]})
    except Exception as e:
        reporte["admin"] = {"error": str(e)}
    try:
        reporte["vias_datos"] = _vias_datos(reporte)
    except Exception as e:
        reporte["vias_datos"] = {"error": str(e)}
    return reporte

# ---------- resultado observable de cada tiro (aprendizaje automático) ----------
def detect_ball_candidatos(frame):
    """Candidatos a balón naranja, escalados por W/960.
    Fuera: icono recompensa (arriba-derecha), botón EXIT
    (abajo-derecha, 44x16 en captura real: se detectaba como
    balón cuando el de verdad desaparecía) y componentes
    planos tipo plataforma de madera (98x18): el balón es
    redondo (~37x38 a 960)."""
    H, W = frame.shape[:2]
    sj = _escala_juego(W)
    hsv = cv2.cvtColor(frame, cv2.COLOR_RGB2HSV)
    mask = cv2.inRange(hsv, np.array([8, 140, 120]),
                       np.array([28, 255, 255]))
    _mask_zero(mask, (0, 0), 1.0, (W, H), x_lo=W * 0.28)
    return [c for c in _components(mask)
            if 70 * sj * sj <= c["area"] <= 1600 * sj * sj
            and 11 * sj <= c["w"] <= 62 * sj
            and 11 * sj <= c["h"] <= 62 * sj
            and 0.5 <= c["w"] / max(c["h"], 1) <= 1.9
            and not (c["cx"] >= W * 0.84 and c["cy"] <= W * 0.24)
            and not (c["cx"] >= W * 0.86
                     and c["cy"] >= H - W * 0.10)]

def detect_ball(frame, cerca_de=None):
    """Balón naranja de canastas en vuelo. Con cerca_de
    (posición predicha por la trayectoria) manda el candidato
    consistente, no el más grande."""
    cands = detect_ball_candidatos(frame)
    if not cands:
        return None
    if cerca_de is not None:
        return min(cands, key=lambda c: (c["cx"] - cerca_de[0]) ** 2
                   + (c["cy"] - cerca_de[1]) ** 2)
    return max(cands, key=lambda c: c["area"])

def detect_dart_tip(frame):
    """Punta amarilla del dardo ya lanzado, cerca del tablero."""
    H, W = frame.shape[:2]
    sj = _escala_juego(W)
    hsv = cv2.cvtColor(frame, cv2.COLOR_RGB2HSV)
    mask = cv2.inRange(hsv, np.array([18, 120, 140]),
                       np.array([42, 255, 255]))
    _mask_zero(mask, (0, 0), 1.0, (W, H), x_lo=W * 0.60)
    cands = [c for c in _components(mask)
             if 8 * sj * sj <= c["area"] <= 900 * sj * sj]
    if not cands:
        return None
    return max(cands, key=lambda c: c["cx"])

def detect_dart_vuelo_candidatos(frame):
    """Colas amarillas candidatas a dardo en vuelo, escaladas.
    Incluye dardos clavados de tiros anteriores: quien sigue
    la trayectoria elige el consistente (diag-1e716141: el
    clavado en (860,401) ganaba por área en 9 de 14 tiros y
    el vuelo real casi nunca se veía)."""
    H, W = frame.shape[:2]
    sj = _escala_juego(W)
    hsv = cv2.cvtColor(frame, cv2.COLOR_RGB2HSV)
    mask = cv2.inRange(hsv, np.array([18, 120, 140]),
                       np.array([42, 255, 255]))
    _mask_zero(mask, (0, 0), 1.0, (W, H), x_lo=W * 0.45,
               x_hi=W * 0.94, y_lo=W * 0.16)
    return [c for c in _components(mask)
            if 22 * sj * sj <= c["area"] <= 700 * sj * sj
            and c["w"] <= 48 * sj and c["h"] <= 48 * sj]

def _detectar_boton_exit(frame):
    """Centro (x, y) del boton EXIT beige abajo a la derecha
    del CONTENIDO, o None. diag-61170143: el clic fijo
    (0.965W, 0.95H) caia en la banda negra bajo el juego
    (ventana 960x1040, EXIT real en (924, 778) = 0.75H) y la
    partida nunca salia: PARTIDA_TERMINADA x13, loop 90 s y
    parada. El boton es ancho y bajo (56x18 a escala 960);
    los segmentos beige del tablero son angostos y altos
    (22x54): se distinguen por forma, a cualquier resolucion
    o banda negra."""
    if frame is None:
        return None
    H, W = frame.shape[:2]
    sj = _escala_juego(W)
    hsv = cv2.cvtColor(frame, cv2.COLOR_RGB2HSV)
    mask = cv2.inRange(hsv, np.array([10, 40, 140]),
                       np.array([38, 190, 255]))
    mejor = None
    for c in _components(mask):
        if not (0.80 * W <= c["cx"] <= 0.995 * W
                and c["cy"] > 0.35 * H
                and 34 * sj <= c["w"] <= 110 * sj
                and 10 * sj <= c["h"] <= 42 * sj
                and c["w"] >= 1.8 * c["h"]
                and c["area"] >= 260 * sj * sj):
            continue
        if mejor is None or c["cy"] > mejor["cy"]:
            mejor = c
    if mejor is None:
        return None
    return (round(float(mejor["cx"]), 1),
            round(float(mejor["cy"]), 1))


def _punto_exit(frame, intento=0):
    """Punto de clic EXIT: boton detectado; si no se ve,
    anclado al fondo del contenido (ultima fila no oscura),
    nunca a 0.95H de la ventana con bandas. Intentos
    siguientes varian el punto unos px por si el primero
    no respondio."""
    H, W = frame.shape[:2]
    sj = _escala_juego(W)
    det = _detectar_boton_exit(frame)
    if det is not None:
        x, y = det
    else:
        gris = frame.mean(axis=2)
        filas = np.where(gris[:, int(W * 0.6):].mean(axis=1)
                         > 28)[0]
        fondo = float(filas.max()) if len(filas) else H * 0.95
        x, y = W * 0.9625, fondo - 14 * sj
    dx, dy = [(0, 0), (-14, 0), (14, 0), (0, -6),
              (0, 6)][min(int(intento) % 5, 4)]
    return [min(max(x + dx * sj, 4), W - 4),
            min(max(y + dy * sj, 4), H - 4)]


def _colas_clavadas_dardos(frame, rojo_cx=None):
    """Colas amarillas de dardos CLAVADOS junto al tablero:
    [(cx, cy), ...] ordenadas por y. diag-61170143: el vuelo
    casi no se ve (1 punto por tiro a 5.7-15 fps) y 7 tiros
    quedaron no_observable, pero el dardo clavado nuevo se ve
    perfecto junto al tablero y el Score subio 8 -> 12. La
    cola nueva contra el snapshot previo al clic ES el
    impacto confirmado."""
    if frame is None:
        return []
    H, W = frame.shape[:2]
    sj = _escala_juego(W)
    x_tab = float(rojo_cx) if rojo_cx else W * 0.967
    out = []
    for c in detect_dart_vuelo_candidatos(frame):
        if (x_tab - 105 * sj <= c["cx"] <= x_tab - 25 * sj
                and c["area"] >= 55 * sj * sj):
            out.append((round(float(c["cx"]), 1),
                        round(float(c["cy"]), 1)))
    return sorted(out, key=lambda q: q[1])


def _cola_nueva_dardos(previas, actuales, sj=1.0):
    """La cola actual que no estaba antes del clic (la mas
    alejada de cualquier previa), o None. Tolerancia amplia:
    el mismo dardo clavado se detecta a +-7 px entre frames;
    uno nuevo en el mismo sitio exacto que otro es raro y
    el Score lo respalda."""
    nuevas = []
    for cx, cy in actuales or []:
        dmin = min((abs(cx - px) + abs(cy - py)
                    for px, py in (previas or [])),
                   default=999.0)
        if dmin > 16 * sj:
            nuevas.append((dmin, cx, cy))
    if not nuevas:
        return None
    nuevas.sort(reverse=True)
    return (nuevas[0][1], nuevas[0][2])


def detect_dart_vuelo(frame, cerca_de=None):
    cands = detect_dart_vuelo_candidatos(frame)
    if not cands:
        return None
    if cerca_de is not None:
        return min(cands, key=lambda c: (c["cx"] - cerca_de[0]) ** 2
                   + (c["cy"] - cerca_de[1]) ** 2)
    H, W = frame.shape[:2]
    en_vuelo = [c for c in cands if c["cx"] < W * 0.90]
    return max(en_vuelo or cands, key=lambda c: c["area"])

def y_en_tablero_detalle(observaciones, x_tablero):
    """(y|None, fiable, info) del cruce con el tablero.
    Fiable solo con trayectoria limpia de >=3 puntos,
    recorrido >=100 px (a escala 960), último punto a
    <=175 px del tablero y ajuste con residuo chico: un
    cruce extrapolado desde el dardo clavado o con 2 puntos
    NO enseña (diag-1e716141: 3 «fallo_arriba» inventados
    con error -206..-214 desde 1 punto real + el clavado)."""
    limpias = _limpiar_trayectoria(observaciones, "darts")
    pts = sorted(set(_punto_obs(o, "darts") for o in limpias))
    sj = max(x_tablero / 928.0, 0.3) if x_tablero else 1.0
    info = {"puntos": len(pts),
            "puntos_descartados": len(observaciones or [])
            - len(limpias),
            "recorrido_x": round(pts[-1][0] - pts[0][0], 1)
            if len(pts) >= 2 else 0,
            "hueco_tablero": round(x_tablero - pts[-1][0], 1)
            if pts else None}
    if len(pts) < 2 or pts[-1][0] - pts[0][0] < 55 * sj:
        info["motivo"] = "sin_trayectoria"
        return None, False, info
    if x_tablero - pts[-1][0] > 285 * sj:
        info["motivo"] = "extrapolacion_lejana"
        return None, False, info
    y = None
    residuo = None
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= x_tablero <= x1 and x1 > x0:
            y = y0 + (y1 - y0) * (x_tablero - x0) / (x1 - x0)
            residuo = 0.0
            break
    if y is None and pts[-1][0] >= x_tablero:
        y = pts[-1][1]
        residuo = 0.0
    if y is None and len(pts) >= 3:
        xs = np.array([q[0] for q in pts])
        ys = np.array([q[1] for q in pts])
        try:
            coef = np.polyfit(xs, ys, 2)
            pred = np.polyval(coef, xs)
            residuo = float(np.sqrt(np.mean((ys - pred) ** 2)))
            derivada = 2 * coef[0] * x_tablero + coef[1]
            if abs(derivada) <= 1.6:
                y = float(np.polyval(coef, x_tablero))
            else:
                info["motivo"] = "pendiente_imposible"
        except Exception:
            pass
    if y is None and len(pts) >= 2 and pts[-1][0] > pts[-2][0]:
        (x0, y0), (x1, y1) = pts[-2], pts[-1]
        pendiente = (y1 - y0) / (x1 - x0)
        if abs(pendiente) <= 1.2:
            y = y1 + pendiente * (x_tablero - x1)
            residuo = residuo if residuo is not None else 999.0
    info["residuo_px"] = (round(residuo, 1)
                          if residuo is not None else None)
    # 3 puntos ajustan una cuadrática exacta (residuo 0)
    # aunque el último sea el dardo clavado viejo: exigir
    # pendientes coherentes entre tramos.
    pendientes_ok = True
    if len(pts) == 3:
        s1 = (pts[1][1] - pts[0][1]) / max(pts[1][0] - pts[0][0], 1)
        s2 = (pts[2][1] - pts[1][1]) / max(pts[2][0] - pts[1][0], 1)
        pendientes_ok = abs(s2 - s1) <= 0.38
        info["pendientes"] = [round(s1, 2), round(s2, 2)]
    fiable = bool(
        y is not None and len(pts) >= 3 and pendientes_ok
        and pts[-1][0] - pts[0][0] >= 100 * sj
        and x_tablero - pts[-1][0] <= 175 * sj
        and residuo is not None and residuo <= 22 * sj)
    if y is not None and not fiable:
        info.setdefault("motivo", "cruce_no_fiable")
    return y, fiable, info

def y_en_tablero(observaciones, x_tablero):
    """Estima la y del dardo al cruzar x_tablero (ver
    y_en_tablero_detalle: la fiabilidad manda al aprender)."""
    return y_en_tablero_detalle(observaciones, x_tablero)[0]

# ---------- app ----------
class App:
    def __init__(self, root):
        self.root = root
        self.cfg = load_cfg()
        self.running = False
        self.test_mode = tk.BooleanVar(value=False)  # interno: Jose no ajusta nada
        self.mode = tk.StringVar(value="darts")  # actividad actual (interno)
        self.checks_hacer = {
            k: tk.BooleanVar(value=bool(self.cfg["hacer"].get(k, True)))
            for k in CHECKS_HACER}
        _dev = self.cfg.get("desarrollo") or {}
        self.check_desarrollo = tk.BooleanVar(
            value=bool(_dev.get("activo")))
        self._dev_estado = ""       # texto simple para la ventana
        self._dev_enviando = False
        self._dev_fallos = 0
        # Parada no manual (atasco/error/ventana no al frente...):
        # en modo desarrollo se manda el diagnóstico solo, una vez
        # por parada, sin esperar recopilación (Jose 2026-12-17).
        self._parada_info = None
        self._parada_seq = 0
        self._parada_enviada_id = None
        self._frente_fallo_episodio = False
        self._excepciones_bucle = []
        self._dev_proximo_intento = 0.0
        self.chat_whatsapp = tk.StringVar(
            value=str(_dev.get("chat_whatsapp") or ""))
        # Cachés leídas por hilos trabajadores: Tk solo desde la UI.
        self._hacer_cache = {k: bool(self.cfg["hacer"].get(k, True))
                             for k in CHECKS_HACER}
        self._modo_cache = "darts"
        self._test_cache = False
        self._desarrollo_cache = bool(_dev.get("activo"))
        self._chat_cache = str(_dev.get("chat_whatsapp") or "")
        self._suprimir_checkbox = False
        self._ultimo_toggle_t = 0.0
        self._cerrado = False
        self._rect_programa = None
        self._clic_bloqueado_log_t = 0.0
        self._admin_bloqueo_clics = False
        self._dev_corrida_desde = None
        # Pausa que Jose haga DURANTE esta corrida: el
        # autoarranque de apertura/actualización (con sus
        # reintentos) nunca la pisa; sigue pausado hasta reabrir.
        self._pausa_manual_en_corrida = False
        _tras_actualizar = bool(
            _dev.get("autoarranque")
            or "--dev-autoarranque" in sys.argv)
        if _tras_actualizar:
            _status0 = ("Actualicé: arranco solo con Minar, "
                        "Dardos y Canastas…")
        elif _dev.get("activo"):
            # Jose 2026-12-17: modo desarrollo marcado AL ABRIR
            # arranca solo sin F8, aunque hubiera pausa manual
            # de antes de cerrar (esa se limpia al arrancar).
            _status0 = ("Modo desarrollo activo al abrir: "
                        "arranco solo con Minar, Dardos y "
                        "Canastas, sin F8…")
        elif _dev.get("pausa_manual"):
            _status0 = ("En pausa porque pausaste tú antes de "
                        "cerrar/actualizar. Pulsa F8 y sigo.")
        elif _dev.get("motivo_pausa"):
            _status0 = "En pausa: %s. Pulsa F8 y sigo." % \
                _dev["motivo_pausa"]
        else:
            _status0 = ("En pausa: aún no me has dado F8. "
                        "Deja el juego visible y pulsa F8: "
                        "aprendo solo.")
        self.status = tk.StringVar(value=_status0)
        self.last_click = 0.0
        self.armed = True
        self.prev = None  # (t, valor) para velocidad
        # estadísticas de la sesión (para el resumen del log)
        self.stats = {"frames": 0, "frames_darts": 0, "frames_hoops": 0,
                      "det_red": 0, "det_dardo": 0, "det_platform": 0, "det_rim": 0,
                      "clicks": 0, "test_clicks": 0, "active_s": 0.0}
        self._active_since = None
        self._last_periodic = 0.0
        self._periodic_frames = 0
        self._settings_timer = None
        self._last_logged_cfg = None
        self._fps = 0.0
        self._health = {}  # nombre -> (ok, t) para semáforos
        self._capture_dir = os.path.join(DATA_DIR, "capturas")
        os.makedirs(self._capture_dir, exist_ok=True)
        self._max_captures = 90  # 3 por tiro/inicio
        self._feedback_counts = {}
        # optimización de recursos
        self._mon = None            # monitor (dict mss) conocido
        self._last_seen = {}        # última posición detectada por elemento
        self._lost_frames = 0       # frames seguidos sin detección completa
        self._last_wide = 0.0       # última búsqueda amplia (frame reducido)
        self._last_ui = 0.0         # throttle de interfaz (4/s)
        self._cpu_mark = (time.time(), time.process_time())
        self._cpu_pct = 0.0
        self._capture_queue = []    # capturas anotadas pendientes (hilo aparte)
        # --- máquina de estados robusta (persistente en calibracion.json) ---
        self.estado = "pausa"       # aprendiendo/buscando_item/presion_larga/
                                    # aviso/jugando/cooldown/esperando/error/pausa
        self.estado_desde = time.time()
        self.actividad = None       # 'darts' | 'hoops' decidido por el programa
        self.cooldown_hasta = {k: float(v) for k, v in
                               self.cfg.get("cooldown_hasta", {}).items()
                               if k in ("darts", "hoops")}
        # Confirmación SOLO de esta sesión (no se persiste): lo cargado
        # de calibracion.json es persistido/sin confirmar y no bloquea
        # la otra actividad. _tiempo_confirmado = segundos leídos del
        # banner; sin eso el vencimiento es conservador y re-verificable.
        self.cooldown_confirmado = set()
        self.cooldown_tiempo_confirmado = set()
        # Cooldown de cada actividad para la ventana (pedido de
        # Jose): listo / cuenta regresiva / sin leer aún, aunque
        # la actividad no esté marcada en los checkboxes.
        self._cd_estado = {
            m: ({"tipo": "cooldown", "hasta": self.cooldown_hasta[m],
                 "confirmado": False}
                if m in self.cooldown_hasta else {"tipo": "sin_leer"})
            for m in ("darts", "hoops")}
        # Estadísticas de minería de la corrida (desde F8): ores
        # por tipo, XP ganada y tasas por hora de tiempo minando.
        self._stats_mineria = self._stats_mineria_nuevas()
        # Lectura de cooldown: dígitos conocidos/aprendidos,
        # éxitos/fallos y tiempo medio (para el diagnóstico).
        self._lectura_cd = {"exitos": 0, "fallos": 0,
                            "tiempos_ms": [], "aprendidos": 0,
                            "cache_hits": 0}
        self._banner_cache = {}
        self._banner_obs = []
        self._glifos_banner = None
        self._glifos_xp = None
        self._ocr_banner_pendiente = None
        self._cooldown_registrado_en = {}
        self._cooldown_espera_s = {}      # espera antes de re-verificar
        self._banner_ilegible_veces = {}  # reintentos cortos por actividad
        # Último intento real (presión larga): un banner solo confirma
        # la actividad recién intentada. El banner anterior que sigue
        # visible al cambiar de actividad NO confirma la nueva.
        self._ultimo_intento_actividad = None
        self._ultimo_intento_t = 0.0
        self._banner_ignorado_log_t = 0.0
        # Banner visible ANTES de presionar el item: si sigue visible
        # tras la presión (p. ej. el de dardos al pasar a canastas,
        # diag-0218) no confirma la actividad nueva.
        self._banner_base = None
        # Clics en la opción verde del diálogo sí/no y su verificación
        self._dialogo_clics = 0
        self._dialogo_clic_t = 0.0
        # seguimiento de la espera de cooldown (salvaguarda anti-rearme)
        self._cooldown_desde = 0.0
        self._cooldown_falta_inicial = 0.0
        self._cooldown_ultima_falta = None
        self._cooldown_ultimo_baja_t = 0.0
        self._cooldown_salidas = 0
        self._ultimo_cooldown_t = 0.0
        _ahora0 = time.time()
        _vencidos0 = [k for k, v in self.cooldown_hasta.items() if v <= _ahora0]
        for _k in _vencidos0:
            del self.cooldown_hasta[_k]
        if _vencidos0:
            log("COOLDOWN_VENCIDO_LIMPIADO", actividades=_vencidos0,
                nota="persistido de una corrida anterior, ya venció")
        self.intentos = self.cfg.get("intentos", {})   # por actividad: clics/aciertos/fallos
        self.sin_confirmar = {"darts": 0, "hoops": 0}
        self._learn = {"modo": None, "buenos": 0, "muestras": []}
        self._last_complete = 0.0
        self._diag_episodio = False
        self._last_full = None      # último frame completo (para diagnóstico)
        self._pre_press = None      # frame antes de la presión larga
        self._press_until = 0.0
        self._mouse_down = False
        self._retry_wait = 2.0      # espera creciente entre reintentos
        self._next_try = 0.0
        self._items_intentos = 0    # clics en ITEMS en este episodio (máx 2)
        self._item_fallos_seguidos = 0  # diag-fa1a: ciclo ITEMS no encontrado
        self._sin_aro_desde = 0.0
        self._items_espera_hasta = 0.0  # tras clic en ITEMS, dar tiempo a abrir
        self._ocr_avisado = False
        self._templates = {}
        self._watchdog_beat = time.time()
        # watchdog de progreso (sin avance -> detenerse + diagnóstico)
        self._ultimo_avance_t = time.time()
        self._ultimo_avance = "inicio del programa"
        self._avance_nivel = 0
        self._pausa_progreso_desde = None   # inicio de espera legítima
        self._pausa_progreso_motivo = ""
        self._pausa_progreso_acumulada = 0.0
        self._sin_avance_disparado = False
        self._sin_avance_info = None
        # detector de loop (secuencia/acción repetida sin hito real)
        self._loop_hist = []        # [{t, tipo, nombre, destino, estado}]
        self._loop_disparado = False
        self._loop_info = None
        self._tiros_diag = []       # cada tiro: control/objetivo/resultado
        self._recop = _Recopilacion()  # evidencia circular acotada
        self._tablero_cache = None  # geometría tablero + edad
        # barra superior dardos (viento/Bust/+1 Life/vidas)
        self._viento_ultimo_ocr = 0.0
        self._viento_ultimo_chequeo = 0.0
        self._viento_pendiente = None
        self._viento_hilo = None
        self._viento_banner_prev = False
        self._viento_cian_prev = None
        self._viento_leido_t = None
        self._viento_dir_x = None
        self._viento_angulo_deg = None
        self._darts_bust_activo = self.cfg.get("darts_bust_activo")
        self._darts_life_activo = self.cfg.get("darts_life_activo")
        self._darts_vidas_est = self.cfg.get("darts_vidas_est", 3)
        self._darts_angulos_excluidos = []  # clusters constantes
        self._cd_relectura_en = {}  # re-leer banner sin salir de cd
        # Ventana mockup (Jose aprobo): datos reales de sesion y
        # de cada partida: acertadas/falladas, vidas, score,
        # ultimo tiro, historial y de donde arranco el programa.
        self._sesion_desde = time.time()
        self._origen_arranque = "sin detectar aún"
        self._origen_detectado = False
        self._partidas = {m: self._partida_nueva(m)
                          for m in ("darts", "hoops")}
        self._historial_partidas = []
        self._lecturas_cd = []      # cada lectura de banner (diag)
        self._banner_aceptada = {}  # actividad -> {t, segundos}
        self._banner_pendiente = {}  # lectura sospechosa por confirmar
        self._ultima_partida_fin_t = {}
        self._sin_clic_historial = []
        self._loop_detecciones = 0
        self._loop_suprimir_hasta = 0
        self._atasco_desde = None
        self._avance_episodio = set()
        self._aprendizaje_episodio = set()
        self._tiro_pendiente = None   # tiro esperando resultado observable
        self._sonda = {}
        # Admin: NUNCA se pide (Jose 2026-12-17). Solo se anota
        # una vez por motivo si algo se bloquea por permisos.
        self._admin_bloqueos_avisados = set()
        self._admin_info = {"nunca_pedir_admin": True,
                            "bloqueos_por_permisos": [],
                            "nota": "nunca pido administrador"}
        self._estado_completo = {}
        self._ultimo_estado_completo = 0.0
        self._espera_hasta = 0.0
        self._jugando_desde = 0.0
        self._mouse_esperado = None
        # recorte a la ventana del juego: todo el análisis visual y las
        # coordenadas aprendidas son locales a la ventana (x, y, w, h
        # absolutos); sin ventana, respaldo a pantalla completa anotado.
        self._ventana = None
        self._ultima_revision_ventana = 0.0
        self._rechazado = None      # falso positivo estático rechazado
        self._ultimo_clic_tablero = 0.0  # clic «Hit the board» pantalla inicial
        self._hist_jugando = []     # (t, valor, fire) anti-estático
        self._inicio_dardos = False  # pantalla inicial: lanzar al tablero
        self._inicio_bbox = None
        self._inicio_lanzamientos = 0
        self._inicio_ultimo_lanzamiento = 0.0
        self._inicio_intentos = []   # tabla de intentos de arranque
        self._inicio_sin_disparo = 0  # clics sin dardo visible en vuelo
        self._inicio_bloqueo_hasta = 0.0  # no retomar al instante tras no arrancar
        self._angulo_min_obs = None  # ángulo más arriba visto (objetivo alcanzable)
        self._angulo_fase = None     # inicio/jugando: el rango del dardo cambia
        self._angulo_fase_desde = 0.0
        self._angulos_recientes = []  # (t, grados) ventana corta
        # Objetivo aprendido en esta sesión aún sin evidencia de
        # cercanía: se usa ya, pero no contamina calibracion.json
        # hasta que un tiro pegue cerca o acierte.
        self._objetivo_sesion = {}
        self._prev_pred_deg_dardos = None  # cruce del ángulo objetivo
        self._objetivo_ef_prev = None
        self._ventana_hwnd = None    # para activar la ventana antes de clicar
        self._ultimo_chequeo_texto = 0.0
        self._tol_extra_dardos = 1.0  # ampliación gradual sin clic
        self._sin_clic_desde = 0.0
        self._sin_clic_stats = None
        self._sin_clic_avisos = 0
        threading.Thread(target=self._capture_worker, daemon=True).start()
        root.title("IdleOn minijuegos — Dardos y Canastas")
        root.resizable(True, True)
        self._build_ui()
        self._hotkeys()
        def _modo_cambio(*_):
            self._modo_cache = self.mode.get()
            log("MODO", modo=self._modo_cache)
        self.mode.trace_add("write", _modo_cambio)
        for var in self.checks_hacer.values():
            var.trace_add("write",
                          lambda *_: self._al_cambiar_checkbox())
        def _test_cambio(*_):
            self._test_cache = bool(self.test_mode.get())
            log("MODO_PRUEBA", activo=self._test_cache)
        self.test_mode.trace_add("write", _test_cambio)
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        log("ARRANQUE", log=LOG_PATH, modo=self._modo_cache, prueba=self._test_cache,
            cfg={k: self.cfg[k] for k in sorted(self.cfg)})
        threading.Thread(target=self._selftest, daemon=True).start()
        threading.Thread(target=self._loop, daemon=True).start()
        threading.Thread(target=self._watchdog, daemon=True).start()
        self.check_desarrollo.trace_add(
            "write", lambda *_: self._al_cambiar_desarrollo())
        self.chat_whatsapp.trace_add(
            "write", lambda *_: self._guardar_chat_whatsapp())
        self._al_cambiar_desarrollo()
        threading.Thread(target=self._hilo_desarrollo,
                         daemon=True).start()
        # Autoarranque (Jose 2026-12-17): tras actualizar, y
        # también al abrir con modo desarrollo ya marcado,
        # comenzar solo sin F8 con Minar/Dardos/Canastas,
        # traer IdleOn al frente y seguir. El origen viaja
        # para no decir «actualicé» si solo se abrió.
        if _tras_actualizar or _dev.get("activo"):
            self.root.after(
                1500, self._dev_autoarrancar,
                "actualizacion" if _tras_actualizar else "apertura")
        else:
            log("PAUSA_MOTIVO",
                motivo=(_dev.get("motivo_pausa") or
                        ("pausaste tú antes de cerrar/actualizar"
                         if _dev.get("pausa_manual") else
                         "aún no me has dado F8")),
                nota="inicio en pausa; el motivo sale en la "
                     "ventana y aqui en la Salida")

    def _enviando(self):
        return bool(getattr(self, "_dev_enviando", False))

    # ---------- recopilación ampliada ----------
    def _asegurar_recop(self):
        r = getattr(self, "_recop", None)
        if r is None:
            r = self._recop = _Recopilacion()
        return r

    # Criterio Jose 2026-12-18: dardos/canastas 40 tiros
    # confirmados Y 4 partidas completas (ambos); mineria
    # 3:00. Modulo completo deja de recoger datos.
    META_TIROS_CONFIRMADOS = 40
    META_PARTIDAS = 4
    META_MINERIA_S = 180.0
    def _recop_progreso(self):
        pr = getattr(self, "_recop_prog", None)
        if pr is not None:
            return pr
        cfg = getattr(self, "cfg", None) or {}
        guardado = cfg.get("recop_progreso") or {}
        if cfg.get("recop_progreso_version") != PROGRAMA_VERSION:
            guardado = {}
        pr = {}
        for m in ("hoops", "darts", "mineria"):
            g = guardado.get(m) or {}
            pr[m] = {k: int(g.get(k) or 0) for k in
                     ("frames", "tiros", "confirmados",
                      "partidas", "capturas", "bytes",
                      "golpes_ctrl", "drops_vistos")}
        # mineria: tiempo real ya acumulado (recop_tiempos)
        tiempos = getattr(self, "_recop_tiempos", None) or {}
        if not tiempos and cfg.get("recop_tiempos_version") == \
                PROGRAMA_VERSION:
            tiempos = cfg.get("recop_tiempos") or {}
        pr["mineria"]["tiempo_s"] = float(
            tiempos.get("mineria") or 0)
        self._recop_prog = pr
        return pr
    def _recop_progreso_guardar(self, forzar=False):
        ahora = time.time()
        if not forzar and ahora - getattr(
                self, "_recop_prog_guardado_t", 0) < 10:
            return
        self._recop_prog_guardado_t = ahora
        try:
            pr = self._recop_progreso()
            tiempos = getattr(self, "_recop_tiempos", None) or {}
            pr["mineria"]["tiempo_s"] = float(
                tiempos.get("mineria") or
                pr["mineria"].get("tiempo_s") or 0)
            self.cfg["recop_progreso"] = {
                m: dict(v) for m, v in pr.items()}
            self.cfg["recop_progreso_version"] = PROGRAMA_VERSION
            if hasattr(self, "_persistir"):
                self._persistir()
        except Exception:
            pass
    def _recop_contar(self, modulo, campo, n=1):
        if modulo not in ("hoops", "darts", "mineria"):
            return
        try:
            pr = self._recop_progreso()
            pr[modulo][campo] = int(pr[modulo].get(campo) or 0) + n
            self._recop_progreso_guardar()
        except Exception:
            pass
    def _modulo_recop_completo(self, modulo):
        if modulo not in ("darts", "hoops", "mineria"):
            return False
        try:
            cfg = getattr(self, "cfg", None) or {}
            if not (cfg.get("desarrollo") or {}).get("activo"):
                return False
        except Exception:
            return False
        pr = self._recop_progreso().get(modulo) or {}
        if modulo == "mineria":
            tiempos = getattr(self, "_recop_tiempos", None) or {}
            t = max(float(tiempos.get("mineria") or 0),
                    float(pr.get("tiempo_s") or 0))
            return t >= self.META_MINERIA_S
        return (int(pr.get("confirmados") or 0) >=
                self.META_TIROS_CONFIRMADOS and
                int(pr.get("partidas") or 0) >= self.META_PARTIDAS)
    def _recop_todos_completos(self):
        return all(self._modulo_recop_completo(m)
                   for m in ("hoops", "darts", "mineria"))

    def _modulo_de_recop(self, tipo, datos=None):
        datos = datos or {}
        act = datos.get("actividad") or datos.get("modo")
        if act == "mineria":
            return "mineria"
        _t0 = str(tipo).lower()
        if act in ("darts", "hoops"):
            return act
        if any(k in _t0 for k in ("mineria", "mineral",
                                  "xp", "drop", "ctrl", "pico")):
            return "mineria"
        if "cooldown" in _t0 or "banner" in _t0:
            # La evidencia de cooldown no es rutina de mineria
            # aunque se lea minando: si mineria ya junto sus
            # 3 min, no se descarta por modulo completo.
            return act if act in ("darts", "hoops") else None
        if getattr(self, "_mineria_activa", False) and \
                _t0 in ("estado", "clic"):
            return "mineria"
        if act in ("darts", "hoops"):
            return act
        texto = (str(tipo) + " " + str(datos.get("etiqueta") or "")
                 ).lower()
        if "mineria" in texto or "mineral" in texto or \
                "ctrl" in texto or "pico" in texto:
            return "mineria"
        if "darts" in texto or "dardo" in texto:
            return "darts"
        if "hoops" in texto or "canasta" in texto or \
                "balon" in texto:
            return "hoops"
        return getattr(self, "actividad", None)

    def _recop_omitir_modulo_completo(self, tipo, datos=None):
        modulo = self._modulo_de_recop(tipo, datos)
        if not self._modulo_recop_completo(modulo):
            return False
        # Fallos/loop/envio siempre se guardan: son la
        # evidencia de que algo se atasco, no recopilacion
        # rutinaria del modulo ya completo.
        texto = str(tipo).lower()
        if any(k in texto for k in ("fallo", "loop", "parada",
                                     "envio", "whatsapp",
                                     "error", "atasco",
                                     "cooldown", "banner",
                                     "dudoso")):
            return False
        try:
            self._asegurar_recop()._descartar(
                "modulo_completo:" + str(modulo),
                "ya_junto_3min_no_recopila_mas")
        except Exception:
            pass
        return True

    def _recop_registrar(self, tipo, datos=None):
        if self._recop_omitir_modulo_completo(tipo, datos):
            return
        try:
            self._asegurar_recop().registrar(tipo, datos)
        except Exception:
            pass

    def _recop_frame(self, frame, etiqueta, datos=None):
        if self._recop_omitir_modulo_completo(etiqueta, datos):
            return None
        try:
            nombre = self._asegurar_recop().frame(
                frame, etiqueta, datos)
            if nombre:
                _mod_cap = self._modulo_de_recop(
                    etiqueta, datos)
                self._recop_contar(_mod_cap, "capturas")
                _frames = self._asegurar_recop().frames
                if _frames:
                    self._recop_contar(
                        _mod_cap, "bytes",
                        len(_frames[-1].get("jpeg") or b""))
            return nombre
        except Exception:
            return None

    def _recop_congelar(self, motivo, datos=None,
                        min_intervalo_s=0.0):
        if self._recop_omitir_modulo_completo(motivo, datos):
            return None
        try:
            return self._asegurar_recop().congelar(
                motivo, datos, min_intervalo_s)
        except Exception:
            return None

    def _recop_serie(self, nombre, entrada, tope, modulo=None):
        if modulo and self._modulo_recop_completo(modulo):
            try:
                self._asegurar_recop()._descartar(
                    "modulo_completo:" + modulo,
                    "serie_ya_junto_3min")
            except Exception:
                pass
            return
        try:
            self._asegurar_recop().serie(nombre, entrada, tope)
        except Exception:
            pass

    def _recop_fase(self, nombre, t0_perf):
        _mod = ("mineria" if "mineria" in nombre else
                "darts" if "dardos" in nombre else
                "hoops" if "canastas" in nombre else None)
        if _mod and self._modulo_recop_completo(_mod):
            return
        try:
            self._asegurar_recop().fase(
                nombre, (time.perf_counter() - t0_perf) * 1000.0)
        except Exception:
            pass

    def _recop_snapshot(self, motivo=""):
        try:
            ahora = time.time()
            self._asegurar_recop().serie("snapshots", {
                "t": round(ahora, 3), "motivo": motivo,
                "estado": getattr(self, "estado", None),
                "actividad": getattr(self, "actividad", None),
                "cooldown_hasta": {
                    k: round(v - ahora, 1) for k, v in
                    (getattr(self, "cooldown_hasta", {})
                     or {}).items()},
                "cooldown_confirmado": sorted(
                    getattr(self, "cooldown_confirmado", [])
                    or []),
                "intentos": getattr(self, "intentos", {}),
                "sin_confirmar": getattr(
                    self, "sin_confirmar", {}),
                "fps": round(getattr(self, "_fps", 0) or 0, 1),
                "cpu_pct": round(
                    getattr(self, "_cpu_pct", 0) or 0),
                "ventana_juego": getattr(self, "_ventana", None),
                "rect_programa": getattr(
                    self, "_rect_programa", None),
                "solape_px": _solape_interior(
                    getattr(self, "_rect_programa", None),
                    getattr(self, "_ventana", None)),
                "inicio_dardos": bool(
                    getattr(self, "_inicio_dardos", False)),
                "tiro_pendiente": bool(
                    getattr(self, "_tiro_pendiente", None)),
                "viento_dardos": self._viento_estado()
                if hasattr(self, "cfg") else None}, 200)
        except Exception:
            pass

    def _stats_mineria_nuevas(self):
        return {"inicio": time.time(), "ores_total": 0,
                "ores_por_tipo": {}, "tiempo_minando_s": 0.0,
                "minando_desde": None, "xp_inicial": None,
                "xp_actual": None, "xp_total_nivel": None,
                "xp_ganada": None, "xp_lecturas": 0,
                "xp_fallos": 0, "xp_barra_frac": None,
                "xp_ganada_barra": None, "avisos_leidos": 0,
                "avisos_previos": {}, "avisos_recientes": [],
                "ores_avisos_total": 0, "ores_avisos_por_tipo": {},
                "xp_avisos_total": 0, "xp_por_golpe_muestras": [],
                "xp_ultima_lectura": None, "golpes_estimados": 0,
                "por_familia": {}}

    def _selftest(self):
        log("AUTOPRUEBA", python=sys.version.split()[0], plataforma=platform.platform(),
            ejecutable=sys.executable)
        for nombre, modulo in [("cv2", "cv2"), ("numpy", "numpy"), ("Pillow", "PIL"),
                               ("mss", "mss"), ("pynput", "pynput")]:
            try:
                m = importlib.import_module(modulo)
                log("DEPENDENCIA", nombre=nombre, ok=True,
                    version=getattr(m, "__version__", "?"))
            except Exception:
                log("DEPENDENCIA", nombre=nombre, ok=False)
                log_error(f"import {modulo}")
        try:
            import mss
            with getattr(mss, "MSS", mss.mss)() as sct:
                mon = sct.monitors[1]
                log("MONITOR", monitores=len(sct.monitors) - 1, left=mon["left"],
                    top=mon["top"], ancho=mon["width"], alto=mon["height"])
                t0 = time.time(); n = 15
                for _ in range(n):
                    sct.grab(mon)
                dt = time.time() - t0
                log("CAPTURA_FPS", nota="frame_completo_solo_autoprueba_bucle_usa_ROI",
                    frames=n, segundos=f"{dt:.3f}",
                    fps=f"{n / dt:.1f}" if dt > 0 else "?")
        except Exception:
            log_error("autoprueba captura/monitor")

    def _summary(self, motivo):
        s = {k: 0 for k in ("active_s","frames","frames_darts",
             "frames_hoops","det_red","det_dardo","det_platform",
             "det_rim","clicks","test_clicks")}
        s.update(getattr(self, "stats", {}) or {})
        activo = s["active_s"] + (time.time() - self._active_since
                                   if getattr(self, "_active_since", None) else 0.0)
        def pct(det, tot):
            return f"{100.0 * det / tot:.1f}%" if tot else "s/d"
        log("RESUMEN", motivo=motivo, activo_s=f"{activo:.1f}", frames=s["frames"],
            frames_dardos=s["frames_darts"], frames_canastas=s["frames_hoops"],
            det_rojo=f"{s['det_red']}/{s['frames_darts']} ({pct(s['det_red'], s['frames_darts'])})",
            det_dardo=f"{s['det_dardo']}/{s['frames_darts']} ({pct(s['det_dardo'], s['frames_darts'])})",
            det_plataforma=f"{s['det_platform']}/{s['frames_hoops']} ({pct(s['det_platform'], s['frames_hoops'])})",
            det_aro=f"{s['det_rim']}/{s['frames_hoops']} ({pct(s['det_rim'], s['frames_hoops'])})",
            clics=s["clicks"], clics_prueba_habria_dado=s["test_clicks"],
            cpu_pct=f"{getattr(self, '_cpu_pct', 0):.0f}%_de_1_nucleo", fps=f"{getattr(self, '_fps', 0):.1f}")

    def _on_close(self):
        global _cerrando
        if getattr(self, "_cerrado", False):
            return
        self._cerrado = True
        self.running = False
        try:
            self._terminar_mineria("cierre del programa")
        except Exception:
            pass
        self._soltar_mouse()
        try:
            self._persistir()
        except Exception:
            pass
        log("CIERRE")
        self._summary("cierre")
        _cerrando = True
        with _log_lock:
            try:
                _log_fh.flush(); _log_fh.close()
            except Exception:
                pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def _open_log(self):
        log("ABRIR_LOG", ruta=LOG_PATH)
        try:
            if os.name == "nt":
                os.startfile(LOG_PATH)  # noqa: S606 - abrir el log en Windows
            elif sys.platform == "darwin":
                os.system(f'open "{LOG_PATH}"')
            else:
                os.system(f'xdg-open "{LOG_PATH}"')
        except Exception:
            log_error("abrir log")
            messagebox.showinfo("Log", f"El log está en:\n{LOG_PATH}")

    @staticmethod
    def _partida_nueva(modo):
        return {"actividad": modo, "en_curso": False, "desde": None,
                "aciertos": 0, "fallos": 0, "no_observables": 0,
                "bust_miss": 0, "vidas_extra": 0,
                "ultimo_tiro": "—", "terminada_hora": None,
                "origen": None, "como_termino": None}

    def _partida_iniciar(self, modo, origen, forzar_nueva=False):
        pa = getattr(self, "_partidas", None)
        if pa is None:
            pa = self._partidas = {}
        pa = pa.setdefault(modo, self._partida_nueva(modo))
        if pa["en_curso"] and not forzar_nueva:
            return pa
        pa.update(self._partida_nueva(modo))
        pa["en_curso"] = True
        pa["desde"] = time.time()
        # Partida nueva: vidas/Score de la anterior no heredan.
        if modo == "hoops":
            self._hoops_vidas = None
            self._hoops_vidas_t = 0.0
            self._hoops_vidas_leidas_t = 0.0
            (getattr(self, "cfg", None) or {}).pop(
                "hoops_vidas", None)
        self._score_ultimo = None
        self._game_over_sospecha = None
        self._exit_intentos = 0
        if modo == "darts":
            self._darts_rojos_partida = 0
        if hasattr(self, "sin_confirmar"):
            self.sin_confirmar[modo] = 0
        if hasattr(self, "_banner_ilegible_veces"):
            self._banner_ilegible_veces[modo] = 0
        if hasattr(self, "_banner_ilegible_ultimo_t"):
            self._banner_ilegible_ultimo_t.pop(modo, None)
        (getattr(self, "_aviso_bloqueo_hasta", {}) or {}).pop(modo, None)
        (getattr(self, "_terminada_sin_cd", {}) or {}).pop(modo, None)
        pa["origen"] = origen
        log("PARTIDA_INICIADA", actividad=modo, origen=origen,
            nota="conteo de acertadas/falladas y vidas desde aqui")
        return pa

    @staticmethod
    def _vidas_partida(pa):
        """Vidas: manda la lectura de corazones si existe.
        diag-33: pantalla con 4 corazones y el cierre decía 3
        por tope viejo; +1 Life puede pasar de 3."""
        if pa.get("vidas_est") is not None:
            return max(0, min(9, int(pa["vidas_est"])))
        return max(0, min(9, 3 - pa.get("fallos", 0)
                          + pa.get("vidas_extra", 0)))

    def _partida_cerrar(self, modo, como):
        pa = getattr(self, "_partidas", None)
        if pa is None:
            pa = self._partidas = {}
        pa = pa.setdefault(modo, self._partida_nueva(modo))
        # Rearmar recogida previa aunque la partida no constara
        # en curso: dardos -> canastas tambien recoge antes.
        self._ores_previos_hecho = False
        self._ores_previos_revisado = False
        self._ores_previos_inv_intentos = 0
        if not pa["en_curso"]:
            # Ya cerrada (o nunca empezo): un segundo cierre no
            # suma otra partida al criterio 40Y4 ni duplica el
            # historial. Antes, con aciertos/fallos, recontaba.
            return pa
        pa["en_curso"] = False
        if hasattr(self, "_banner_ilegible_veces"):
            self._banner_ilegible_veces[modo] = 0
        if modo == "hoops":
            self._hoops_vidas = None
            self._hoops_vidas_t = 0.0
            self._hoops_vidas_leidas_t = 0.0
        if hasattr(self, "_banner_ilegible_ultimo_t"):
            self._banner_ilegible_ultimo_t.pop(modo, None)
        if hasattr(self, "sin_confirmar"):
            self.sin_confirmar[modo] = 0
        if modo == "darts":
            self._darts_rojos_partida = 0
            self._asegurar_viento()
            self._darts_bust_activo = None
            self._darts_life_activo = None
            self.cfg["darts_bust_activo"] = None
            self.cfg["darts_life_activo"] = None
            self._viento_gen = getattr(self, "_viento_gen", 0) + 1
        self._score_ultimo = None
        self._game_over_sospecha = None
        if str(como).startswith("Game over"):
            # diag-63240a1a: cerraba con vidas_est=1 y parecia
            # salida con una vida; el ultimo fallo la gasto.
            pa["vidas_est"] = 0
        pa["terminada_hora"] = datetime.datetime.now().strftime("%H:%M")
        pa["como_termino"] = como
        if not hasattr(self, "_ultima_partida_fin_t"):
            self._ultima_partida_fin_t = {}
        self._ultima_partida_fin_t[modo] = time.time()
        if not hasattr(self, "_historial_partidas"):
            self._historial_partidas = []
        # Criterio Jose: 4 partidas COMPLETAS. Salir por atasco
        # (EXIT) no es partida completa y no suma; Game over si,
        # aunque sus tiros quedaran no_observables (el 40 de
        # confirmados es el otro criterio, separado).
        if str(como).startswith("Game over") and (
                pa.get("aciertos") or pa.get("fallos") or
                pa.get("no_observables")):
            self._recop_contar(modo, "partidas")
            self._recop_progreso_guardar(forzar=True)
        self._ores_previos_hecho = False
        self._historial_partidas.insert(0, dict(pa))
        del self._historial_partidas[12:]
        log("PARTIDA_CERRADA", actividad=modo,
            aciertos=pa["aciertos"], fallos=pa["fallos"],
            vidas=App._vidas_partida(pa), como=como)
        return pa

    def _texto_partida(self, modo):
        pa = self._partidas.get(modo) or self._partida_nueva(modo)
        nombre = "DARDOS" if modo == "darts" else "CANASTAS"
        if pa["en_curso"]:
            cab = "%s   EN CURSO" % nombre
        elif pa["terminada_hora"]:
            cab = "%s   terminada %s" % (nombre, pa["terminada_hora"])
        else:
            cab = "%s   sin partida en esta sesión" % nombre
        vidas = App._vidas_partida(pa)
        corazones = "♥" * vidas + "♡" * (3 - vidas)
        if not pa["en_curso"] and not pa["terminada_hora"]:
            vidas_txt = "Vidas: — (sin partida)"
        else:
            vidas_txt = ("Vidas estimadas: %s (%d de 3, por "
                         "fallos contados)" % (corazones, vidas))
        score_ult = getattr(self, "_score_ultimo", None) or {}
        if (pa["en_curso"] or pa["terminada_hora"]) and \
                score_ult.get("valor") is not None:
            score_txt = "Score del juego: %s (leído)" % (
                score_ult["valor"],)
        else:
            score_txt = "Score del juego: sin leer"
        objetivo = (self._texto_modelo_dardos()
                    if modo == "darts" else
                    self._texto_modelo_hoops())
        # El score del juego NO se lee: no disfrazar los aciertos
        # contados de score. Vidas = estimadas de fallos contados;
        # un tiro sin ver no descuenta ni suma.
        return ("%s\nAciertos contados: %d · Fallos contados: %d"
                " · Sin ver: %d\n"
                "%s\n%s\n"
                "%s\nÚltimo tiro: %s" % (
                    cab, pa["aciertos"], pa["fallos"],
                    pa.get("no_observables", 0),
                    score_txt, vidas_txt,
                    objetivo, pa["ultimo_tiro"]))

    def _texto_historial(self):
        if not self._historial_partidas:
            return ("Hora  Juego  Acert.  Fall.  Sin ver  "
                    "Vidas est.  Cómo terminó\n"
                    "— aún ninguna partida terminada en esta sesión —")
        lineas = ["Hora  Juego  Acert.  Fall.  Sin ver  "
                  "Vidas est.  Cómo terminó"]
        for pa in self._historial_partidas[:5]:
            lineas.append("%s  %s  %d  %d  %d  %d  %s" % (
                pa["terminada_hora"] or "--:--",
                "Dardos" if pa["actividad"] == "darts" else "Canastas",
                pa["aciertos"], pa["fallos"],
                pa.get("no_observables", 0),
                App._vidas_partida(pa),
                pa["como_termino"] or "—"))
        return "\n".join(lineas)

    def _build_ui(self):
        # Mockup aprobado Jose 2026-12-18, 100%: oscuro, mitad
        # izquierda automatica, datos por modulo. Criterio:
        # 40 confirmados Y 4 partidas; mineria 3:00.
        BG="#0d1117"; CARD="#161c26"; BORDE="#374150"
        TXT="#e6edf3"; MUT="#8c96a5"; AZUL="#38bdf8"
        self.root.configure(bg=BG)
        estilo=ttk.Style(self.root)
        try: estilo.theme_use("clam")
        except Exception: pass
        estilo.configure("TFrame",background=BG)
        estilo.configure("TLabel",background=BG,foreground=TXT,
                         font=("Segoe UI",10))
        estilo.configure("Tarjeta.TFrame",background=CARD)
        estilo.configure("Tarjeta.TLabel",background=CARD,
                         foreground=TXT,font=("Segoe UI",10))
        estilo.configure("TCheckbutton",background=CARD,
                         foreground=TXT,font=("Segoe UI",11,"bold"))
        estilo.map("TCheckbutton",background=[("active",CARD)])
        estilo.configure("TButton",background="#232b38",
                         foreground=TXT,bordercolor="#4b5564",
                         relief="flat",padding=(10,5),
                         font=("Segoe UI",10,"bold"))
        estilo.map("TButton",background=[("active","#2b3648"),
                   ("pressed","#334155")])
        estilo.configure("TEntry",fieldbackground="#0a0e14",
                         foreground=TXT,bordercolor="#46505f",
                         font=("Segoe UI",10))
        lienzo=tk.Canvas(self.root,highlightthickness=0,bg=BG)
        barra=ttk.Scrollbar(self.root,orient="vertical",
                            command=lienzo.yview)
        lienzo.configure(yscrollcommand=barra.set)
        self._barra_ventana=barra
        lienzo.pack(side="left",fill="both",expand=True)
        f=tk.Frame(lienzo,bg=BG,padx=16,pady=4)
        ventana_id=lienzo.create_window((0,0),window=f,anchor="nw")
        def _al_redimensionar(evento):
            lienzo.itemconfigure(ventana_id,width=evento.width)
            lienzo.configure(scrollregion=lienzo.bbox("all"))
            self._ajustar_barra_ventana()
            for item in getattr(self,"_etiquetas_wrap",[]):
                etiqueta,fraccion=(item if isinstance(item,tuple)
                                   else (item,1.0))
                try: etiqueta.configure(wraplength=max(
                    160,int(evento.width*fraccion)-56))
                except Exception: pass
        lienzo.bind("<Configure>",_al_redimensionar)
        f.bind("<Configure>",lambda e: lienzo.configure(
            scrollregion=lienzo.bbox("all")))
        self.root.bind_all("<MouseWheel>",lambda e:
            lienzo.yview_scroll(-1 if e.delta>0 else 1,"units"))
        self._lienzo=lienzo; self._etiquetas_wrap=[]
        def tarjeta(padre,bg=CARD,borde=BORDE):
            return tk.Frame(padre,bg=bg,bd=0,
                            highlightbackground=borde,
                            highlightthickness=1)
        def lab(padre,texto="",var=None,size=10,color=TXT,
                bold=False,bg=BG):
            kw=dict(bg=bg,fg=color,anchor="w",justify="left",font=("Segoe UI",size,
                    "bold" if bold else "normal"))
            if var is not None: kw["textvariable"]=var
            else: kw["text"]=texto
            return tk.Label(padre,**kw)
        cab=tk.Frame(f,bg=BG); cab.pack(fill="x")
        lab(cab,"IdleOn minijuegos",size=24,bold=True).pack(side="left")
        lab(cab,"v"+PROGRAMA_VERSION,size=12,color=AZUL,
            bold=True).pack(side="left",padx=(14,10))
        self.corrida_label=tk.StringVar(value="● EN PAUSA")
        self.corrida_widget=lab(cab,var=self.corrida_label,
            size=12,color="#fbbf24",bold=True)
        self.corrida_widget.pack(side="left")
        self.sesion_label=tk.StringVar(value="sesión 00:00:00")
        lab(cab,var=self.sesion_label,size=11,color=MUT).pack(side="right")
        self.estado_label=tk.StringVar(value="Estado: en pausa")
        lab(f,var=self.estado_label,size=12).pack(anchor="w",pady=(4,0))
        self.origen_label=tk.StringVar(
            value="Ventana: mitad izquierda · juego acomodado "
                  "a la derecha · sin taparlo")
        lab(f,var=self.origen_label,size=10,color=MUT).pack(anchor="w")
        # status interno (no sale en mockup: va a Funcionamiento)
        self._etiquetas_wrap.append(lab(f,var=self.status,size=1,color=BG))
        opc=tarjeta(f); opc.pack(fill="x",pady=(6,0))
        fila1=tk.Frame(opc,bg=CARD); fila1.pack(fill="x",padx=10,pady=6)
        for valor,texto in CHECKS_HACER.items():
            ttk.Checkbutton(fila1,text=texto,
                variable=self.checks_hacer[valor]).pack(side="left",padx=6)
        ttk.Checkbutton(fila1,text="Modo desarrollo",
            variable=self.check_desarrollo).pack(side="left",padx=10)
        ttk.Entry(fila1,textvariable=self.chat_whatsapp,
                  width=14).pack(side="right")
        lab(fila1,"Chat:",size=10,color=MUT,bg=CARD).pack(
            side="right",padx=(8,4))
        self.dev_label=tk.StringVar(value="")
        cab2=tk.Frame(f,bg=BG); cab2.pack(fill="x",pady=(6,1))
        lab(cab2,"DATOS RECOPILADOS POR MÓDULO",size=15,
            color="#fbbf24",bold=True).pack(side="left")
        lab(cab2,"meta por módulo ↓",size=10,color=MUT).pack(side="right")
        self._mod_ui={}
        modulos=[("hoops","CANASTAS","#fb923c",
                  ["Frames","Tiros","Confirmados","Partidas",
                   "Capturas","Datos"]),
                 ("darts","DARDOS","#4ade80",
                  ["Frames","Tiros","Confirmados","Partidas",
                   "Capturas","Datos"]),
                 ("mineria","MINAR/TALAR","#38bdf8",
                  ["Recurso/hora","Exp/hora","Recogidos",
                   "Exp ganada","Tiempo","Velocidad","Datos"])]
        for modo,nombre,acento,cols in modulos:
            card=tarjeta(f); card.pack(fill="x",pady=2)
            tk.Frame(card,bg=acento,width=6).pack(side="left",fill="y")
            cuerpo=tk.Frame(card,bg=CARD)
            cuerpo.pack(side="left",fill="both",expand=True,
                        padx=12,pady=4)
            fila=tk.Frame(cuerpo,bg=CARD); fila.pack(fill="x")
            lab(fila,nombre,size=14,bold=True,bg=CARD).pack(side="left")
            main=tk.StringVar(value="—")
            lab(fila,var=main,size=12,color=acento,bold=True,
                bg=CARD).pack(side="left",padx=18)
            pct=tk.StringVar(value="0%")
            bar=tk.Canvas(fila,width=250,height=18,bg="#05080c",
                          highlightthickness=0)
            bar.pack(side="right")
            lab(fila,var=pct,size=11,color=acento,bold=True,
                bg=CARD).pack(side="right",padx=(0,10))
            nota=tk.StringVar(value="")
            nota_w=lab(cuerpo,var=nota,size=9,color="#4ade80",
                       bold=True,bg=CARD)
            grilla=tk.Frame(cuerpo,bg=CARD); grilla.pack(fill="x",pady=(2,0))
            vars_cols=[]
            for i,titulo in enumerate(cols):
                grilla.columnconfigure(i,weight=1)
                celda=tk.Frame(grilla,bg=CARD)
                celda.grid(row=0,column=i,sticky="w")
                lab(celda,titulo,size=9,color=MUT,bg=CARD).pack(anchor="w")
                v=tk.StringVar(value="0"); vars_cols.append(v)
                if modo=="mineria" and titulo=="Velocidad":
                    # mockup: [-] 0.50 s [+] entre Tiempo y Datos
                    fila_v=tk.Frame(celda,bg=CARD)
                    fila_v.pack(anchor="w")
                    estilo=dict(bg="#232b38",fg="#7dd3fc",
                        activebackground="#2d3a4d",
                        activeforeground="#7dd3fc",relief="solid",
                        bd=1,highlightbackground="#7dd3fc",
                        highlightthickness=1,width=2,
                        font=("Segoe UI",14,"bold"),padx=2,pady=0)
                    tk.Button(fila_v,text="−",command=lambda:
                        self._mineria_ajustar_velocidad(-1),
                        **estilo).pack(side="left")
                    lab(fila_v,var=v,size=13,bold=True,
                        bg=CARD).pack(side="left",padx=4)
                    tk.Button(fila_v,text="+",command=lambda:
                        self._mineria_ajustar_velocidad(1),
                        **estilo).pack(side="left")
                    self._velocidad_mineria_label=v
                else:
                    lab(celda,var=v,size=14,bold=True,
                        bg=CARD).pack(anchor="w")
            self._mod_ui[modo]={"main":main,"pct":pct,"bar":bar,
                "acento":acento,"cols":vars_cols,"nota":nota,
                "nota_w":nota_w,"grilla":grilla}
        envio=tarjeta(f,bg="#0a281c",borde="#227046")
        envio.pack(fill="x",pady=(6,3))
        self.envio_label=tk.StringVar(
            value="ENVÍO al completar los 3 módulos")
        lab(envio,var=self.envio_label,size=11,color="#86efac",
            bold=True,bg="#0a281c").pack(side="left",padx=12,pady=6)
        lab(envio,"atasco: manda ya",size=10,color="#86efac",
            bg="#0a281c").pack(side="right",padx=12)
        lab(f,"Dardos/Canastas: 40 tiros confirmados Y 4 "
              "partidas completas, ambos criterios.  Minería: 3:00.",
            size=10,color="#c8d2dc").pack(anchor="w")
        lab(f,"Módulo completo = deja de recoger datos.  "
              "Velocidad minería: + mina más rápido, − más lento.",
            size=10,color="#c8d2dc").pack(anchor="w")
        lab(f,"Cooldowns (leídos del banner)",size=13,bold=True).pack(
            anchor="w",pady=(6,2))
        cd_f=tk.Frame(f,bg=BG); cd_f.pack(fill="x")
        cd_f.columnconfigure(0,weight=1); cd_f.columnconfigure(1,weight=1)
        self.cd_darts=tk.StringVar(value="Dardos sin leer")
        self.cd_hoops=tk.StringVar(value="Canastas sin leer")
        self._cd_ui={}; self._cd_widgets=[]
        for col,(modo,nombre) in enumerate(
                (("hoops","Canastas"),("darts","Dardos"))):
            card=tarjeta(cd_f)
            card.grid(row=0,column=col,sticky="nsew",
                      padx=(0,5) if col==0 else (5,0))
            fila=tk.Frame(card,bg=CARD)
            fila.pack(fill="x",padx=12,pady=(6,0))
            lab(fila,nombre,size=12,bold=True,bg=CARD).pack(side="left")
            grande=tk.StringVar(value="SIN LEER")
            gw=lab(fila,var=grande,size=15,color=MUT,bold=True,bg=CARD)
            gw.pack(side="right")
            sub=tk.StringVar(value="sin leer aún")
            lab(card,var=sub,size=9,color=MUT,bg=CARD).pack(
                anchor="w",padx=12,pady=(0,6))
            self._cd_ui[modo]={"grande":grande,"sub":sub,
                               "grande_w":gw}
        pa_f=tk.Frame(f,bg=BG); pa_f.pack(fill="x",pady=(6,0))
        pa_f.columnconfigure(0,weight=1); pa_f.columnconfigure(1,weight=1)
        self.partida_darts=tk.StringVar(value="")
        self.partida_hoops=tk.StringVar(value="")
        self._partida_cards=[]
        self.ultima_label=tk.StringVar(value="— sin partida aún —")
        self.mineria_ahora_label=tk.StringVar(value="—")
        for col,(titulo,var) in enumerate((
                ("ÚLTIMA PARTIDA",self.ultima_label),
                ("MINAR/TALAR AHORA",self.mineria_ahora_label))):
            card=tarjeta(pa_f,bg="#121e30",borde="#2d5078")
            card.grid(row=0,column=col,sticky="nsew",
                      padx=(0,5) if col==0 else (5,0))
            lab(card,titulo,size=11,color="#93c5fd",bold=True,
                bg="#121e30").pack(anchor="w",padx=12,pady=(6,1))
            lab(card,var=var,size=10,bg="#121e30").pack(
                anchor="w",padx=12,pady=(0,6))
        self.historial_label=tk.StringVar(value="")
        self.ctrl_label=tk.StringVar(value="")
        self.stats_label=tk.StringVar(value="")
        self.ores_label=tk.StringVar(value="—")
        self.ores_hora_label=tk.StringVar(value="—")
        self.xp_label=tk.StringVar(value="—")
        self.xp_hora_label=tk.StringVar(value="—")
        self.tiempo_label=tk.StringVar(value="0:00")
        btns=tk.Frame(f,bg=BG); btns.pack(anchor="w",pady=(6,1))
        ttk.Button(btns,text="Iniciar / Pausar (F8)",
                   command=self.toggle).pack(side="left",padx=2)
        ttk.Button(btns,text="Detener (F9)",
                   command=self.stop).pack(side="left",padx=2)
        ttk.Button(btns,text="Crear diagnóstico",
                   command=self.create_diagnostic).pack(side="left",padx=2)
        self.btn_actualizar=ttk.Button(btns,text="Actualizar",
                   command=self._actualizar_manual)
        self.btn_actualizar.pack(side="left",padx=2)
        self.btn_probar_envio=ttk.Button(btns,text="Probar envío",
                   command=self._probar_envio)
        self.btn_probar_envio.pack(side="left",padx=2)
        self.diag_check=tk.StringVar(value="")
        self.diag_check_label=lab(f,var=self.diag_check,size=10,
                                  color="#4ade80",bold=True)
        self.diag_check_label.pack(anchor="w",pady=(1,4))
        sal_f=tk.Frame(f,bg=BG); sal_f.pack(fill="both",expand=True)
        self.salidas={}
        for col,(clase,titulo,color) in enumerate((
                ("funcionamiento","FUNCIONAMIENTO","#38bdf8"),
                ("errores","ERRORES","#f87171"),
                ("logros","LOGROS","#fbbf24"))):
            sal_f.columnconfigure(col,weight=1)
            marco=tarjeta(sal_f,bg="#141a24")
            marco.grid(row=0,column=col,sticky="nsew",
                       padx=(0,5) if col==0 else (5,0) if col==2 else 5)
            lab(marco,titulo,size=9,color=color,bold=True,
                bg="#141a24").pack(anchor="w",padx=10,pady=(4,0))
            texto=tk.Text(marco,height=2,width=34,wrap="word",
                font=("Segoe UI",9),bg="#141a24",fg="#c8d2dc",
                bd=0,highlightthickness=0,padx=10,pady=4,
                state="disabled")
            texto.tag_configure("clase",foreground="#c8d2dc")
            texto.pack(fill="both",expand=True)
            self.salidas[clase]=texto
        self.salida=self.salidas["funcionamiento"]
        for clase,linea in _salida_lineas[-120:]:
            self._salida_agregar(linea+"\n",clase)
        _salida_oyentes.append(lambda linea,clase="funcionamiento":
            self.root.after(0,self._salida_agregar,linea,clase))
        self.health_labels={}; self.vars={}
        self.fps_label=lab(f,"",size=1,color=BG)
        self._actualizar_check_diagnostico()
        self.root.after(1000,self._revisar_check_diagnostico)
        self.root.update_idletasks()
        self._contenido_ventana=f; self._lienzo_id=ventana_id
        _area0=_area_trabajo(self.root.winfo_screenwidth(),
                             self.root.winfo_screenheight())
        _juego0,_hwnd0=_rect_juego_actual()
        if _juego0:
            self._ventana,self._ventana_hwnd=_juego0,_hwnd0
        (w,h,gx,gy),_jn,_modo0=_acomodo_sin_solape(_juego0,_area0)
        # Jose 2026-12-18: "Que la ventana no se mueva una vez
        # que yo la acomode". Si ya la acomodo a mano (guardado
        # en calibracion.json), se abre ahi y el acomodo
        # automatico mitad izquierda/derecha ya no la toca,
        # ni al juego. Sin acomodo manual guardado, arranque
        # normal del mockup.
        _manual=_ventana_manual_guardada(self.cfg,_area0)
        self._ventana_manual=bool(_manual)
        self._juego_manual=_juego_manual_guardado(self.cfg)
        self._ventana_esperada=None
        self._ventana_programatica_hasta=0.0
        self._juego_rect_impuesto=None
        self._juego_programatico_hasta=0.0
        if _manual:
            gx,gy,w,h=_manual
        self._rect_programa=(gx,gy,w,h)
        if not self._acomodo_manual():
            self.root.after(350,lambda: self._colocar_ventana_frente(
                "arranque"))
        lienzo.itemconfigure(ventana_id,width=max(320,w-8))
        self.root.minsize(min(420,w),min(340,h))
        self._geometry_programa(w,h,gx,gy)
        self._ventana_guardada=(w,h)
        self._ventana_guardar_despues=None
        self.root.bind("<Configure>",self._al_cambiar_tamano)
        self.root.after(600,self._crecer_ventana_si_falta)
        self.root.after(300,self._ajustar_barra_ventana)
        self._ajustar_barra_ventana()
        log("VENTANA",abierta="%dx%d+%d+%d"%(w,h,gx,gy),
            pantalla="%dx%d"%(self.root.winfo_screenwidth(),
                              self.root.winfo_screenheight()),
            nota=("acomodada por Jose: no se mueve"
                  if self._acomodo_manual() else
                  "mitad izquierda automatica, juego a la derecha"))

    def _actualizar_mockup(self, ahora):
        """Tarjetas del mockup con datos reales (sin inventar)."""
        try:
            pr=self._recop_progreso()
            tiempos=getattr(self,"_recop_tiempos",None) or {}
            for modo in ("hoops","darts"):
                ui=self._mod_ui[modo]; v=pr.get(modo) or {}
                conf=int(v.get("confirmados") or 0)
                part=int(v.get("partidas") or 0)
                completo=self._modulo_recop_completo(modo)
                ui["main"].set("%d/40 conf. · %d/4 partidas"
                               %(min(40,conf),min(4,part)))
                pct=min(1.0,(min(40,conf)/40+min(4,part)/4)/2)
                ui["pct"].set("COMPLETO" if completo
                              else "%d%%"%round(pct*100))
                ui["nota"].set("✓ ya no recoge datos"
                               if completo else "")
                if completo and not ui["nota_w"].winfo_ismapped():
                    ui["nota_w"].pack(anchor="w",
                                       before=ui["grilla"])
                elif not completo and ui["nota_w"].winfo_ismapped():
                    ui["nota_w"].pack_forget()
                vals=["{:,}".format(int(v.get("frames") or 0)),
                      str(int(v.get("tiros") or 0)),
                      "%d/40"%min(40,conf),"%d/4"%min(4,part),
                      str(int(v.get("capturas") or 0)),
                      "%.1f MB"%((v.get("bytes") or 0)/1048576)]
                for var,val in zip(ui["cols"],vals): var.set(val)
                bar=ui["bar"]; bar.delete("all")
                if pct>0:
                    _bw=max(60,bar.winfo_width() or 250)
                    bar.create_rectangle(
                        0,0,max(18,_bw*pct),18,
                        fill=ui["acento"],outline="")
            ui=self._mod_ui["mineria"]; v=pr.get("mineria") or {}
            tm=float(tiempos.get("mineria") or
                     v.get("tiempo_s") or 0)
            completo=self._modulo_recop_completo("mineria")
            ui["main"].set("%d:%02d / 3:00"
                           %(int(min(180,tm))//60,
                             int(min(180,tm))%60))
            pct=min(1.0,tm/180.0)
            ui["pct"].set("COMPLETO" if completo
                          else "%d%%"%round(pct*100))
            ui["nota"].set("✓ ya no recoge datos" if completo else "")
            if completo and not ui["nota_w"].winfo_ismapped():
                ui["nota_w"].pack(anchor="w",before=ui["grilla"])
            elif not completo and ui["nota_w"].winfo_ismapped():
                ui["nota_w"].pack_forget()
            tasas=_tasas_mineria(
                getattr(self,"_stats_mineria",None) or {},ahora)
            vals=[("{:,.0f}".format(tasas["ores_hora"])
                   if tasas["ores_hora"] is not None else "—"),
                  ("{:,}".format(tasas["xp_hora"])
                   if tasas["xp_hora"] is not None else "—"),
                  ("{:,}".format(tasas["ores_total"])
                   if tasas["tiempo_minando_s"]>0 else "—"),
                  ("{:,}".format(tasas["xp_ganada"])
                   if tasas["xp_ganada"] is not None else "—"),
                  "%d:%02d"%(int(tm)//60,int(tm)%60),
                  "%.2f s"%(getattr(self,"_ctrl_intervalo",0.5)
                             if getattr(self,"_cal",None)
                             else self._mineria_intervalo_base()),
                  "%.1f MB"%((v.get("bytes") or 0)/1048576)]
            for var,val in zip(ui["cols"],vals): var.set(val)
            bar=ui["bar"]; bar.delete("all")
            if pct>0:
                _bw=max(60,bar.winfo_width() or 250)
                bar.create_rectangle(0,0,max(18,_bw*pct),18,
                                     fill=ui["acento"],outline="")
            self.envio_label.set(
                "ENVÍO al completar los 3 módulos"
                +(" · completo" if self._recop_todos_completos()
                  else ""))
            self.dev_label.set(self._texto_criterio_envio())
            for modo in ("hoops","darts"):
                ui=self._cd_ui[modo]
                estado=self._cd_estado.get(modo) or {}
                pa=self._partidas.get(modo) or {}
                if pa.get("en_curso"):
                    ui["grande"].set("EN PARTIDA")
                    ui["grande_w"].configure(fg="#38bdf8")
                    ui["sub"].set("jugando ahora")
                elif estado.get("tipo")=="cooldown":
                    falta=float(estado.get("hasta",0))-ahora
                    if falta>0:
                        ui["grande"].set("%02d:%02d"
                            %(int(falta)//60,int(falta)%60))
                        ui["grande_w"].configure(fg="#fb923c")
                        ui["sub"].set(
                            "banner leído: %d s"%round(falta)
                            if estado.get("confirmado") else
                            "tiempo sin leer del banner · "
                            "reintento en %d s"%round(falta))
                    else:
                        ui["grande"].set("VENCIDO")
                        ui["grande_w"].configure(fg="#fbbf24")
                        ui["sub"].set("sin confirmar en pantalla aún")
                elif estado.get("tipo")=="listo":
                    ui["grande"].set("LISTO")
                    ui["grande_w"].configure(fg="#4ade80")
                    ui["sub"].set("sin cooldown · datos completos"
                        if self._modulo_recop_completo(modo)
                        else "sin cooldown visto al comprobar")
                else:
                    ui["grande"].set("SIN LEER")
                    ui["grande_w"].configure(fg="#8c96a5")
                    ui["sub"].set("sin leer aún")
            hist=getattr(self,"_historial_partidas",[]) or []
            en_curso=[pa for pa in
                      (getattr(self,"_partidas",{}) or {}).values()
                      if pa.get("en_curso")]
            pa=(en_curso[0] if en_curso else
                hist[0] if hist else None)
            if pa:
                nombre=("DARDOS" if pa.get("actividad")=="darts"
                        else "CANASTAS")
                score=(getattr(self,"_score_ultimo",None)
                       or {}).get("valor")
                self.ultima_label.set(
                    "%s · Score %s · Vidas %d\n"
                    "Aciertos %d · Fallos %d · Último: %s"
                    %(nombre,score if score is not None
                      else "sin leer",
                      App._vidas_partida(pa),
                      pa.get("aciertos",0),pa.get("fallos",0),
                      pa.get("ultimo_tiro","—")))
            tasas=_tasas_mineria(self._stats_mineria,ahora)
            def _fmt(v):
                return "{:,}".format(v) if v is not None else "—"
            _perfil_ui = self._perfil_actual() or {}
            _fam_ui = _familia_recurso(getattr(
                self, "_recurso_actual", None))
            _act_ui = ACTIVIDADES_RECOLECCION.get(
                _fam_ui, {}).get("etiqueta", "Sin detectar")
            _cal_ui = _perfil_ui.get("cal") or {}
            _fila_ui = (_cal_ui.get("tabla") or {}).get(
                str(_cal_ui.get("elegido"))) or {}
            _golpes_ui = _fila_ui.get("impactos_s")
            self.mineria_ahora_label.set(
                "%s · %s · aprendizaje %d%%\n"
                "%s recurso/hora · %s Exp/hora · recogidos %s\n"
                "Exp %s · golpes %s/s · Ctrl optimo %.2f s"
                %(_act_ui,
                  getattr(self, "_recurso_actual", None)
                  or "recurso sin leer",
                  round(_confianza_perfil(_perfil_ui) * 100),
                  _fmt(round(tasas["ores_hora"]))
                  if tasas["ores_hora"] is not None else "—",
                  _fmt(tasas["xp_hora"]),
                  _fmt(tasas["ores_total"])
                  if tasas["tiempo_minando_s"]>0 else "—",
                  _fmt(tasas["xp_ganada"]),
                  ("%.2f" % _golpes_ui
                   if _golpes_ui is not None else "—"),
                  self._mineria_intervalo_base()))
        except Exception as e:
            self._error_ui_una_vez("mockup", e)

    def _error_ui_una_vez(self, donde, e):
        # Refresco de ventana roto = mockup congelado en silencio;
        # se anota una vez por error distinto, sin inundar el log.
        clave = (donde, type(e).__name__, str(e)[:120])
        vistos = getattr(self, "_errores_ui_vistos", None)
        if vistos is None:
            vistos = self._errores_ui_vistos = set()
        if clave not in vistos:
            vistos.add(clave)
            log("ERROR", contexto="refresco ventana " + donde,
                detalle="%s: %s" % (type(e).__name__, e),
                nota="la ventana puede quedar sin actualizar; "
                     "el bucle de juego sigue")

    def _ajustar_barra_ventana(self):
        """Barra de scroll solo si el contenido no cabe."""
        try:
            f = self._contenido_ventana
            alto_contenido = f.winfo_reqheight()
            alto_visible = self._lienzo.winfo_height()
            barra = self._barra_ventana
            if alto_contenido > alto_visible + 4:
                if not barra.winfo_ismapped():
                    barra.pack(side="right", fill="y")
            elif barra.winfo_ismapped():
                barra.pack_forget()
        except Exception:
            pass

    def _crecer_ventana_si_falta(self):
        """Si el contenido creció (textos de estado/desarrollo)
        y la ventana quedó corta, crecer hasta mostrarlo todo,
        sin pasar del 96% de la pantalla. No pelea si Jose la
        achicó a mano hace poco."""
        if self._enviando() or self._acomodo_manual():
            # Acomodada por Jose: ni crecer ni mover; si no
            # cabe el contenido, la barra de scroll lo muestra.
            self._ajustar_barra_ventana()
            return
        try:
            f = self._contenido_ventana
            self.root.update_idletasks()
            req_w = max(self.root.winfo_width(),
                        f.winfo_reqwidth() + 8)
            req_h = f.winfo_reqheight() + 8
            w, h = self.root.winfo_width(), self.root.winfo_height()
            if req_h <= h + 4 and req_w <= w + 4:
                self._ajustar_barra_ventana()
                return
            # Crecer SOLO dentro del hueco sin tapar el juego:
            # antes esto la regresaba a la mitad izquierda cada
            # 5 s y quedaba por arriba del juego (Jose).
            area = _area_trabajo(self.root.winfo_screenwidth(),
                                 self.root.winfo_screenheight())
            juego, _hw = _rect_juego_actual()
            (mw, mh, gx, gy), _jn, _modo = _acomodo_sin_solape(
                juego or getattr(self, "_ventana", None), area)
            nw, nh = min(req_w, mw), min(req_h, mh)
            nw, nh = max(nw, min(w, mw)), max(nh, min(h, mh))
            _pos_actual = (self.root.winfo_rootx(),
                           self.root.winfo_rooty(), w, h)
            if juego and _solape(_pos_actual, juego) == 0:
                gx, gy = _pos_actual[0], _pos_actual[1]
            if (nw, nh) != (w, h) or abs(
                    self.root.winfo_rootx() - gx) > 16 or abs(
                    self.root.winfo_rooty() - gy) > 40:
                self._ventana_guardada = (nw, nh)
                self._rect_programa = (gx, gy, nw, nh)
                self._geometry_programa(nw, nh, gx, gy)
                log("VENTANA", nota="creció sin tapar el juego",
                    abierta="%dx%d+%d+%d" % (nw, nh, gx, gy),
                    contenido="%dx%d" % (req_w, req_h))
            self.root.after(400, self._ajustar_barra_ventana)
        except Exception:
            pass

    def _acomodo_manual(self):
        """True si Jose ya acomodo a mano la ventana del
        programa o la del juego: desde ahi el programa no
        mueve ninguna de las dos (Jose 2026-12-18)."""
        return bool(getattr(self, "_ventana_manual", False)
                    or getattr(self, "_juego_manual", False))

    def _geometry_programa(self, w, h, x, y):
        """Mueve la ventana DEL PROGRAMA por decision propia,
        marcando el rect esperado para que el <Configure>
        resultante no se confunda con un acomodo de Jose."""
        self._ventana_esperada = (int(x), int(y), int(w), int(h))
        self._ventana_programatica_hasta = time.time() + 0.4
        self._rect_programa = self._ventana_esperada
        self._ventana_guardada = (int(w), int(h))
        self.root.geometry("%dx%d+%d+%d" % (w, h, x, y))

    def _al_cambiar_tamano(self, evento):
        if evento.widget is not self.root:
            return
        w, h = evento.width, evento.height
        if w <= 200 or h <= 200:
            return                      # minimizada/cierre
        try:
            if self.root.state() == "iconic":
                return
        except Exception:
            pass
        rect = (int(evento.x), int(evento.y), int(w), int(h))
        esperado = getattr(self, "_ventana_esperada", None)
        if _rects_cercanos(rect, esperado):
            # Nuestro propio acomodo (o el mismo sitio): no es
            # Jose moviendola.
            self._rect_programa = rect
            self._ventana_guardada = (w, h)
            return
        if time.time() < getattr(
                self, "_ventana_programatica_hasta", 0):
            # Eco de una geometria nuestra: no marcar manual
            # todavia y NO adoptar el rect como esperado; si
            # era Jose moviendola justo despues, la revision
            # periodica lo detecta al pasar la supresion.
            return
        self._marcar_ventana_manual(rect)

    def _marcar_ventana_manual(self, rect):
        # Jose la movio/redimensiono a mano: desde ahora no se
        # mueve sola, y el sitio queda guardado para reabrir
        # ahi. Se guarda con debounce (arrastrar dispara
        # decenas de Configure).
        w, h = rect[2], rect[3]
        primera = not getattr(self, "_ventana_manual", False)
        self._ventana_manual = True
        self._ventana_esperada = rect
        self._rect_programa = rect
        self._ventana_guardada = (w, h)
        self._ventana_pendiente = rect
        if primera:
            log("VENTANA", nota="acomodada por Jose: ya no "
                "se mueve sola", programa="%dx%d+%d+%d"
                % (w, h, rect[0], rect[1]))
        if getattr(self, "_ventana_guardar_despues", None):
            try:
                self.root.after_cancel(
                    self._ventana_guardar_despues)
            except Exception:
                pass
        self._ventana_guardar_despues = self.root.after(
            800, self._guardar_tamano_ventana)

    def _guardar_tamano_ventana(self):
        rect = getattr(self, "_ventana_pendiente", None)
        if rect and getattr(self, "_ventana_manual", False):
            x, y, w, h = rect
            if w > 200 and h > 200:
                self.cfg["ventana"] = {
                    "ancho": int(w), "alto": int(h),
                    "x": int(x), "y": int(y), "manual": True}
                try:
                    save_cfg(self.cfg)
                except Exception:
                    pass
            return
        w, h = getattr(self, "_ventana_guardada", (0, 0))
        if w > 200 and h > 200:
            previa = self.cfg.get("ventana") or {}
            if isinstance(previa, dict) and previa.get("manual"):
                return                  # no pisar su acomodo
            self.cfg["ventana"] = {"ancho": int(w),
                                   "alto": int(h)}
            try:
                save_cfg(self.cfg)
            except Exception:
                pass

    def _detectar_juego_manual(self, juego):
        """True si el juego ya no esta donde el programa lo
        dejo: Jose lo acomodo a mano y no se le vuelve a
        mover. Sin rect impuesto todavia no se concluye nada
        (el arranque del mockup acomoda una vez)."""
        if getattr(self, "_juego_manual", False):
            return True
        impuesto = getattr(self, "_juego_rect_impuesto", None)
        if not juego or not impuesto:
            return False
        if time.time() < getattr(
                self, "_juego_programatico_hasta", 0):
            return False
        if _rects_cercanos(juego, impuesto, tol=24):
            return False
        self._juego_manual = True
        self.cfg["ventana_juego"] = {
            "manual": True, "rect": [int(v) for v in juego]}
        try:
            save_cfg(self.cfg)
        except Exception:
            pass
        log("VENTANA", nota="juego acomodado por Jose: ya no "
            "se mueve solo", juego=list(juego))
        return True

    def _actualizar_check_diagnostico(self):
        ruta = os.path.join(EXE_DIR, DIAGNOSTICO_NOMBRE)
        try:
            mtime = os.path.getmtime(ruta) if os.path.exists(ruta) \
                else None
        except Exception:
            mtime = None
        texto, color = _texto_check_diagnostico(mtime is not None,
                                                mtime)
        if mtime is not None:
            dev = self.cfg.get("desarrollo") or {}
            nuevos = max(0, getattr(self, "_aprendizaje_total", 0)
                         - int(dev.get("aprendizaje_enviado") or 0))
            texto += " · " + self._texto_criterio_envio(nuevos)
        try:
            self.diag_check.set(texto)
            self.diag_check_label.configure(foreground=color)
        except Exception:
            pass

    def _texto_criterio_envio(self, nuevos=None):
        dev = self.cfg.get("desarrollo") or {}
        if not dev.get("activo"):
            return ("envío: apagado (modo desarrollo off; "
                    "diagnóstico local sí se genera)")
        if getattr(self, "_dev_enviando", False):
            return "envío: mandando ahora por WhatsApp…"
        pr = self._recop_progreso()
        def _j(m):
            v = pr.get(m) or {}
            return "%d/40 conf. y %d/4 partidas" % (
                min(40, int(v.get("confirmados") or 0)),
                min(4, int(v.get("partidas") or 0)))
        tiempos = getattr(self, "_recop_tiempos", None) or {}
        tm = int(min(180.0, float(tiempos.get("mineria") or
                     (pr.get("mineria") or {}).get(
                         "tiempo_s") or 0)))
        detalle = ("canastas %s, dardos %s, minería %d:%02d/3:00"
                   % (_j("hoops"), _j("darts"), tm // 60, tm % 60))
        if self._recop_todos_completos():
            return ("ENVÍO al completar los 3 módulos: completo "
                    "(%s), sale en la próxima revisión" % detalle)
        return ("ENVÍO al completar los 3 módulos (%s); "
                "atasco: manda ya" % detalle)

    def _mover_ventana_juego(self, rect):
        """Mueve/redimensiona la ventana del juego a rect (x,y,w,h)
        desmaximizando si hace falta. True si quedó ahí (verificado
        con GetWindowRect, tolerancia por bordes invisibles)."""
        hwnd = getattr(self, "_ventana_hwnd", None)
        if os.name != "nt" or not hwnd:
            return False
        try:
            import ctypes
            from ctypes import wintypes
            u32, _k = _win32()
            if not u32.IsWindow(hwnd):
                return False
            if u32.IsZoomed(hwnd) or u32.IsIconic(hwnd):
                u32.ShowWindow(hwnd, 9)   # SW_RESTORE
                time.sleep(0.15)
            # HWND_TOP, SWP_NOACTIVATE: sin robar foco al moverla
            self._juego_rect_impuesto = tuple(
                int(v) for v in rect)
            self._juego_programatico_hasta = time.time() + 2.0
            u32.SetWindowPos(hwnd, 0, rect[0], rect[1], rect[2],
                             rect[3], 0x0010)
            time.sleep(0.15)
            r = wintypes.RECT()
            if not u32.GetWindowRect(hwnd, ctypes.byref(r)):
                return False
            real = (r.left, r.top, r.right - r.left,
                    r.bottom - r.top)
            self._ventana = real
            self._juego_rect_impuesto = real
            self._juego_programatico_hasta = time.time() + 2.0
            self._last_seen = {}
            self._lost_frames = 99
            return _solape(real, getattr(self, "_rect_programa",
                                         None)) == 0 or all(
                abs(a - b) <= 24 for a, b in zip(real, rect))
        except Exception:
            return False

    def _colocar_ventana_frente(self, contexto=""):
        """Programa y juego SIN solaparse, nunca el programa encima
        (Jose: quedaba por arriba del juego). Hueco libre si hay;
        si el juego ocupa todo, pantalla partida moviendo el juego
        a la mitad derecha; si ni moverlo se puede, el programa se
        minimiza antes que taparlo. Sin robar el foco al juego.
        Durante el envío WhatsApp NO se acomoda nada (Jose:
        detener todo; el foco es de Chrome)."""
        if self._enviando():
            return
        def _hacer():
            if self._enviando():
                return
            try:
                juego, hwnd = _rect_juego_actual()
                area = _area_trabajo_para_rect(juego) or \
                    _area_trabajo(self.root.winfo_screenwidth(),
                                  self.root.winfo_screenheight())
                if juego:
                    self._ventana, self._ventana_hwnd = juego, hwnd
                else:
                    juego = getattr(self, "_ventana", None)
                self._detectar_juego_manual(juego)
                if self._acomodo_manual():
                    # Jose ya la acomodo: no mover programa ni
                    # juego, no minimizar, no reacomodar por
                    # solape. Solo registrar donde estan.
                    try:
                        self._rect_programa = (
                            self.root.winfo_rootx(),
                            self.root.winfo_rooty(),
                            self.root.winfo_width(),
                            self.root.winfo_height())
                    except Exception:
                        pass
                    self._solape_ventanas = _solape(
                        self._rect_programa, juego)
                    log("VENTANA", nota="acomodo manual de "
                        "Jose: no muevo ninguna ventana",
                        contexto=contexto or "-",
                        programa=list(self._rect_programa or ()),
                        juego=list(juego) if juego else None,
                        solape_px=self._solape_ventanas)
                    return
                (w, h, gx, gy), juego_nuevo, modo = \
                    _acomodo_sin_solape(juego, area)
                self._rect_programa = (gx, gy, w, h)
                if juego_nuevo is not None and juego is not None:
                    if not self._mover_ventana_juego(juego_nuevo):
                        # No se pudo mover (elevado/fullscreen):
                        # minimizarse, jamás tapar el juego.
                        log("VENTANA", nota="no pude mover el juego "
                            "ni hay hueco: me minimizo para no "
                            "taparlo", contexto=contexto or "-")
                        try:
                            self.root.iconify()
                        except Exception:
                            pass
                        return
                    juego = getattr(self, "_ventana", juego_nuevo)
                cambio = (self.root.winfo_width(),
                          self.root.winfo_height(),
                          self.root.winfo_rootx(),
                          self.root.winfo_rooty()) != (w, h, gx, gy)
                if cambio:
                    self._ventana_guardada = (w, h)
                    self._geometry_programa(w, h, gx, gy)
                    self.root.update_idletasks()
                # diag-fedee: lift()/deiconify() cada 2 s robaban
                # el foco (solape fantasma de 8 px de borde). Solo
                # levantar si cambio el acomodo o estaba minimizada,
                # y sin activar: SetWindowPos HWND_TOP+NOACTIVATE.
                minimizada = False
                try:
                    minimizada = self.root.state() == "iconic"
                except Exception:
                    pass
                if minimizada:
                    try:
                        self.root.deiconify()
                    except Exception:
                        pass
                if cambio or minimizada:
                    levantada = False
                    if os.name == "nt":
                        try:
                            u32, _k = _win32()
                            hwnd_p = u32.GetAncestor(
                                self.root.winfo_id(), 2)
                            # HWND_TOP=0, NOMOVE|NOSIZE|NOACTIVATE
                            levantada = bool(u32.SetWindowPos(
                                hwnd_p, 0, 0, 0, 0, 0,
                                0x0002 | 0x0001 | 0x0010))
                        except Exception:
                            levantada = False
                    if not levantada:
                        self.root.lift()
                solape = _solape((gx, gy, w, h), juego)
                self._solape_ventanas = solape
                log("VENTANA", nota="programa y juego sin solaparse",
                    modo=modo, contexto=contexto or "-",
                    programa="%dx%d+%d+%d" % (w, h, gx, gy),
                    juego=list(juego) if juego else None,
                    solape_px=solape)
            except Exception:
                log_error("colocar ventana sin tapar el juego")
        try:
            self.root.after(0, _hacer)
        except Exception:
            _hacer()

    def _revisar_check_diagnostico(self):
        if self._enviando():
            # Enviando: nada de etiquetas/crecer/reacomodar; el
            # foco y la pantalla son de Chrome/WhatsApp.
            try:
                self.root.after(1000, self._revisar_check_diagnostico)
            except Exception:
                pass
            return
        # Posición de la ventana del programa (hilo UI) para la
        # captura que acompaña al envío en modo desarrollo.
        try:
            self._rect_programa = (
                self.root.winfo_rootx(), self.root.winfo_rooty(),
                self.root.winfo_width(), self.root.winfo_height())
        except Exception:
            pass
        self._actualizar_check_diagnostico()
        self._actualizar_etiquetas()
        self._revisiones_ventana = getattr(
            self, "_revisiones_ventana", 0) + 1
        if self._revisiones_ventana % 5 == 0:
            self._crecer_ventana_si_falta()
        if not getattr(self, "_ventana_manual", False) and \
                time.time() >= getattr(
                    self, "_ventana_programatica_hasta", 0):
            # Red de seguridad: si Jose la movio justo despues
            # de un acomodo nuestro y no hubo otro Configure,
            # el rect real ya no es el esperado.
            try:
                _actual = (self.root.winfo_rootx(),
                           self.root.winfo_rooty(),
                           self.root.winfo_width(),
                           self.root.winfo_height())
                if (_actual[2] > 200 and _actual[3] > 200
                        and self.root.state() != "iconic"
                        and getattr(self, "_ventana_esperada",
                                    None)
                        and not _rects_cercanos(
                            _actual, self._ventana_esperada)):
                    self._marcar_ventana_manual(_actual)
            except Exception:
                pass
        if self._revisiones_ventana % 2 == 0:
            # Detectar si Jose acomodo el juego a mano (tambien
            # en pausa: si no, al arrancar se lo regresabamos).
            try:
                _juego_rev, _hw_rev = _rect_juego_actual()
                if _juego_rev:
                    self._detectar_juego_manual(_juego_rev)
            except Exception:
                pass
        if self._revisiones_ventana % 2 == 0 and \
                getattr(self, "running", False) and \
                not self._acomodo_manual():
            # Nunca encima del juego mientras corre: si algo las
            # solapó (juego maximizado, ventana movida), reacomodar.
            # Con acomodo manual de Jose no se reacomoda nada.
            try:
                juego, _hw = _rect_juego_actual()
                # diag-fedee: el rect Tk incluye ~8 px de borde
                # invisible por lado; contar solo el interior o
                # el solape fantasma (4584 px) reacomodaba y
                # robaba el foco cada 2 s para siempre.
                prog = (self.root.winfo_rootx() + 8,
                        self.root.winfo_rooty(),
                        max(0, self.root.winfo_width() - 16),
                        self.root.winfo_height())
                self._solape_ventanas = _solape(prog, juego)
                if juego and self._solape_ventanas > 0:
                    log("VENTANA", nota="solape detectado, reacomodo",
                        solape_px=self._solape_ventanas)
                    self._colocar_ventana_frente("solape")
            except Exception:
                pass
        try:
            self.root.after(1000, self._revisar_check_diagnostico)
        except Exception:
            pass

    def _actualizar_etiquetas(self):
        """Cooldowns, velocidad de Ctrl y estadísticas en la
        ventana, actualizados cada segundo (hilo de la UI)."""
        ahora = time.time()
        try:
            self.corrida_label.set(
                "● CORRIENDO" if self.running else "● EN PAUSA")
            seg_sesion = int(ahora - getattr(
                self, "_sesion_desde", ahora))
            self.sesion_label.set("sesión %02d:%02d:%02d" % (
                seg_sesion // 3600, seg_sesion // 60 % 60,
                seg_sesion % 60))
            _act = self.actividad
            try:
                if _act and not self._hacer().get(_act):
                    _act = "minar" if self._hacer().get(
                        "minar") else None
            except Exception:
                pass
            self.estado_label.set("Estado: %s%s" % (
                self.estado,
                (" · " + NOMBRES_ACTIVIDAD.get(_act, _act or ""))
                if _act else ""))
            _rect=getattr(self,"_rect_programa",None)
            if self._acomodo_manual():
                self.origen_label.set(
                    "Ventana: acomodada por ti · no se mueve "
                    "· arrancó desde %s"
                    % getattr(self,"_origen_arranque",
                              "sin detectar aún"))
            else:
                self.origen_label.set(
                    "Ventana: %s · juego acomodado a la "
                    "derecha · sin taparlo · arrancó desde %s"
                    %(("%d×%d"%(_rect[2],_rect[3])) if _rect
                      else "mitad izquierda",
                      getattr(self,"_origen_arranque",
                              "sin detectar aún")))
            self.cd_darts.set(self._texto_cd_card("Dardos", "darts",
                                                  ahora))
            self.cd_hoops.set(self._texto_cd_card("Canastas",
                                                  "hoops", ahora))
            self.partida_darts.set(self._texto_partida("darts"))
            self.partida_hoops.set(self._texto_partida("hoops"))
            # pulido: colores de estado como el mockup
            try:
                self.corrida_widget.configure(
                    foreground="#4ade80" if self.running
                    else "#fbbf24")
                for var, etiqueta in zip(
                        (self.cd_darts, self.cd_hoops),
                        getattr(self, "_cd_widgets", [])):
                    texto_cd = var.get()
                    etiqueta.configure(fg=(
                        "#a06400" if "en cooldown" in texto_cd
                        else "#005aaa" if "en partida" in texto_cd
                        else "#008000" if "listo" in texto_cd
                        else "#191919"))
            except Exception:
                pass
            self.historial_label.set(self._texto_historial())
            cal = self._mineria_cal_cfg()
            intervalo = self._mineria_intervalo_base()
            if self._mineria_intervalo_manual() is not None:
                texto_ctrl = ("Velocidad de minado: Ctrl cada "
                              "%.2f s (manual, botones −/+)"
                              % intervalo)
            elif getattr(self, "_cal", None):
                texto_ctrl = ("Velocidad de minado: midiendo… "
                              "(probando Ctrl cada %.2f s)"
                              % self._ctrl_intervalo)
            elif cal.get("elegido"):
                golpes_min = None
                fila = (cal.get("tabla") or {}).get(
                    str(cal["elegido"])) or {}
                if fila.get("insuficiente"):
                    # La remedición degradada no pisa la buena
                    # (diag-0b326e: mostraba ~10 golpes/min de
                    # una fila con 1 pulsación).
                    fila = (cal.get("tabla_previa") or {}).get(
                        str(cal["elegido"])) or fila
                impactos_s = (fila.get("impactos_s")
                              or fila.get("golpes_s"))
                if impactos_s:
                    golpes_min = round(impactos_s * 60)
                texto_ctrl = ("Velocidad de minado: Ctrl cada %.2f s"
                              % intervalo)
                if golpes_min:
                    texto_ctrl += (" (~%d impactos del pico/min)"
                                   % golpes_min)
                texto_ctrl += " [confianza %s]" % cal["confianza"]
            else:
                texto_ctrl = ("Velocidad de minado: Ctrl cada %.2f s "
                              "(valor en uso, aún sin medir "
                              "confiable)" % intervalo)
            self.ctrl_label.set(texto_ctrl)
            self.stats_label.set(self._texto_stats_mineria(ahora))
            tasas = _tasas_mineria(self._stats_mineria, ahora)
            self.ores_label.set(
                str(tasas["ores_total"])
                if tasas["tiempo_minando_s"] > 0 else "—")
            self.ores_hora_label.set(
                "%.0f" % tasas["ores_hora"]
                if tasas["ores_hora"] is not None else "—")
            self.xp_label.set(
                str(tasas["xp_ganada"])
                if tasas["xp_ganada"] is not None else "—")
            self.xp_hora_label.set(
                str(tasas["xp_hora"])
                if tasas["xp_hora"] is not None else "—")
            self.tiempo_label.set(
                _fmt_seg(tasas["tiempo_minando_s"]))
            self._actualizar_mockup(ahora)
        except Exception:
            pass

    def _texto_cd_card(self, nombre, modo, ahora):
        estado = self._cd_estado.get(modo) or {}
        tipo = estado.get("tipo", "sin_leer")
        conocidos = sorted(self._cargar_glifos("banner"))
        leidos = sorted(set(str(d) for d in (
            self.cfg.get("digitos_banner_leidos") or [])))
        faltan = [d for d in "0123456789" if d not in leidos]
        digitos = ("dígitos confirmados en banner %s/10 · "
                   "plantillas %s/10"
                   % (len(leidos), len(conocidos))
                   + (" · por confirmar en banner: %s"
                      % ", ".join(faltan)
                      if faltan else " · todos ✓"))
        ultima = getattr(self, "_lectura_cd", {}).get(
            "ultima_" + modo) or {}
        conf = ultima.get("confianza")
        conf_txt = (" · confianza %.0f%%" % (conf * 100)
                    if conf else "")
        if tipo == "cooldown":
            falta = float(estado.get("hasta", 0)) - ahora
            if falta <= 0:
                return ("%s\ncooldown vencido según la cuenta; "
                        "sin confirmar en pantalla aún · %s"
                        % (nombre, digitos))
            if estado.get("visto_sin_bloquear"):
                return ("%s\nvisto en banner: %s (sin confirmar "
                        "que sea de esta actividad) · %s"
                        % (nombre, _fmt_seg(falta), digitos))
            if estado.get("confirmado"):
                return ("%s\nen cooldown · restante: %s\n%s%s"
                        % (nombre, _fmt_seg(falta), digitos,
                           conf_txt))
            return ("%s\nen cooldown, tiempo sin leer · "
                    "reintento en %s\n%s" % (
                        nombre, _fmt_seg(falta), digitos))
        pa = self._partidas.get(modo) or {}
        if pa.get("en_curso"):
            return "%s\nen partida ahora · %s" % (nombre, digitos)
        if tipo == "listo":
            return ("%s\nsin cooldown visto la última vez que "
                    "se comprobó · %s" % (nombre, digitos))
        return "%s\nsin leer aún · %s" % (nombre, digitos)

    def _texto_stats_mineria(self, ahora=None):
        """Detalle bajo los numeros grandes: ores por tipo y
        de donde salio el conteo, en simple."""
        ahora = time.time() if ahora is None else ahora
        stats = getattr(self, "_stats_mineria", None) \
            or self._stats_mineria_nuevas()
        tasas = _tasas_mineria(stats, ahora)
        nombres = {"oro": "oro", "gris": "gris",
                   "otro": "otro color", "GOLD ORE": "oro"}
        detalle = " · ".join(
            "%s: %d" % (nombres.get(k, k.lower()), v)
            for k, v in sorted(tasas["ores_por_tipo"].items())
            if v)
        linea = detalle or "Aun sin ores en esta corrida"
        if stats.get("avisos_leidos"):
            linea += "  (leido de los avisos del juego)"
        return linea

    def _set_status(self, msg):
        """Estado en la ventana, seguro desde hilos trabajadores: Tk no
        es thread-safe y un StringVar.set directo desde el bucle puede
        congelar la UI (y el bucle) en Windows. Siempre vía root.after."""
        try:
            self.root.after(0, self.status.set, msg)
        except Exception:
            pass

    def toggle(self, fuente="boton"):
        if self._enviando():
            log("TOGGLE_IGNORADO_ENVIANDO", fuente=fuente,
                nota="mandando el diagnóstico: todo detenido, "
                     "el foco es de Chrome/WhatsApp")
            self._set_status("Mandando el diagnóstico a Natalia: "
                             "todo detenido hasta que salga.")
            return
        ahora_t = time.time()
        if fuente in ("F8", "boton") and ahora_t - getattr(self, "_ultimo_toggle_t", 0) < 0.35:
            log("TOGGLE_IGNORADO_REPETIDO", fuente=fuente,
                nota="F8/botón repetido en <0.35 s: debounce")
            return
        self._ultimo_toggle_t = ahora_t
        self.running = not self.running
        # motivo de pausa persistido y visible (Jose: por que
        # inicio en pausa); arrancar lo limpia, pausar a mano
        # (F8/boton) lo deja guardado: manda en esta corrida y,
        # sin modo desarrollo al reabrir, también en la siguiente
        try:
            _dev = self._dev_cfg()
            if self.running:
                _dev["pausa_manual"] = False
                _dev["motivo_pausa"] = ""
            elif fuente in ("F8", "boton"):
                _dev["pausa_manual"] = True
                self._pausa_manual_en_corrida = True
                _dev["motivo_pausa"] = (
                    "pausaste tú con %s" %
                    ("F8" if fuente == "F8" else "el botón"))
            self._persistir()
        except Exception:
            pass
        self.armed = True; self.prev = None
        if getattr(self, "running", False):
            self._parada_info = None
            self._frente_fallo_episodio = False
            # totales de minería desde que inicia la corrida
            self._stats_mineria = self._stats_mineria_nuevas()
            self._origen_detectado = False
            self._origen_arranque = "detectando al dar F8…"
            self._dev_corrida_desde = time.time()
            self.last_click = time.time()
            self._active_since = time.time()
            self._last_periodic = time.time(); self._periodic_frames = 0
            self._learn = {"modo": None, "buenos": 0, "muestras": []}
            self._diag_episodio = False
            self._diag_motivos_corrida = set()
            self._diag_omitido_log = set()
            self._retry_wait = 2.0; self._next_try = 0.0
            self._cooldown_salidas = 0
            self._limpiar_cooldowns_vencidos()
            if self.cooldown_hasta:
                log("COOLDOWN_PERSISTIDO",
                    restante_s={k: round(v - time.time())
                                for k, v in self.cooldown_hasta.items()},
                    nota="persistido sin confirmar: no bloquea, se intenta "
                                "de verdad y el banner real manda")
            self._reiniciar_progreso("F8: corrida iniciada")
            log("CHECKBOXES_HACER", hacer=self._hacer(),
                nota="al dar F8 se respeta lo marcado")
            if not any(self._hacer().values()):
                self._set_status("Marca al menos uno: Minar, Dardos "
                                 "o Canastas, y sigo solo.")
            self._set_estado("aprendiendo", "F8: observo y aprendo solo")
            # diag-c201: tras actualizar, Chrome tapaba el juego y
            # el programa buscaba ITEMS sobre WhatsApp Web. Al
            # arrancar, IdleOn al frente (verificado) primero.
            threading.Thread(
                target=lambda: self._traer_idleon_al_frente(
                    "arranque"), daemon=True).start()
            threading.Thread(target=self._correr_sonda, daemon=True).start()
        elif self._active_since:
            self.stats["active_s"] += time.time() - self._active_since
            self._active_since = None
        log("ACTIVAR" if self.running else "PAUSA", fuente=fuente, modo=self._modo_actual(),
            prueba=self._es_prueba())
        if not self.running:
            self._summary("pausa")
        if not self.running:
            # pausa de Jose (F8/botón): no es error, no se manda nada
            self._parada_info = None
            self._diag_periodico_si_toca(forzar=True)
            self._terminar_mineria("pausa manual")
            self._pausa_progreso_desde = None  # pausado por Jose: no cuenta
            self._set_estado("pausa", "pausa manual")
            self._set_status(
                "En pausa porque pausaste tú (%s). Sigo pausado "
                "en esta corrida; si al reabrir modo desarrollo "
                "sigue marcado, arranco solo con las tres." %
                ("F8" if fuente == "F8" else "botón"))
            log("PAUSA_MOTIVO", motivo="pausa manual de Jose",
                fuente=fuente)

    def stop(self, fuente="boton"):
        # F9 de Jose: no es error, no se manda diagnóstico solo
        self._parada_info = None
        self._diag_periodico_si_toca(forzar=True)
        self._terminar_mineria("parada de emergencia")
        self._soltar_mouse()  # F9 suelta hasta una presión larga en curso
        if self._active_since:
            self.stats["active_s"] += time.time() - self._active_since
            self._active_since = None
        self.running = False
        self._pausa_progreso_desde = None  # detenido por Jose: no cuenta
        self._set_estado("pausa", "parada de emergencia")
        log("PARADA_EMERGENCIA", fuente=fuente, modo=self._modo_actual())
        self._summary("parada de emergencia")
        try:
            _dev = self._dev_cfg()
            _dev["pausa_manual"] = True
            self._pausa_manual_en_corrida = True
            _dev["motivo_pausa"] = "parada de emergencia (F9)"
            self._persistir()
        except Exception:
            pass
        self._set_status("⛔ Parada de emergencia (F9). En "
                         "pausa en esta corrida hasta que des F8.")

    def _hotkeys(self):
        try:
            from pynput import keyboard
            def on_press(key):
                if key == keyboard.Key.f8:
                    log("TECLA", tecla="F8")
                    self.root.after(0, lambda: self.toggle("F8"))
                elif key == keyboard.Key.f9:
                    log("TECLA", tecla="F9")
                    self.root.after(0, lambda: self.stop("F9"))
            self._hotkey_listener = keyboard.Listener(on_press=on_press, daemon=True)
            self._hotkey_listener.start()
            log("HOTKEYS", ok=True)
        except Exception as e:
            log("HOTKEYS", ok=False, error=e)
            log_error("hotkeys globales")
            self._set_status(f"Sin hotkeys globales ({e}); usa los botones.")

    def _activar_ventana_juego(self):
        """Trae la ventana del juego al frente y VERIFICA el foco.
        hwnd viejo (ventana cerrada) se limpia. Solo Windows."""
        hwnd = getattr(self, "_ventana_hwnd", None)
        if os.name != "nt":
            return True
        if not hwnd:
            return False
        try:
            u32, _k = _win32()
            if not u32.IsWindow(hwnd):
                self._ventana_hwnd = None
                self._ventana = None
                return False
            if u32.GetForegroundWindow() == hwnd:
                return True
            u32.SetForegroundWindow(hwnd)
            time.sleep(0.05)
            return u32.GetForegroundWindow() == hwnd
        except Exception:
            return False

    def _clic_bloqueado(self, motivo):
        ahora = time.time()
        if ahora - getattr(self, "_clic_bloqueado_log_t", 0) > 5:
            self._clic_bloqueado_log_t = ahora
            log("CLIC_BLOQUEADO_SIN_FOCO", motivo=motivo,
                nota="no clico a ciegas: el destino no es el juego")
        return True

    def _click(self, pos_local=None, espera_mouse=0.03,
               duracion=0.06):
        """Clic izquierdo verificado: foco del juego, destino dentro
        de su ventana y NO bajo la ventana del programa. Si algo no
        cuadra devuelve (pos_local, None) sin clicar. try/finally:
        el botón siempre se suelta. Devuelve (local, pantalla)."""
        if getattr(self, "estado", None) == "pausa" or not getattr(
                self, "running", True):
            self._clic_bloqueado("pausado por Jose")
            return pos_local, None
        if self._enviando():
            self._clic_bloqueado("mandando diagnóstico por WhatsApp")
            return pos_local, None
        if getattr(self, "_admin_bloqueo_clics", False):
            self._clic_bloqueado("juego elevado y programa sin elevar")
            return pos_local, None
        if pos_local is not None:
            # Guard global icono de chat (Jose 2026-12-18):
            # ningún fallback (botón verde, EXIT, drops,
            # inventario, diálogo) clica la burbuja de chat.
            _vent_g = getattr(self, "_ventana", None)
            _full_g = getattr(self, "_last_full", None)
            if _vent_g and len(_vent_g) >= 4:
                _Wg, _Hg = _vent_g[2], _vent_g[3]
            elif _full_g is not None:
                _Hg, _Wg = _full_g.shape[:2]
            else:
                _Wg = _Hg = None
            _zona_chat = _zona_icono_chat(
                pos_local[0], pos_local[1], _Wg, _Hg)
            if _zona_chat:
                log("CLIC_ICONO_CHAT_BLOQUEADO", zona=_zona_chat,
                    pos=[round(float(pos_local[0])),
                         round(float(pos_local[1]))],
                    ventana=[_Wg, _Hg],
                    nota="destino en el icono/panel de chat del "
                         "juego: no clico ahí")
                return pos_local, None
        from pynput.mouse import Button, Controller
        mouse = Controller()
        pantalla = None
        if pos_local is not None and self._clic_en_icono_chat(
                pos_local):
            self._clic_bloqueado(
                "destino sobre el icono de chat del juego")
            log("CLIC_ICONO_CHAT_EVITADO",
                pos=[round(float(pos_local[0])),
                     round(float(pos_local[1]))],
                nota="Jose: a veces clicaba el icono de chat; "
                     "ningun clic legitimo va ahi")
            return pos_local, None
        if pos_local is not None:
            if getattr(self, "_ventana_hwnd", None) and os.name == "nt":
                if not self._activar_ventana_juego():
                    self._clic_bloqueado("la ventana del juego no tiene el foco")
                    return pos_local, None
            pantalla = self._a_pantalla(pos_local[0], pos_local[1])
            vent = getattr(self, "_ventana", None)
            if vent and not (vent[0] <= pantalla[0] < vent[0] + vent[2]
                             and vent[1] <= pantalla[1] < vent[1] + vent[3]):
                self._clic_bloqueado("destino fuera de la ventana del juego")
                return pos_local, None
            rect_prog = getattr(self, "_rect_programa", None)
            if rect_prog and (rect_prog[0] <= pantalla[0] < rect_prog[0] + rect_prog[2]
                              and rect_prog[1] <= pantalla[1] < rect_prog[1] + rect_prog[3]):
                self._clic_bloqueado("destino bajo la ventana del programa")
                return pos_local, None
            try:
                actual = mouse.position
                mouse.position = ((actual[0] + pantalla[0]) // 2,
                                  (actual[1] + pantalla[1]) // 2)
                time.sleep(0.04)
            except Exception:
                pass
            mouse.position = pantalla
            time.sleep(espera_mouse)
            # El foco pudo cambiar mientras se movía el mouse.
            if getattr(self, "_ventana_hwnd", None) and os.name == "nt" \
                    and not self._ventana_enfocada():
                self._clic_bloqueado("el foco cambió antes del clic")
                return pos_local, None
            # Y que en ese píxel la ventana de arriba sea el juego
            # (no el programa ni otra app tapándolo).
            if getattr(self, "_ventana_hwnd", None) and os.name == "nt":
                try:
                    from ctypes import wintypes
                    u32, _k = _win32()
                    bajo = u32.WindowFromPoint(
                        wintypes.POINT(pantalla[0], pantalla[1]))
                    raiz = u32.GetAncestor(bajo, 2) if bajo else None
                    if raiz and int(raiz) != int(self._ventana_hwnd):
                        self._clic_bloqueado(
                            "en el destino hay otra ventana encima "
                            "del juego")
                        self._colocar_ventana_frente("clic_tapado")
                        return pos_local, None
                except Exception:
                    pass
        presionado = False
        try:
            if hasattr(mouse, "press") and hasattr(mouse, "release"):
                mouse.press(Button.left); presionado = True
                self._mouse_down = True
                time.sleep(duracion)
            else:
                mouse.click(Button.left, 1)
        finally:
            if presionado:
                try:
                    mouse.release(Button.left)
                except Exception:
                    pass
                self._mouse_down = False
        return pos_local, pantalla

    def _clic_en_icono_chat(self, pos_local, full=None):
        """True si el destino cae sobre el icono de chat del
        juego (abajo a la izquierda, sobre la barra inferior;
        diag-33: x 8-38, y 712-738 con items_cy 769 a 960).
        Ningun clic legitimo del programa va ahi: dardos usa
        punto seguro, EXIT va a la derecha, ITEMS/items a
        x>=0.25W. Sin ancla de barra en cache no se adivina
        la Y con bandas negras y no se bloquea."""
        if not pos_local:
            return False
        frame = getattr(self, "_last_full", None)
        if full is None and frame is not None:
            full = (frame.shape[1], frame.shape[0])
        if not full:
            return False
        W, H = full
        esc = W / 960.0
        if float(pos_local[0]) > 52.0 * esc:
            return False
        cache = getattr(self, "_items_cache", None)
        items_cy = None
        if cache and cache[0] == W and cache[1] == H \
                and cache[3] is not None:
            items_cy = float(cache[3])
        if items_cy is None:
            return False
        return bool(items_cy - 72.0 * esc
                    <= float(pos_local[1])
                    <= items_cy - 18.0 * esc)

    def _punto_clic_seguro(self, full):
        """Único punto de clic para disparar dardos. Según Jose el
        clic puede ser en cualquier parte de la ventana; lo que
        importa es el momento según el ángulo del dardo. Punto a la
        izquierda, lejos del HUD de arriba, del tablero a la derecha,
        del personaje al centro y del botón EXIT abajo a la derecha."""
        W, H = full
        return [round(W * 0.16, 1), round(H * 0.42, 1)]

    def _captura_tras_clic(self, mode, det, espera_s=0.5):
        """Frame ~0.5 s después del clic de inicio, en hilo aparte:
        en diag-0153 la captura inmediata era idéntica a la de antes
        y no se veía si el dardo volaba o pegaba."""
        def _hilo():
            time.sleep(espera_s)
            try:
                foto, _ = self._grab()
                self._queue_annotated(foto, mode, "tiro-resultado-inicio-tras-clic", det)
            except Exception:
                log_error("captura tras clic de inicio")
        threading.Thread(target=_hilo, daemon=True).start()

    def _actualizar_ventana(self, mon):
        """Rect de la ventana «Legends Of Idleon» (Win32), revisado cada
        1.5 s por si se mueve o cambia de tamaño. Sin ventana: respaldo a
        pantalla completa, anotado en el log solo cuando cambia."""
        ahora = time.time()
        if ahora - self._ultima_revision_ventana < 1.5:
            return
        self._ultima_revision_ventana = ahora
        cands = []
        # Multi-monitor: intersectar con el escritorio virtual
        # (mon puede ser el virtual completo), no solo el primario.
        vx, vy = mon.get("left", 0), mon.get("top", 0)
        vx1, vy1 = vx + mon.get("width", 0), vy + mon.get("height", 0)
        for v in _ventanas_juego().get("ventanas") or []:
            x0, y0, x1, y1 = v["rect"]
            x0 = max(x0, vx); y0 = max(y0, vy)
            x1 = min(x1, vx1); y1 = min(y1, vy1)
            if x1 - x0 >= 400 and y1 - y0 >= 300:
                cands.append((bool(v.get("enfocada")), (x1 - x0) * (y1 - y0),
                              (x0, y0, x1 - x0, y1 - y0), v.get("titulo"),
                              v.get("hwnd")))
        nueva = None
        if cands:
            cands.sort(reverse=True)
            nueva = cands[0][2]
            self._ventana_hwnd = cands[0][4]
        else:
            self._ventana_hwnd = None  # hwnd viejo fuera
        self._asegurar_recop().serie("serie_rects", {
            "t": round(ahora, 3),
            "rect_juego": list(nueva) if nueva else None,
            "rect_programa": list(getattr(
                self, "_rect_programa", None) or ()) or None,
            "solape_px": _solape_interior(
                getattr(self, "_rect_programa", None), nueva),
            "foco_juego": bool(cands and cands[0][0]),
            "estado": getattr(self, "estado", None)}, 400)
        if nueva != self._ventana:
            if nueva and self._ventana and all(
                    abs(a - b) <= 4 for a, b in zip(nueva, self._ventana)):
                self._ventana = nueva
                return
            log("VENTANA_JUEGO", rect=list(nueva) if nueva else None,
                respaldo_pantalla_completa=nueva is None,
                nota="análisis visual recortado a la ventana" if nueva
                     else "sin ventana del juego, uso pantalla completa")
            anterior = self._ventana
            self._ventana = nueva
            self._items_cache = None
            self._last_seen = {}
            self._lost_frames = 99
            if (anterior and nueva and (abs(nueva[2] - anterior[2]) > 4
                                        or abs(nueva[3] - anterior[3]) > 4)):
                self._recalibrar_por_resolucion(anterior, nueva)

    def _recalibrar_por_resolucion(self, anterior, nueva):
        """Jose cambia la resolución de la ventana: se limpian
        SOLO cachés geométricos (tablero, plataforma/aro,
        velocidades, ángulos recientes, hints en px de la
        geometría aprendida). Modelo/historial normalizados
        y conteos se conservan."""
        log("RECALIBRACION_RESOLUCION",
            anterior=list(anterior), nueva=list(nueva),
            escala_anterior=round(_escala_juego(anterior[2]), 3),
            escala_nueva=round(_escala_juego(nueva[2]), 3),
            nota="limpio cachés geométricos; modelo e "
                 "historial normalizados se conservan")
        self._tablero_cache = None
        self._ultima_plataforma = None
        self._ultima_aro = None
        self._prev_por_modo = {}
        self._angulos_recientes = []
        self._angulo_min_obs = None
        self._objetivo_ef_prev = None
        self._prev_pred_deg_dardos = None
        self._prev_pred_err_dardos = None
        self._prev_pred_err_hoops = None
        self._mejor_pred_dardos = None
        self._score_ultimo = None
        self._inicio_bbox = None
        # Vidas estimadas a otra escala: una lectura distinta
        # tras el cambio no debe confirmar un fallo falso.
        self._darts_vidas_est = None
        self.cfg["darts_vidas_est"] = None
        # Hints en px absolutos de la vieja geometría: fuera.
        for clave in ("hoops_platform", "hoops_rim",
                      "darts_hand", "darts_red"):
            if self.cfg.get(clave) is not None:
                self.cfg[clave] = None
        self.cfg["geometria_ventana"] = [nueva[2], nueva[3]]

    def _region(self, mon):
        """Región de captura: la ventana del juego o el monitor completo."""
        if self._ventana:
            x, y, w, h = self._ventana
            return {"left": x, "top": y, "width": w, "height": h}
        return mon

    def _a_pantalla(self, x, y):
        """Coordenada local a la ventana -> píxel absoluto de pantalla."""
        ventana = getattr(self, "_ventana", None)
        if ventana:
            return int(x + ventana[0]), int(y + ventana[1])
        mon = getattr(self, "_mon", None) or {"left": 0, "top": 0}
        return int(x + mon["left"]), int(y + mon["top"])

    def _grab(self):
        """Frame de la ventana del juego (captura anotada; uso raro)."""
        import mss
        with getattr(mss, "MSS", mss.mss)() as sct:
            mon = sct.monitors[0]  # escritorio virtual (multi-monitor)
            self._mon = mon
            self._actualizar_ventana(mon)
            img = np.array(sct.grab(self._region(mon)))[:, :, :3][:, :, ::-1]
            return np.ascontiguousarray(img), mon

    def _grab_roi(self, sct, mon, x0, y0, x1, y1):
        """Captura una franja en coordenadas locales a la ventana del
        juego. Devuelve (frame, origen_local)."""
        reg = self._region(mon)
        x0 = max(0, int(x0)); y0 = max(0, int(y0))
        x1 = min(reg["width"], int(x1)); y1 = min(reg["height"], int(y1))
        region = {"left": reg["left"] + x0, "top": reg["top"] + y0,
                  "width": max(1, x1 - x0), "height": max(1, y1 - y0)}
        img = np.array(sct.grab(region))[:, :, :3][:, :, ::-1]
        return np.ascontiguousarray(img), (x0, y0)

    def _roi_centers(self, mode):
        """Centros para los ROI (locales a la ventana): última detección
        si hay, si no lo aprendido; fuera de la ventana = no vale."""
        cfg = self.cfg
        lim = self._ventana[2:] if self._ventana else (
            (self._mon["width"], self._mon["height"]) if self._mon else None)
        def ok(p):
            return p if (p and lim and 0 <= p[0] < lim[0]
                         and 0 <= p[1] < lim[1]) else None
        if mode == "hoops":
            plat = ok(self._last_seen.get("platform")) or ok(cfg.get("hoops_platform"))
            rim = ok(self._last_seen.get("rim")) or ok(cfg.get("hoops_rim"))
            return plat, rim
        hand = ok(self._last_seen.get("hand")) or ok(cfg.get("darts_hand"))
        red = ok(self._last_seen.get("red")) or ok(cfg.get("darts_red"))
        return hand, red

    def _update_health(self, mode, det):
        now = time.time()
        if mode == "darts":
            self._health["tablero"] = (bool(det.get("red")), now)
            self._health["dardo"] = (bool(det.get("arm")), now)
        else:
            self._health["plataforma"] = (bool(det.get("platform")), now)
            self._health["aro"] = (bool(det.get("rim")), now)

    def _queue_annotated(self, frame, mode, tipo, det):
        """Encola la captura anotada; se guarda en otro hilo, sin
        frenar el bucle. Las de FALLO van primero y nunca se
        descartan porque la cola este llena de capturas normales:
        se cae una normal pendiente, no la del fallo (Jose:
        capturas bien sacadas de cuando algo falle)."""
        cola = getattr(self, "_capture_queue", None)
        if cola is None:
            return
        # Jose: modulo con sus 3 min completos ya no recopila
        # datos para Natalia (capturas de tiro incluidas);
        # las de fallo si se guardan.
        if mode in ("darts", "hoops") and \
                self._modulo_recop_completo(mode) and \
                not _es_captura_fallo(tipo):
            return
        item = (frame, mode, tipo, dict(det or {}))
        if _es_captura_fallo(tipo):
            if len(cola) >= 12:
                cola[:] = [c for c in cola
                           if _es_captura_fallo(c[2])][:11]
            cola.insert(0, item)
            return
        if len(cola) >= 6:
            return  # ya hay pendientes: no acumular trabajo
        cola.append(item)

    def _captura_fallo(self, tipo, modo=None, det=None, frame=None,
                       motivo="", sincrona=False):
        """Captura clara del fallo: ventana del juego completa a
        resolucion real (ultimo frame o uno nuevo), anotada con
        motivo/hora/estado. sincrona=True cuando el diagnostico se
        genera enseguida (loop/parada) y la captura tiene que ir
        dentro de ESE zip, no en el siguiente."""
        try:
            edad = None
            if frame is None and sincrona:
                try:
                    frame, _ = self._grab()  # fresca para este zip
                except Exception:
                    frame = None
            if frame is None:
                frame = getattr(self, "_last_full", None)
                t_frame = getattr(self, "_last_full_t", None)
                edad = round(time.time() - t_frame, 1) if t_frame else None
            if frame is None:
                frame, _ = self._grab()
            if edad is not None:
                det = dict(det or {}); det["edad_frame_s"] = edad
            d = dict(det or {})
            d.setdefault("motivo_captura", motivo or tipo)
            d.setdefault("estado_captura",
                         getattr(self, "estado", None))
            modo = modo or getattr(self, "actividad", None) or "juego"
            if sincrona:
                return self._save_annotated(frame, modo, tipo, d)
            self._queue_annotated(frame, modo, tipo, d)
            return True
        except Exception:
            log_error("captura de fallo %s" % tipo)
            return None

    def _captura_pantalla_fallo(self, tipo, motivo=""):
        """Pantalla completa tal como quedo (que ventana tapa a
        cual): para loop/parada/IdleOn no al frente, donde la
        ventana del juego sola no cuenta la historia. Sincrona."""
        try:
            import mss
            with getattr(mss, "MSS", mss.mss)() as sct:
                mon = sct.monitors[1]
                img = np.array(sct.grab(mon))[:, :, :3][:, :, ::-1]
            img = _difuminar_lista_whatsapp(img)
            return self._save_annotated(
                np.ascontiguousarray(img), "pantalla", tipo,
                {"motivo_captura": motivo or tipo,
                 "estado_captura": getattr(self, "estado", None)})
        except Exception:
            log_error("captura pantalla de fallo %s" % tipo)
            return None

    def _capture_worker(self):
        while True:
            if self._enviando():
                time.sleep(0.2); continue
            if not self._capture_queue:
                time.sleep(0.2); continue
            frame, mode, tipo, det = self._capture_queue.pop(0)
            self._save_annotated(frame, mode, tipo, det)

    def _save_annotated(self, frame, mode, tipo, det):
        """Guarda captura anotada (máx. 30) para el diagnóstico."""
        try:
            img = frame.copy()
            def cruz(x, y, color=(255, 0, 0), r=14):
                cv2.drawMarker(img, (int(x), int(y)), color, cv2.MARKER_CROSS, r * 2, 3)
                cv2.circle(img, (int(x), int(y)), r, color, 2)
            def texto(s, x, y, color=(255, 255, 0)):
                cv2.putText(img, s, (int(x), int(y)), cv2.FONT_HERSHEY_SIMPLEX,
                            0.9, (0, 0, 0), 4, cv2.LINE_AA)
                cv2.putText(img, s, (int(x), int(y)), cv2.FONT_HERSHEY_SIMPLEX,
                            0.9, color, 2, cv2.LINE_AA)
            for p in det.get("puntos_calibracion", []):
                cruz(p[0], p[1])
            for d in det.get("minerales", []):
                cruz(d[0], d[1], (0, 255, 255), 12)
            if det.get("minerales"):
                texto("drops: %d" % len(det["minerales"]), 30, 50,
                      (0, 255, 255))
            if det.get("zona_calibracion"):
                zx0, zy0, zx1, zy1 = det["zona_calibracion"]
                cv2.rectangle(img, (zx0, zy0), (zx1, zy1),
                              (0, 255, 0), 3)
                texto(det.get("texto_zona", "zona medida"),
                      zx0 + 8, zy0 + 34, (0, 255, 0))
            if mode == "darts" and det.get("red") and det.get("rojo_cx") is not None:
                cruz(det["rojo_cx"], det["rojo_cy"], (255, 0, 0))
                if det.get("arm"):
                    hx, hy = det.get("mano") or (0, 0)
                    cruz(hx, hy, (0, 255, 0))
                    cv2.line(img, (int(hx), int(hy)),
                             (int(det["rojo_cx"]), int(det["impacto_y"])), (255, 255, 0), 3)
                    cruz(det["rojo_cx"], det.get("impacto_y") or det["rojo_cy"], (255, 255, 0))
                    texto(f"ang {det.get('angulo_deg') or 0:+.1f} "
                          f"obj {det.get('angulo_objetivo') or 0:+.1f} "
                          f"err pred {det.get('error_px') or 0:+.0f}px "
                          f"viento {det.get('viento_mph') or 0:.0f}mph", 30, 50)
                    if det.get("direccion"):
                        conf = det.get("modelo_confianza") or {}
                        texto(f"{det['direccion']} omega "
                              f"{det.get('omega_deg_s') or 0:+.0f}/s "
                              f"lat {det.get('latencia_total_ms') or 0:.0f}ms "
                              f"modelo {conf.get('nivel', '?')} "
                              f"({conf.get('tiros', 0)} tiros)"
                              + (f"  error real "
                                 f"{det['error_real_px']:+.0f}px"
                                 if det.get("error_real_px") is not None
                                 else ""), 30, 95,
                              (0, 255, 255))
            if mode == "hoops" and det.get("platform"):
                for clave, color in (("plataforma", (0, 255, 0)), ("aro", (255, 0, 0))):
                    if not det.get(clave):
                        continue
                    x, y, w, h = det[clave]
                    cv2.rectangle(img, (x, y), (x + w, y + h), color, 3)
                # diag-1afa5b02: KeyError 'diferencia' al anotar
                # captura de canastas sin aro/diferencia en det.
                texto(f"dif {det.get('diferencia') or 0:+.0f} "
                      f"obj {det.get('objetivo') or 0:+.0f} "
                      f"err {det.get('error_px') or 0:+.0f}px", 30, 50)
            # Resolucion real, sin bajar a 960 (Jose: que se lea
            # bien). Banda con motivo/hora/estado arriba.
            from PIL import Image
            hora = datetime.datetime.now().strftime(
                "%Y-%m-%d %H:%M:%S")
            es_fallo = _es_captura_fallo(tipo)
            titulo = ("FALLO " if es_fallo else "") + \
                "%s (%s)" % (tipo, mode)
            hora_cap = det.get("hora_captura") or hora
            detalle = "captura %s | guardada %s | estado=%s | %s" % (
                hora_cap, hora, det.get("estado_captura")
                or getattr(self, "estado", "-"),
                det.get("motivo_captura") or "")
            imagen = _banda_captura(Image.fromarray(img), titulo,
                                    detalle)
            nombre = (datetime.datetime.now().strftime(
                "%Y%m%d-%H%M%S-%f")[:-3]
                      + f"-{mode}-{tipo}.jpg")
            ruta = os.path.join(self._capture_dir, nombre)
            imagen.save(ruta, quality=92 if es_fallo else 88)
            # Poda: primero las normales viejas; las de fallo son
            # la evidencia y se quedan hasta el final.
            caps = sorted(os.listdir(self._capture_dir))
            sobran = len(caps) - self._max_captures
            if sobran > 0:
                # diag-66fc80ca: las capturas de loop/parada de
                # la sesion no llegaron en el zip. La poda nunca
                # borra capturas de ESTA sesion: son la evidencia
                # del diagnostico que se va a mandar.
                def _de_sesion(c):
                    try:
                        return os.path.getmtime(os.path.join(
                            self._capture_dir, c)) >= _SESION_DESDE - 5
                    except OSError:
                        return False
                normales = [c for c in caps
                            if not _es_captura_fallo(c)
                            and not c.startswith("captura-envio-")
                            and not _de_sesion(c)]
                fallos = [c for c in caps
                          if _es_captura_fallo(c)
                          and not _de_sesion(c)]
                for vieja in (normales + fallos)[:sobran]:
                    try:
                        os.remove(os.path.join(
                            self._capture_dir, vieja))
                    except OSError:
                        pass
            log("CAPTURA", tipo=tipo, modo=mode, archivo=nombre)
            return ruta
        except Exception:
            log_error("guardar captura anotada")
            return None

    def _sonda_constancia(self):
        """Constancia honesta de la sonda de datos directos.
        Jose dio permiso el 2026-12-17 para relanzar una vez con
        depuración remota SOLO LECTURA, a mano por él en Steam; el
        programa nunca cierra ni reabre el juego solo. Si el
        puerto CDP está abierto se lee (cdp_lectura); si no, se
        sigue por pantalla sin inventar datos."""
        sonda = getattr(self, "_sonda", None) or {}
        vias = sonda.get("vias_datos") or {}
        puertos = sonda.get("puertos") or {}
        # Campos estructurados, no subcadenas: el texto crudo
        # siempre trae "remote-debugging"/"cooldown" en las
        # notas y eso marcaba True sin puerto ni clave
        # (diag-0b326e: puertos=[] y constancia decía True).
        hay_puerto = bool(
            puertos.get("depuracion_abiertos")
            or puertos.get("cdp_verificados")
            or (vias.get("depuracion_remota") or {}).get(
                "puertos_cdp_verificados"))
        return {
            "electron": (True if vias.get("electron") else
                         None if not sonda else False),
            "puerto_depuracion": (
                hay_puerto if sonda else None),
            "clave_cooldown_en_disco": (
                False if sonda else None),
            "via_datos_directos": (
                "CDP solo lectura activo" if hay_puerto else
                "esperando que Jose relance el juego a mano con "
                "--remote-debugging-port=9222 en Steam (permiso "
                "ya dado); mientras, pantalla"),
            "cdp_lectura": sonda.get("cdp_lectura"),
            "siguiente_paso": (
                "usar lo leído por CDP si trae globales/claves de "
                "minijuego útiles; pantalla de respaldo"
                if hay_puerto else
                "Jose: Steam > IdleOn > Propiedades > Opciones de "
                "lanzamiento > --remote-debugging-port=9222, "
                "cerrar y reabrir el juego una vez a mano, "
                "dejarlo a mitad de pantalla y abrir el "
                "programa; para quitarlo, borrar esa opción y "
                "reiniciar el juego"),
            "sonda_cruda_resumen": (
                "en sonda-datos-juego.json (no duplicada)"
                if sonda else None)}

    def _summary_dict(self):
        s = {k: 0 for k in ("active_s","frames","frames_darts",
             "frames_hoops","det_red","det_dardo","det_platform",
             "det_rim","clicks","test_clicks")}
        s.update(getattr(self, "stats", {}) or {})
        activo = s["active_s"] + (time.time() - self._active_since
                                   if getattr(self, "_active_since", None) else 0.0)
        def pct(det, tot):
            return round(100.0 * det / tot, 1) if tot else None
        return {"activo_s": round(activo, 1), "fps_ultimo": round(getattr(self, "_fps", 0), 1),
                "frames": s["frames"], "frames_dardos": s["frames_darts"],
                "frames_canastas": s["frames_hoops"],
                "deteccion_pct": {
                    "tablero_rojo": pct(s["det_red"], s["frames_darts"]),
                    "dardo": pct(s["det_dardo"], s["frames_darts"]),
                    "plataforma": pct(s["det_platform"], s["frames_hoops"]),
                    "aro": pct(s["det_rim"], s["frames_hoops"])},
                "clics": s["clicks"], "clics_prueba_habria_dado": s["test_clicks"],
                "cpu_pct_1_nucleo": round(getattr(self, "_cpu_pct", 0)),
                "ram": _ram_proceso_mb(),
                "aprendizaje_auto": getattr(self, "_feedback_counts", {}),
                "sonda_juego": ("en sonda-datos-juego.json "
                                "(no duplicada)"
                                if getattr(self, "_sonda", None)
                                else None),
                "progreso": self._info_progreso(), "motivo_pausa_actual": ((self.cfg.get("desarrollo") or {}).get("motivo_pausa")
                                              or ("pausa manual" if (self.cfg.get("desarrollo") or {}).get("pausa_manual") else "")),
                       "admin_bloqueo_clics": bool(getattr(self, "_admin_bloqueo_clics", False)),
                       "sin_avance": copy.deepcopy(self._sin_avance_info),
                "loop": copy.deepcopy(self._loop_info),
                "parada": copy.deepcopy(getattr(self, "_parada_info", None)),
                "inicio_dardos": {"activo": getattr(self, "_inicio_dardos", False),
                                  "lanzamientos": getattr(self, "_inicio_lanzamientos", 0),
                                  "bbox": getattr(self, "_inicio_bbox", None),
                                  "angulo_objetivo": self.cfg.get("darts_angulo_objetivo"),
                                  "angulo_min_obs": getattr(self, "_angulo_min_obs", None),
                                  "sin_disparo": getattr(self, "_inicio_sin_disparo", 0),
                                  "intentos": getattr(self, "_inicio_intentos", [])},
                "mineria": {"activa": getattr(self, "_mineria_activa", False),
                            "intervalo_ctrl_s": getattr(
                                self, "_ctrl_intervalo", MINERIA_CTRL_INTERVALO_S),
                            "intervalo_manual_s":
                                self._mineria_intervalo_manual(),
                            "pulsaciones_ctrl": getattr(
                                self, "_ctrl_pulsaciones", 0),
                            "minerales_detectados": getattr(
                                self, "_mineria_detectados", 0),
                            "minerales_clicados": getattr(
                                self, "_mineria_clics", 0),
                            "drops_vistos": getattr(
                                self, "_mineria_vistos", 0),
                            "drops_recogidos": getattr(
                                self, "_mineria_recogidos", 0),
                            "drops_no_recogidos": getattr(
                                self, "_mineria_no_recogidos", 0),
                            "ultimos_drops": getattr(
                                self, "_mineria_ultimos_drops", []),
                            "mejor_confianza_mineral": getattr(
                                self, "_mineria_mejor_conf", 0.0),
                            "recogida_cada_s":
                                MINERIA_RECOGIDA_CADA_S,
                            "recogida_en_s": round(max(0.0,
                                getattr(self,
                                        "_mineria_recogida_proxima",
                                        0.0) - time.time()), 1)},
                "mineria_cooldown_ctrl": self._mineria_cal_resumen(),
                "minar_talar": {
                    "contexto_actual": getattr(
                        self, "_contexto_clave_actual", None),
                    "recurso_actual": getattr(
                        self, "_recurso_actual", None),
                    "familia_actual": _familia_recurso(getattr(
                        self, "_recurso_actual", None)),
                    "perfiles": {
                        k: {campo: v.get(campo) for campo in (
                            "recurso", "familia", "sesiones",
                            "tiempo_s", "pulsaciones",
                            "recursos_total", "recursos_por_tipo",
                            "xp_total", "drops_recogidos",
                            "drops_no_recogidos", "ultimo_uso",
                            "herramienta_inferida", "apariencias",
                            "zonas_aparicion", "estrategias",
                            "animacion", "recogida")}
                        | {"cal_elegido": (v.get("cal") or {}).get(
                               "elegido"),
                           "cal_confianza": (v.get("cal") or {}).get(
                               "confianza"),
                           "cal_intervalos_medidos": sorted(
                               (v.get("cal") or {}).get(
                                   "tabla") or {}),
                           "cal_zona_golpe": (v.get("cal") or {}).get(
                               "zona_golpe_frac")}
                        for k, v in self._perfiles_minar_talar(
                        ).items() if isinstance(v, dict)},
                    "confianza_actual": _confianza_perfil(
                        self._perfil_actual()),
                    "candidatos_desconocidos": getattr(self, "_drops_candidatos_diag", []),
                    "descartes_drops": getattr(self,"_drops_descartes",[]),
                    "drops_sin_recoger": getattr(self,"_mineria_ultimos_drops",[]),
                    "pausas_recogida": {"inventario_hasta_en_s": round(max(0.0,getattr(self,"_mineria_recogida_pausa_hasta",0)-time.time()),1),"sitios_pausa": len(getattr(self,"_mineria_sitio_pausa",{}) or {}),"proxima_en_s": round(max(0.0,getattr(self,"_mineria_recogida_proxima",0)-time.time()),1)},
                    "evaluacion_estrategias":
                        _evaluar_estrategias_produccion(
                            (self._perfil_actual() or {}).get(
                                "estrategias"),
                            self._mineria_intervalo_base()),
                    "por_familia": (getattr(
                        self, "_stats_mineria", {}) or {}).get(
                            "por_familia", {}),
                    "nota": "aprendizaje por lugar+recurso: cada "
                            "perfil tiene su zona de golpe, "
                            "umbrales, tabla/elegido y totales; "
                            "huella de escena omitida aqui"},
                "estadisticas_mineria": {
                    **_tasas_mineria(
                        getattr(self, "_stats_mineria", {})
                        or self._stats_mineria_nuevas(), time.time()),
                    "xp_inicial": getattr(
                        self, "_stats_mineria", {}).get("xp_inicial"),
                    "xp_actual": getattr(
                        self, "_stats_mineria", {}).get("xp_actual"),
                    "xp_total_nivel": getattr(
                        self, "_stats_mineria", {}).get(
                            "xp_total_nivel"),
                    "xp_lecturas": getattr(
                        self, "_stats_mineria", {}).get(
                            "xp_lecturas", 0),
                    "xp_fallos": getattr(
                        self, "_stats_mineria", {}).get("xp_fallos", 0),
                    "xp_barra_frac": getattr(
                        self, "_stats_mineria", {}).get(
                            "xp_barra_frac"),
                    "xp_ultima_lectura": getattr(
                        self, "_stats_mineria", {}).get(
                            "xp_ultima_lectura"),
                    "avisos_recientes": getattr(
                        self, "_stats_mineria", {}).get(
                            "avisos_recientes", []),
                    "xp_ganada_barra_respaldo": getattr(
                        self, "_stats_mineria", {}).get(
                            "xp_ganada_barra"),
                    "nota": "totales desde F8; ores/XP de los "
                            "avisos abajo a la izquierda "
                            "(+N EXP / +N ORE / +N LOG), drops "
                            "y barra "
                            "de respaldo; tasas por hora de "
                            "tiempo solo minando"},
                "evidencia_recopilada": {
                    "avisos_ores_xp": "lineas crudas, deltas y "
                        "captura de la zona abajo a la "
                        "izquierda; caracteres desconocidos se "
                        "etiquetan por OCR",
                    "velocidad_ctrl": "impactos visuales del "
                        "pico por bloque de intervalo (metrica "
                        "v4): serie frame a frame, inicios de "
                        "impacto, latencias y capturas "
                        "impacto-pico; EXP/ores del bloque solo "
                        "como estadistica",
                    "digitos_cooldown": "glifos aprendidos y "
                        "lecturas exitosas/fallidas",
                    "tiros": "trayectorias, velocidad de "
                        "plataforma y ajuste de objetivo",
                    "sonda_datos": "solo cambios/novedades si "
                        "no cambio nada",
                    "aprendizaje": getattr(
                        self, "_aprendizaje_total", 0),
                    "ultimo_aprendizaje": getattr(
                        self, "_ultimo_aprendizaje", None)},
                "modelo_dardos": {
                    "metodo": "angulo+direccion+velocidad angular+"
                              "latencia predicen error_y (ridge con "
                              "prior del objetivo aprendido); se "
                              "reajusta con cada tiro observado",
                    "beta": [round(v, 3) for v in
                             self._darts_modelo()[0]],
                    "confianza": self._darts_modelo()[1],
                    "historial": (self.cfg.get(
                        "darts_modelo_hist") or [])[-20:]},
                "modelo_canastas": {
                    "metodo": "dy predicha+velocidad+latencia "
                              "predicen error_x (ridge); se "
                              "reajusta con cada tiro observado",
                    "beta": [round(v, 3) for v in
                             self._hoops_modelo()[0]],
                    "confianza": self._hoops_modelo()[1],
                    "historial": (self.cfg.get(
                        "hoops_modelo_hist") or [])[-20:]},
                "auditoria_metodo": {
                    "cooldown": "banner del juego como autoridad + "
                                "glifos/OCR + confirmacion de "
                                "consistencia + cuenta local + "
                                "re-verificacion al vencer; dato "
                                "directo no disponible (Electron sin "
                                "puerto de depuracion ni clave de "
                                "cooldown en disco)",
                    "mineria": "intervalo Ctrl elegido por "
                               "impactos visuales del pico por "
                               "segundo (v4), no por ores ni EXP "
                               "(solo estadistica); recogida de "
                               "drops cada 10 s sin pausar el "
                               "Ctrl",
                    "envio": "WhatsApp Web ya abierto de Jose "
                             "(metodo que el eligio), chat exacto "
                             "y mensaje nuevo verificado; solo zip",
                    "actualizacion": "raw+API confirman version, "
                                     "hashes, transaccion con "
                                     "rollback y health-check; sin "
                                     "firma (no hay llave que Jose "
                                     "administre)"},
                "cooldowns_ventana": {
                    m: _texto_cooldown(
                        NOMBRES_ACTIVIDAD.get(m, m).capitalize(),
                        getattr(self, "_cd_estado", {}).get(m),
                        time.time())
                    for m in ("darts", "hoops")},
                "lectura_cooldown": {
                    "digitos_conocidos": sorted(
                        self._cargar_glifos("banner")),
                    "digitos_faltantes": [
                        d for d in "0123456789"
                        if d not in self._cargar_glifos("banner")],
                    "lecturas": ("en lecturas_cooldown del "
                                 "diagnostico (no duplicadas): %d"
                                 % len(getattr(
                                     self, "_lecturas_cd", []) or [])),
                    "ultima_por_actividad": {
                        m: getattr(self, "_lectura_cd", {}).get(
                            "ultima_" + m)
                        for m in ("darts", "hoops")},
                    "digitos_aprendidos_sesion": getattr(
                        self, "_lectura_cd", {}).get("aprendidos", 0),
                    "lecturas_exitosas": getattr(
                        self, "_lectura_cd", {}).get("exitos", 0),
                    "lecturas_fallidas": getattr(
                        self, "_lectura_cd", {}).get("fallos", 0),
                    "tiempo_medio_ms": (
                        round(sum(self._lectura_cd["tiempos_ms"])
                              / len(self._lectura_cd["tiempos_ms"]), 1)
                        if getattr(self, "_lectura_cd", {}).get(
                            "tiempos_ms") else None),
                    "cache_hits": getattr(
                        self, "_lectura_cd", {}).get("cache_hits", 0),
                    "ocr_windows": getattr(
                        self, "_ocr_windows_estado", {})},
                "ocr_windows": getattr(self, "_ocr_windows_estado", {}),
                "admin": getattr(self, "_admin_info", {}),
                "sin_clic": {"avisos": getattr(self, "_sin_clic_avisos", 0),
                             "tol_extra_dardos": getattr(self, "_tol_extra_dardos", 1.0),
                             "stats": getattr(self, "_sin_clic_stats", None)},
                "score_juego": getattr(self, "_score_ultimo", None),
                "tablero_cache": (
                    {**self._tablero_cache,
                     "edad_s": round(
                         time.time() - self._tablero_cache["t"], 1)}
                    if getattr(self, "_tablero_cache", None)
                    else None),
                "sonda_constancia": self._sonda_constancia(),
                "recopilacion": self._asegurar_recop().manifiesto(),
                "serie_fps_cpu": list(
                    self._asegurar_recop().serie_fps_cpu[-60:]),
                "fases_tiempos": self._asegurar_recop(
                    ).fases_resumen(),
                "serie_rects_solape_foco": list(
                    self._asegurar_recop().serie_rects[-30:])}

    def _diag_periodico_si_toca(self, ahora=None,
                                importante=False, forzar=False):
        """Jose 03:47: mientras sigue aprendiendo, el archivo
        para Natalia se actualiza solo con lo nuevo, sin esperar
        al atasco. Cada 60 s de corrida o al juntar aprendizaje
        importante (minimo 45 s entre escrituras), en hilo
        aparte con la escritura segura de siempre."""
        if self._enviando():
            return False
        ahora = time.time() if ahora is None else ahora
        if not forzar and not getattr(self, "running", False):
            return False
        # diag-33: regenerar 11.9 MB cada 60 s compite con el
        # juego; el periódico espera a salir de partida.
        if not forzar and getattr(self, "estado", None) == "jugando":
            return False
        ultimo = getattr(self, "_diag_periodico_ultimo", 0)
        espera = 45.0 if importante else 60.0
        if not forzar and ahora - ultimo < espera:
            return False
        if getattr(self, "_diag_periodico_en_curso", None):
            return False
        self._diag_periodico_ultimo = ahora
        self._diag_periodico_en_curso = True
        motivo = ("actualizacion_periodica" if not forzar
                  else "actualizacion_al_pausar")
        def _hilo():
            try:
                ruta = self.create_diagnostic(motivo,
                                              automatico=True)
                log("DIAGNOSTICO_PERIODICO", motivo=motivo,
                    archivo=ruta,
                    aprendizaje_total=getattr(
                        self, "_aprendizaje_total", 0),
                    nota="archivo para Natalia actualizado con "
                         "lo ultimo aprendido")
            except Exception:
                log_error("diagnostico periodico")
            finally:
                self._diag_periodico_en_curso = None
        threading.Thread(target=_hilo, daemon=True).start()
        return True

    def create_diagnostic(self, motivo="manual", automatico=False):
        """Actualiza EL diagnóstico (nombre fijo) para Natalia.

        Siempre diagnostico-natalia.zip junto al exe, sobrescrito en
        cada generación automática o manual: Jose manda siempre el
        mismo archivo y trae lo último. Motivo y hora quedan dentro.
        Durante el envío solo el propio envío regenera (para no
        reescribir el zip que WhatsApp está adjuntando).
        """
        if self._enviando() and not str(motivo).startswith(
                ("envio_desarrollo", "envio_whatsapp")):
            log("DIAGNOSTICO_OMITIDO_ENVIANDO", motivo=motivo,
                nota="mandando el diagnóstico: no reescribo el zip")
            return None
        with _diag_lock:
            return self._create_diagnostic_locked(motivo, automatico)

    def _create_diagnostic_locked(self, motivo="manual", automatico=False):
        import zipfile
        self._summary("diagnóstico " + motivo)
        nombre = DIAGNOSTICO_NOMBRE
        ruta = os.path.join(EXE_DIR, nombre)  # junto al exe, no en data
        # Escritura segura: primero a un temporal en la misma carpeta y
        # al final reemplazar de golpe. Si Jose está mandando el zip
        # justo en ese momento, nunca queda un archivo a medias.
        ruta_tmp = os.path.join(
            EXE_DIR, f".diagnostico-natalia.tmp-{os.getpid()}.zip")
        generado = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            with _log_lock:
                _log_fh.flush()
            ajustes = {"modo": self._modo_actual(), "modo_prueba": self._es_prueba(),
                       "checkboxes_hacer": self._hacer(),
                       "checkboxes_texto": self._texto_hacer(),
                       "estado": self.estado, "actividad": self.actividad,
                       "motivo_diagnostico": motivo,
                       "diagnostico_archivo": nombre,
                       "diagnostico_actualizado": generado,
                       "diagnostico_automatico": automatico,
                       "version_programa": PROGRAMA_VERSION,
                       "modo_desarrollo": bool(
                           (self.cfg.get("desarrollo") or {})
                           .get("activo")),
                       "envio_whatsapp": {
                           # diag-33: solo últimos 3 intentos;
                           # el historial completo inflaba el zip.
                           "intentos": [
                               {**_it, "chat": "(redactado)"}
                               if isinstance(_it, dict) else _it
                               for _it in ((self.cfg.get(
                                   "desarrollo") or {}).get(
                                       "envio_intentos", [])
                                   or [])[-3:]],
                           "nota": "cada intento de mandar el "
                                   "diagnóstico por WhatsApp Web: "
                                   "vía, paso donde falló, error, "
                                   "hora y reintentos"},
                       "captura_envio": {
                           "archivo": (os.path.basename(
                               self._captura_envio_ruta)
                               if getattr(self,
                                          "_captura_envio_ruta",
                                          None) else None),
                           "error": getattr(
                               self, "_captura_envio_error", None),
                           "nota": "captura de pantalla de la PC "
                                   "al mandar el diagnóstico "
                                   "(juego + programa); va solo "
                                   "dentro del zip en "
                                   "capturas/captura-envio.jpg, "
                                   "ya no como imagen en el chat"},
                       "sin_avance": self._sin_avance_info,
                       "loop": self._loop_info,
                       "parada": getattr(self, "_parada_info", None),
                       "progreso": self._info_progreso(),
                       "estado_completo": self._estado_completo,
                       "ventana_juego": list(self._ventana) if self._ventana else None,
                       "cooldown_hasta": copy.deepcopy(self.cooldown_hasta),
                       "cooldown_confirmado_sesion": sorted(
                           getattr(self, "cooldown_confirmado", [])),
                       "cooldown_tiempo_confirmado": sorted(
                           getattr(self, "cooldown_tiempo_confirmado", [])),
                       "intentos": copy.deepcopy(self.intentos), "sin_confirmar": copy.deepcopy(self.sin_confirmar),
                       "ocr_windows": getattr(self, "_ocr_windows_estado", {}),
                       "admin": getattr(self, "_admin_info", {}),
                       "capturas": [
                           {"archivo": c,
                            "fallo": _es_captura_fallo(c)}
                           for c in sorted(os.listdir(
                               self._capture_dir))
                           if os.path.getmtime(os.path.join(
                               self._capture_dir, c))
                           >= _SESION_DESDE - 5],
                       "eventos": copy.deepcopy(list(_EVENTOS_DIAG)),
                       "salidas": {
                           "conteo": {
                               c: sum(1 for e in _EVENTOS_DIAG
                                      if e.get("clase") == c)
                               for c in CLASES_SALIDA},
                           "ultimas": {
                               c: [_linea_corta_salida(l)
                                   for cl, l in _salida_lineas
                                   if cl == c][-40:]
                               for c in CLASES_SALIDA}},
                       "partidas": copy.deepcopy(getattr(self, "_partidas", {})),
                       "historial_partidas": getattr(
                           self, "_historial_partidas", []),
                       "origen_arranque": getattr(
                           self, "_origen_arranque", None),
                       "lecturas_cooldown": getattr(
                           self, "_lecturas_cd", []),
                       "tiros": getattr(self, "_tiros_diag", []),
                       "sin_clic_historial": getattr(
                           self, "_sin_clic_historial", []),
                       "ventana_programa": {
                           "guardada": self.cfg.get("ventana"),
                           "actual": list(getattr(
                               self, "_ventana_guardada", ()) or ()),
                           "rect_programa": list(getattr(
                               self, "_rect_programa", None) or ()),
                           "rect_juego": list(getattr(
                               self, "_ventana", None) or ()),
                           "solape_px": _solape_interior(
                               getattr(self, "_rect_programa", None),
                               getattr(self, "_ventana", None)),
                           "metodo": "sin solape: hueco libre o "
                                     "pantalla partida moviendo el "
                                     "juego; si no se puede, el "
                                     "programa se minimiza"},
                       "recopilacion": {
                           "manifiesto": self._asegurar_recop(
                               ).manifiesto(),
                           "nota": "completa en recopilacion.json; "
                                   "no duplicada aqui"},
                       "cfg": self.cfg, "resumen": self._summary_dict(),
                       "python": sys.version.split()[0], "plataforma": platform.platform(),
                       "log": os.path.basename(LOG_PATH)}
            # Jose 03:47: optimizar lo que se manda. Fuera lo
            # irrelevante/repetido, conserva evidencia de
            # fallos, tablas y ultima captura; el resumen dice
            # que se descarto/resumio con conteos.
            descartado = {}
            try:
                cfg_diag = copy.deepcopy(self.cfg)
                dev_diag = cfg_diag.get("desarrollo") or {}
                if dev_diag.get("envio_intentos"):
                    descartado["envio_intentos_omitidos"] = max(
                        0, len(dev_diag["envio_intentos"]) - 3)
                    dev_diag["envio_intentos"] = \
                        dev_diag["envio_intentos"][-3:]
                if dev_diag.get("chat_whatsapp"):
                    dev_diag["chat_whatsapp"] = "(redactado)"
                ajustes["cfg"] = cfg_diag
            except Exception:
                pass
            sonda_res, sonda_omitido = _resumir_sonda(self._sonda)
            descartado.update(sonda_omitido)
            ajustes = _sin_nulos(ajustes)
            with zipfile.ZipFile(ruta_tmp, "w", zipfile.ZIP_DEFLATED) as z:
                # log: ultimas 600 lineas (eventos/decisiones
                # recientes) + conteo de lo omitido por etiqueta
                try:
                    with open(LOG_PATH, encoding="utf-8",
                              errors="replace") as fh:
                        lineas = fh.readlines()
                except Exception:
                    lineas = []
                if len(lineas) > 1500:
                    omitidas = lineas[:-1500]
                    conteo = {}
                    for l in omitidas:
                        m = re.search(r"\[([A-Z_]+)\]", l)
                        if m:
                            conteo[m.group(1)] = conteo.get(
                                m.group(1), 0) + 1
                    descartado["log_lineas_omitidas"] = len(omitidas)
                    descartado["log_omitido_por_etiqueta"] = conteo
                    lineas = lineas[-1500:]
                z.writestr("log/" + os.path.basename(LOG_PATH),
                           "".join(lineas))
                z.writestr("ajustes-y-resumen.json",
                           json.dumps(ajustes, indent=1, ensure_ascii=False))
                recop = self._asegurar_recop()
                z.writestr("recopilacion.json", json.dumps(
                    recop.para_diagnostico(), indent=1,
                    ensure_ascii=False))
                frames_zip, frames_manifiesto = \
                    recop.frames_para_zip()
                descartado["recopilacion_manifiesto"] = \
                    recop.manifiesto()
                descartado["recopilacion_frames_zip"] = \
                    frames_manifiesto
                for nombre_f, jpeg_f in frames_zip:
                    z.writestr("recopilacion/frames/" + nombre_f,
                               jpeg_f)
                if sonda_res:
                    z.writestr("sonda-datos-juego.json",
                               json.dumps(sonda_res, indent=1, ensure_ascii=False))
                z.writestr("LEEME-diagnostico.txt",
                           "Diagnóstico IdleOn minijuegos para Natalia.\n"
                           f"Motivo: {motivo}.\n"
                           f"Actualizado: {generado}.\n"
                           "Este archivo siempre se llama diagnostico-natalia.zip "
                           "y se sobrescribe en cada generación: trae lo último.\n"
                           "Trae: eventos con hora y clase (funcionamiento/\n"
                           "errores/logros), cada tiro (ángulo/dy, objetivo,\n"
                           "resultado, error), historial sin-clic, cooldowns, minería,\n"
                           "cada lectura de cooldown (patrón, confianza por\n"
                           "dígito, aceptada o sospechosa) con recorte del banner,\n"
                           "pasos del envío WhatsApp, loop, aprendizaje/tablas, sonda\n"
                           "de datos directos, log, ajustes/calibración y capturas\n"
                           "anotadas por evento a resolucion real con motivo/hora;\n"
                           "las de fallo (loop, tiro fallado, WhatsApp) nunca\n"
                           "se descartan por parecerse.\n"
                           "recopilacion.json + recopilacion/frames/: buffer\n"
                           "circular congelado en tiro/fallo/loop/cooldown\n"
                           "dudoso/envio (secuencia de frames, detecciones\n"
                           "crudas/rechazadas, vuelo completo, clic/latencia,\n"
                           "fases, fps/cpu, rects/solape/foco, avisos/XP\n"
                           "crudos, lecturas cooldown con crop/glifos/\n"
                           "candidatos, pasos WhatsApp, snapshots) con\n"
                           "manifiesto de que se descarto y por que.\n"
                           "Las capturas de tiro (antes/clic/resultado/\n"
                           "inicio) y de pasos WhatsApp van protegidas: la\n"
                           "poda las conserva primero y nombra en el\n"
                           "manifiesto cualquier omitida.\n")
                # Solo capturas de ESTA sesión: las de corridas
                # anteriores confundían (diag-unico traía canastas
                # viejas en una corrida solo de dardos).
                caps = [c for c in sorted(os.listdir(self._capture_dir))
                        if os.path.getmtime(os.path.join(
                            self._capture_dir, c)) >= _SESION_DESDE - 5
                        and not c.startswith("captura-envio-")]
                # Jose: capturas de fallo bien sacadas y que la
                # optimizacion NO las descarte por parecerse.
                # Fallos primero (todos, resolucion real, JPG
                # q92); normales despues, una por tipo y sin
                # casi-identicas, a 1280 q85. Tope total 32.
                from PIL import Image
                import io as _io
                hashes, por_tipo, elegidas = [], {}, []
                ordenadas = sorted(
                    caps, key=lambda c: (
                        0 if _es_captura_fallo(c) else 1, c),
                    reverse=False)
                # dentro de cada grupo, las mas recientes primero
                # diag-63da: las capturas de tiros de dardos NO
                # vinieron en el zip (podadas por el tope, solo
                # referencias en JSON): imposible ver tiro por
                # tiro. Secuencia de tiro (antes/clic/resultado/
                # inicio) y pasos WhatsApp protegidos: entran
                # primero, completos por tiro reciente, y el
                # manifiesto nombra cualquier omitida.
                def _protegida(c):
                    return ("-tiro-" in c
                            or "whatsapp-paso-" in c
                            or "whatsapp-fallo" in c)
                protegidas_caps = [c for c in reversed(caps)
                                   if _protegida(c)]
                fallos_caps = [c for c in reversed(caps)
                               if _es_captura_fallo(c)
                               and not _protegida(c)]
                normales_caps = [c for c in reversed(caps)
                                 if not _es_captura_fallo(c)
                                 and not _protegida(c)]
                # diag-f8732837: protegidas recientes llenaron
                # el tope 40 con tiros de dardos y expulsaron
                # canastas y no_observable. Fallo real primero
                # y tiros intercalados por actividad.
                def _fallo_real(c):
                    return any(k in c for k in (
                        "no_observable", "whatsapp-fallo",
                        "loop", "fallo"))
                fallos_reales = [c for c in reversed(caps)
                                 if _fallo_real(c)]
                resto_prot = [c for c in protegidas_caps
                              if c not in fallos_reales]
                _por_act = {}
                for c in resto_prot:
                    _act = ("hoops" if "hoops" in c else
                            "darts" if "darts" in c else "otro")
                    _por_act.setdefault(_act, []).append(c)
                intercaladas = []
                while any(_por_act.values()):
                    for _act in ("hoops", "darts", "otro"):
                        if _por_act.get(_act):
                            intercaladas.append(
                                _por_act[_act].pop(0))
                orden_caps = (fallos_reales + intercaladas
                              + fallos_caps + normales_caps)
                for cap in orden_caps:
                    tipo = re.sub(r"^\d+-\d+-", "", cap)
                    tipo = re.sub(r"\.(png|jpg)$", "", tipo)
                    es_fallo = _es_captura_fallo(tipo)
                    if not es_fallo and tipo in por_tipo:
                        descartado["capturas_repetidas_tipo"] = \
                            descartado.get(
                                "capturas_repetidas_tipo", 0) + 1
                        continue
                    img = cv2.imread(os.path.join(
                        self._capture_dir, cap))
                    if img is None:
                        descartado["capturas_ilegibles"] = descartado.get("capturas_ilegibles", 0) + 1
                        descartado.setdefault("capturas_ilegibles_nombres", []).append(cap)
                        continue
                    if not es_fallo:
                        gris = cv2.cvtColor(
                            img, cv2.COLOR_BGR2GRAY)
                        h = _hash_perceptual(gris)
                        if any(int((h != otro).sum()) <= 6
                               for otro in hashes):
                            descartado[
                                "capturas_casi_identicas"] = \
                                descartado.get(
                                    "capturas_casi_identicas",
                                    0) + 1
                            continue
                        hashes.append(h)
                    por_tipo[tipo] = por_tipo.get(tipo, 0) + 1
                    elegidas.append((cap, img, es_fallo))
                    if len(elegidas) >= 40:
                        restantes = [c for c in orden_caps
                                     if c not in [e[0] for e in elegidas]]
                        descartado["capturas_omitidas_tope_40"] = len(restantes)
                        descartado["capturas_fallo_omitidas_tope"] = sum(
                            1 for c in restantes if _es_captura_fallo(c))
                        descartado["capturas_protegidas_omitidas"] = [
                            c for c in restantes if _protegida(c)]
                        descartado["capturas_omitidas_nombres"] = restantes
                        break
                descartado["capturas_protegidas_incluidas"] = sum(
                    1 for c, _, _f in elegidas if _protegida(c))
                descartado["capturas_incluidas"] = len(elegidas)
                descartado["capturas_fallo_incluidas"] = sum(
                    1 for _, _, f in elegidas if f)
                _presupuesto_caps = [10 * 1024 * 1024]
                for cap, img, es_fallo in reversed(elegidas):
                    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
                    rgb = _difuminar_panel_chat_juego(rgb)
                    tope = 1920 if es_fallo else 1280
                    if rgb.shape[1] > tope:
                        esc = tope / rgb.shape[1]
                        rgb = cv2.resize(rgb, None, fx=esc,
                                         fy=esc)
                    buf = _io.BytesIO()
                    Image.fromarray(rgb).save(
                        buf, format="JPEG",
                        quality=92 if es_fallo else 85)
                    base = re.sub(r"\.(png|jpg)$", "", cap)
                    _bytes_cap = buf.getvalue()
                    if len(_bytes_cap) > _presupuesto_caps[0] \
                            and not _protegida(cap):
                        descartado[
                            "capturas_omitidas_tope_bytes"] = \
                            descartado.get(
                                "capturas_omitidas_tope_bytes",
                                0) + 1
                        continue
                    _presupuesto_caps[0] -= len(_bytes_cap)
                    z.writestr("capturas/" + base + ".jpg",
                               _bytes_cap)
                # La captura del envío siempre dentro, sin que
                # la optimización la descarte por repetida.
                ruta_cap_envio = getattr(
                    self, "_captura_envio_ruta", None)
                if ruta_cap_envio and os.path.exists(ruta_cap_envio):
                    with open(ruta_cap_envio, "rb") as fh:
                        z.writestr("capturas/captura-envio.jpg",
                                   fh.read())
                if self._last_full is not None:
                    from PIL import Image
                    import io
                    fr = self._last_full
                    H, W = fr.shape[:2]
                    fr = _difuminar_panel_chat_juego(fr)
                    recortes = {
                        "pantalla-completa.jpg": fr,
                        "banner-arriba-derecha.jpg":
                            fr[:int(H * 0.42), int(W * 0.55):]}
                    descartado["recortes_omitidos"] = (
                        "inventario-derecha y centro-dialogo: "
                        "duplican la pantalla completa")
                    for rn, rc in recortes.items():
                        buf = io.BytesIO()
                        Image.fromarray(rc).save(
                            buf, format="JPEG", quality=90)
                        z.writestr("recortes/" + rn, buf.getvalue())
                z.writestr("optimizacion.json", json.dumps(
                    {"descartado_o_resumido": descartado,
                     "nota": "conserva log reciente, tablas, "
                             "capturas de fallos y una por "
                             "tipo de evento, ultima pantalla "
                             "y sonda solo con cambios"},
                    indent=1, ensure_ascii=False))
            # Reemplazo de golpe; en Windows puede fallar si el zip está
            # abierto (p. ej. Jose lo está mandando): reintentar unos
            # segundos antes de rendirse. El anterior queda intacto
            # hasta que el reemplazo entra completo.
            for intento in range(20):
                try:
                    os.replace(ruta_tmp, ruta)
                    break
                except OSError:
                    if intento == 19:
                        raise
                    time.sleep(0.25)
            log("DIAGNOSTICO", archivo=ruta, bytes=os.path.getsize(ruta),
                motivo=motivo, automatico=automatico, actualizado=generado)
            if not motivo.startswith("actualizacion_"):
                self._set_status(
                    f"Diagnóstico actualizado en {nombre} junto "
                    "al programa — ese es el que debes mandar a "
                    "Natalia.")
            try:    # check inferior ✓ (puede venir de otro hilo)
                self.root.after(0, self._actualizar_check_diagnostico)
            except Exception:
                pass
            if not automatico:
                messagebox.showinfo("Diagnóstico",
                                    f"Listo, actualizado:\n{ruta}\n\n"
                                    "Ese es el archivo que debes mandar por "
                                    "WhatsApp; siempre se llama igual y trae "
                                    "lo último.")
            return ruta
        except Exception:
            try:
                if os.path.exists(ruta_tmp):
                    os.remove(ruta_tmp)
            except Exception:
                pass
            log_error("crear diagnóstico")
            if not automatico:
                messagebox.showerror("Diagnóstico", "No se pudo crear; revisa el log.")
            return None

    # ---------- máquina de estados / aprendizaje / recuperación ----------
    # ---------- checkboxes de Jose: Minar / Dardos / Canastas ----

    # ---------- modo desarrollo: envío + auto-actualización ------
    def _dev_cfg(self):
        dev = self.cfg.get("desarrollo")
        if not isinstance(dev, dict):
            dev = {}
            self.cfg["desarrollo"] = dev
        return dev

    def _al_cambiar_desarrollo(self):
        dev = self._dev_cfg()
        dev["activo"] = bool(self.check_desarrollo.get())
        self._desarrollo_cache = dev["activo"]
        self._persistir()
        log("MODO_DESARROLLO", activo=dev["activo"])
        if dev["activo"]:
            if not (dev.get("chat_whatsapp") or "").strip():
                self._dev_estado = (
                    "Modo desarrollo: escribe arriba el nombre "
                    "del chat de WhatsApp tal como aparece. "
                    "La primera vez escaneas el QR una vez.")
            else:
                self._dev_estado = (
                    "Modo desarrollo activo: mando el diagnóstico "
                    "por WhatsApp Web cuando tenga datos "
                    "suficientes.")
        else:
            self._dev_estado = ""
        try:
            self.dev_label.set(self._dev_estado)
        except Exception:
            pass

    def _guardar_chat_whatsapp(self):
        dev = self._dev_cfg()
        dev["chat_whatsapp"] = self.chat_whatsapp.get().strip()
        self._chat_cache = dev["chat_whatsapp"]
        self._persistir()

    def _dev_solo_minar(self, arrancar=False):
        """Tras mandar el diagnóstico: solo minar, dardos y
        canastas desactivados (checkboxes reflejándolo) y
        seguir minando mientras llega la versión nueva. Con
        arrancar=False (pausa manual de Jose) solo desmarca:
        no rearranca en esta corrida."""
        dev = self._dev_cfg()
        if not dev.get("hacer_previo"):
            dev["hacer_previo"] = self._hacer()
        dev["esperando_actualizacion"] = True
        self._persistir()
        self._set_checks_hacer({"minar": True, "darts": False,
                                "hoops": False})
        if self.running or arrancar:
            # Soltar lo que hubiera en curso y re-detectar: sin
            # esto, un estado «esperando»/«cooldown»/«aviso»/
            # «presion_larga» con la partida en pantalla se
            # quedaba esperando a Jose (minijuego no marcado)
            # o aceptaba el aviso, sin llegar nunca a minar.
            # En «aprendiendo» el bucle sale con EXIT del
            # minijuego no marcado y pasa a minería continua.
            self._soltar_mouse()
            self._tiro_pendiente = None
            self._inicio_dardos = False
            self._learn = {"modo": None, "buenos": 0,
                           "muestras": []}
            self.actividad = None
            self._set_estado(
                "aprendiendo",
                "diagnóstico mandado: solo minar, re-detecto")
        log("DESARROLLO_SOLO_MINAR",
            hacer=self._hacer(), corriendo=bool(self.running),
            arrancar=bool(arrancar),
            nota="diagnóstico mandado; Dardos y Canastas "
                 "desmarcados, solo mino mientras Natalia "
                 "sube la versión nueva"
                 if (self.running or arrancar) else
                 "diagnóstico mandado; Dardos y Canastas "
                 "desmarcados, pero sigo en pausa porque "
                 "pausaste tú en esta corrida")
        # Jose: en cuanto se manda, la pantalla de IdleOn
        # regresa al frente otra vez para seguir solo minando
        # (WhatsApp Web se llevó el frente para mandar). Si no
        # llega al frente es fallo: paro y mando diagnóstico.
        if not self._asegurar_idleon_al_frente(
                "tras mandar el diagnóstico, para seguir minando"):
            self.running = False
            self._terminar_mineria("IdleOn no llegó al frente")
            self._set_estado(
                "pausa", "IdleOn no llegó al frente: me detuve")
            return False
        # Jose: despues de enviar, volver al juego y seguir solo
        # minando. Si la parada lo habia detenido, arrancar de
        # nuevo ya con solo Minar marcado (aplicar va antes en
        # la cola de la ventana).
        if arrancar and not self.running:
            def _arrancar():
                if not self.running:
                    self.toggle("tras_envio_solo_minar")
                    log("DESARROLLO_SOLO_MINAR_ARRANQUE",
                        hacer=self._hacer(),
                        nota="IdleOn al frente verificado; sigo "
                             "solo minando mientras Natalia "
                             "actualiza")
            try:
                self.root.after(0, _arrancar)
            except Exception:
                _arrancar()
        return True

    def _dev_autoarrancar(self, origen="apertura"):
        """Comenzar solo sin F8 con Minar/Dardos/Canastas.

        origen="actualizacion": reinicio tras auto-actualizar.
        origen="apertura": Jose abrió el programa con modo
        desarrollo ya marcado (regla 2026-12-17: arranca solo
        aunque hubiera pausa manual de antes de cerrar; esa
        pausa previa se limpia aquí. Una pausa que Jose haga
        durante esta corrida sí manda hasta reabrir)."""
        tras_actualizar = (origen == "actualizacion")
        contexto = ("tras actualizar" if tras_actualizar
                    else "al abrir en modo desarrollo")
        if self._enviando():
            try:
                self.root.after(2000, self._dev_autoarrancar,
                                origen)
            except Exception:
                pass
            return
        if getattr(self, "_pausa_manual_en_corrida", False):
            # Jose ya pausó a mano en esta corrida (p. ej.
            # entre el primer intento y un reintento): no
            # rearrancar a escondidas.
            log("PAUSA_MOTIVO",
                motivo="pausa manual de Jose en esta corrida",
                nota="autoarranque %s cancelado: sigo pausado "
                     "hasta que Jose dé F8 o reabra" % contexto)
            return
        dev = self._dev_cfg()
        dev["autoarranque"] = False
        dev["esperando_actualizacion"] = False
        dev["hacer_previo"] = None
        if not tras_actualizar and not dev.get("activo"):
            # Desmarcó modo desarrollo antes de que arrancara.
            self._persistir()
            self._set_status(
                "En pausa: desmarcaste modo desarrollo antes "
                "de que arrancara solo. Pulsa F8 y sigo.")
            log("DESARROLLO_AUTOARRANQUE_CANCELADO",
                origen=origen,
                nota="modo desarrollo ya no está marcado: "
                     "quedo en pausa hasta F8")
            return
        pausa_previa = bool(dev.get("pausa_manual"))
        if dev.get("activo"):
            # La regla nueva manda sobre la pausa de antes de
            # cerrar/actualizar: se limpia al arrancar.
            dev["pausa_manual"] = False
            dev["motivo_pausa"] = ""
        self._persistir()
        # Jose 2026-12-17: con modo desarrollo activo inicia
        # con TODAS activadas (Minar, Dardos y Canastas), no
        # restaura lo previo. Modo desarrollo sigue activo.
        if dev.get("activo"):
            self._set_checks_hacer({"minar": True, "darts": True,
                                    "hoops": True})
        # Fuera de desarrollo se conservan los checkboxes que
        # Jose dejo marcados antes de actualizar.
        if dev.get("pausa_manual"):
            # Solo queda este caso sin modo desarrollo (p. ej.
            # actualizó corriendo fuera de desarrollo y Jose
            # había pausado): se respeta y se dice claro.
            self._set_status(
                "Actualicé y dejé Minar, Dardos y Canastas "
                "marcados, pero NO arranco solo porque pausaste "
                "tú antes de actualizar. Pulsa F8 y sigo.")
            log("PAUSA_MOTIVO",
                motivo="pausa manual de Jose antes de actualizar",
                nota="autoarranque respetado: sigo en pausa "
                     "hasta F8")
            return
        if tras_actualizar:
            self._set_status(
                "Actualicé%s: arranco solo con Minar, Dardos "
                "y Canastas…"
                % (" en modo desarrollo" if dev.get("activo")
                   else ""))
        else:
            self._set_status(
                "Modo desarrollo activo al abrir: arranco solo "
                "con Minar, Dardos y Canastas, sin F8…")
        log("DESARROLLO_AUTOARRANQUE_TODAS",
            hacer=self._hacer(), origen=origen,
            pausa_manual_previa=pausa_previa,
            nota="%s: Minar, Dardos y Canastas activadas%s"
                 % (contexto,
                    "; pausa manual previa limpiada"
                    if pausa_previa and dev.get("activo")
                    else ""))
        log("DESARROLLO_AUTOARRANQUE", origen=origen,
            nota="versión nueva: comienzo solo y sigo recopilando"
                 if tras_actualizar else
                 "modo desarrollo marcado al abrir: comienzo "
                 "solo sin F8 y sigo recopilando")
        # diag-c201: arrancó con Chrome/WhatsApp tapando el juego
        # y buscó ITEMS sobre el chat. Sin IdleOn al frente no
        # arranco a ciegas: paro con motivo y mando diagnóstico.
        if not self._asegurar_idleon_al_frente(
                "%s, para comenzar solo" % contexto):
            if not getattr(self, "_autoarranque_reintento", False):
                self._autoarranque_reintento = True
                self._set_status(
                    "%s, pero IdleOn no llegó al frente: "
                    "reintento en 5 s antes de quedarme en pausa."
                    % ("Actualicé" if tras_actualizar else
                       "Modo desarrollo activo al abrir"))
                log("PAUSA_MOTIVO",
                    motivo="IdleOn no llego al frente %s; "
                           "reintento en 5 s" % contexto)
                self.root.after(5000, self._dev_autoarrancar,
                                origen)
                return
            dev["motivo_pausa"] = (
                "no pude traer IdleOn al frente %s" % contexto)
            self._persistir()
            self._set_status(
                "En pausa: no pude traer IdleOn al frente %s. "
                "Deja el juego visible y pulsa F8." % contexto)
            log("PAUSA_MOTIVO",
                motivo="IdleOn no llego al frente %s" % contexto,
                nota="quedo en pausa con el motivo en ventana")
            return
        if not self.running:
            self.toggle("desarrollo")
        if not self.running:
            dev["motivo_pausa"] = "el autoarranque no pudo iniciar"
            self._persistir()
            self._set_status(
                "En pausa: el autoarranque %s no pudo iniciar. "
                "Pulsa F8 y sigo." % contexto)
            log("PAUSA_MOTIVO",
                motivo="autoarranque %s no inicio" % contexto)

    def _traer_idleon_al_frente(self, contexto=""):
        """Trae la ventana DEL JUEGO («Legends Of Idleon») al
        frente y VERIFICA que quedó enfocada. diag-c201: buscaba
        «idleon» en el título y la primera coincidencia era la
        ventana del propio programa («IdleOn minijuegos — ...»):
        se traía a sí mismo al frente, devolvía True sin anotar
        nada, y el juego seguía tapado por Chrome/WhatsApp Web
        mientras buscaba ITEMS sobre el chat. Ahora: solo
        ventanas Legends+IdleOn, nunca las de este proceso,
        reintentos (restaurar, BringWindowToTop, AttachThreadInput,
        tecla Alt contra el bloqueo de foco de Windows) y
        verificación con GetForegroundWindow. Queda en el log."""
        if os.name != "nt":
            return True
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            ventanas = _ventanas_juego().get("ventanas") or []
            candidatos = []
            for v in ventanas:
                hwnd = int(v.get("hwnd") or 0)
                if not hwnd:
                    continue
                pid = wintypes.DWORD(0)
                user32.GetWindowThreadProcessId(
                    hwnd, ctypes.byref(pid))
                if pid.value == os.getpid():
                    continue  # nunca la ventana del programa
                x0, y0, x1, y1 = v["rect"]
                candidatos.append(
                    (bool(v.get("enfocada")),
                     (x1 - x0) * (y1 - y0), hwnd, v.get("titulo")))
            if not candidatos:
                log("ERROR", contexto="idleon_al_frente",
                    detalle="no encontré la ventana Legends Of "
                            "Idleon (%s)" % contexto)
                return False
            candidatos.sort(reverse=True)
            _, _, hwnd, titulo = candidatos[0]
            self._ventana_hwnd = hwnd
            for intento in range(1, 4):
                if user32.GetForegroundWindow() == hwnd:
                    break
                if user32.IsIconic(hwnd):
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                else:
                    user32.ShowWindow(hwnd, 5)  # SW_SHOW
                user32.BringWindowToTop(hwnd)
                if intento == 2:
                    # AttachThreadInput: compartir cola de entrada
                    # con la ventana enfocada suelta el bloqueo
                    fg = user32.GetForegroundWindow()
                    hilo_fg = user32.GetWindowThreadProcessId(
                        fg, None) if fg else 0
                    hilo_mio = kernel32.GetCurrentThreadId()
                    if hilo_fg and hilo_fg != hilo_mio:
                        user32.AttachThreadInput(
                            hilo_mio, hilo_fg, True)
                        user32.SetForegroundWindow(hwnd)
                        user32.AttachThreadInput(
                            hilo_mio, hilo_fg, False)
                elif intento == 3:
                    # Alt pulsado: Windows deja pasar el cambio
                    # de foco si hubo tecla reciente
                    user32.keybd_event(0x12, 0, 0, 0)
                    user32.SetForegroundWindow(hwnd)
                    user32.keybd_event(0x12, 0, 2, 0)
                else:
                    user32.SetForegroundWindow(hwnd)
                time.sleep(0.18)
            ok = user32.GetForegroundWindow() == hwnd
            foco = _ventanas_juego().get("foco_titulo")
            log("IDLEON_AL_FRENTE", ok=ok, titulo=titulo,
                foco=foco, contexto=contexto or "-",
                nota="ventana del juego enfocada y verificada"
                     if ok else
                     "no pude traer IdleOn al frente")
            if not ok:
                log("ERROR", contexto="idleon_al_frente",
                    detalle="IdleOn no llegó al frente (%s); el "
                            "foco quedó en «%s»"
                            % (contexto, foco))
            return ok
        except Exception as e:
            log_error("traer IdleOn al frente")
            log("ERROR", contexto="idleon_al_frente",
                detalle="error trayendo IdleOn al frente (%s): %s"
                        % (contexto, e))
            return False

    def _asegurar_idleon_al_frente(self, contexto):
        """True si IdleOn quedó al frente. Si no, es un fallo:
        se anota, sale en la Salida y en modo desarrollo se
        manda el diagnóstico con captura, una vez por episodio
        (Jose 2026-12-17)."""
        if self._enviando():
            return False
        if self._traer_idleon_al_frente(contexto):
            self._frente_fallo_episodio = False
            # Jose: al traer el juego al frente, tambien la
            # ventana del programa, en su mitad izquierda.
            self._colocar_ventana_frente()
            return True
        if not getattr(self, "_frente_fallo_episodio", False):
            self._frente_fallo_episodio = True
            self._registrar_parada(
                "ventana_idleon_no_al_frente",
                "la ventana de IdleOn no llegó al frente %s; "
                "sin el juego visible no sigo a ciegas"
                % contexto)
        return False

    def _registrar_parada(self, motivo, detalle, detiene=True):
        """Parada/fallo no manual: motivo en Salida y diagnóstico
        y, en modo desarrollo, envío solo por WhatsApp Web con
        captura, sin esperar recopilación, una vez por parada.
        Pausa/F9/cierre de Jose NO pasan por aquí."""
        self._parada_seq = getattr(self, "_parada_seq", 0) + 1
        info = {"id": self._parada_seq, "motivo": motivo,
                "detalle": detalle, "detiene": bool(detiene),
                "hora": datetime.datetime.now().isoformat(
                    timespec="seconds"),
                "estado": getattr(self, "estado", None),
                "actividad": getattr(self, "actividad", None),
                "version": PROGRAMA_VERSION}
        self._parada_info = info
        if self._enviando():
            log("PARADA_DURANTE_ENVIO", motivo=motivo,
                detalle=detalle,
                nota="queda anotada; su envío sale al terminar "
                     "el envío en curso, sin robar el foco")
            return info
        log("ERROR", contexto="parada", motivo=motivo,
            detalle=detalle,
            nota="me detuve por esto; en modo desarrollo mando "
                 "el diagnóstico solo con captura"
                 if detiene else
                 "fallo anotado; en modo desarrollo mando el "
                 "diagnóstico solo con captura")
        self._set_status("Me detuve: %s" % detalle)
        # Captura del fallo ANTES de mandar el diagnostico: la
        # ventana del juego completa y la pantalla tal como quedo
        # (que tapa a que), anotadas con el motivo. Sincronas
        # para que vayan dentro de este zip.
        self._captura_fallo(
            "parada-" + re.sub(r"[^a-z0-9]+", "-",
                               str(motivo).lower()),
            motivo=detalle, sincrona=True)
        self._captura_pantalla_fallo(
            "parada-pantalla-" + re.sub(
                r"[^a-z0-9]+", "-", str(motivo).lower()),
            motivo=detalle)
        dev = self._dev_cfg()
        if dev.get("activo") and not getattr(
                self, "_dev_enviando", False):
            threading.Thread(
                target=self._dev_enviar_parada, args=(info,),
                daemon=True).start()
        return info

    def _dev_enviar_parada(self, info):
        """Envío inmediato por parada (no espera el ciclo de
        30 s ni la recopilación de 5 min)."""
        if getattr(self, "_parada_enviada_id", None) == info["id"]:
            return
        if info.get("intentos_envio", 0) >= 10:
            return  # ya lo intenté bastante; queda en el diagnóstico
        if time.time() < getattr(self, "_dev_proximo_intento", 0):
            return  # el ciclo de desarrollo reintenta al vencer
        cal = {}
        try:
            cal = self._mineria_cal_cfg()
        except Exception:
            pass
        log("DESARROLLO_ENVIO_POR_PARADA", motivo=info["motivo"],
            detalle=info["detalle"],
            nota="parada no manual: mando el diagnóstico ya, "
                 "sin esperar recopilación")
        self._dev_enviar("parada:" + info["motivo"], cal,
                         parada=info)

    def _hilo_desarrollo(self):
        """Ciclo modo desarrollo, cada 30 s. Sin modo desarrollo
        no manda nada ni se actualiza: solo diagnóstico local."""
        while True:
            # Primera revision al abrir, no a los 30 s; y sigue
            # aunque el programa este parado (la revision va
            # antes del chequeo de running en _dev_paso).
            try:
                self._dev_paso()
            except Exception:
                log_error("hilo desarrollo")
            time.sleep(30)

    def _acumular_recopilacion(self, ahora=None):
        """Jose 2026-12-17: juntar 3 min dardos, 3 min canastas
        y 3 min minería antes de enviar. Acumula el tiempo real
        en cada actividad (entrar/jugar cuenta para su juego;
        cooldown minando cuenta minería). Devuelve el dict."""
        ahora = time.time() if ahora is None else ahora
        if not hasattr(self, "_recop_tiempos"):
            # diag-f8732837: tiempos de otra version no se
            # heredan (modulo nacia completo sin datos nuevos).
            guardados = self.cfg.get("recop_tiempos") or {}
            if self.cfg.get("recop_tiempos_version") != \
                    PROGRAMA_VERSION:
                guardados = {}
            self._recop_tiempos = {
                k: max(0.0, min(180.0, float(
                    guardados.get(k) or 0.0)))
                for k in ("darts", "hoops", "mineria")}
            self._recop_ultimo_t = ahora
            return dict(self._recop_tiempos)
        dt = ahora - getattr(self, "_recop_ultimo_t", ahora)
        self._recop_ultimo_t = ahora
        if not getattr(self, "running", False) or dt <= 0:
            return dict(self._recop_tiempos)
        # diag-33: el watchdog no llamaba en pausa y al F8 se
        # acreditaban hasta 35 s del hueco. Tope = 2 periodos.
        dt = min(dt, 10.0)
        if getattr(self, "_dev_enviando", False):
            return dict(self._recop_tiempos)
        estado = getattr(self, "estado", None)
        act = getattr(self, "actividad", None)
        # diag-33: buscando_item/zombi y cooldown sin minar
        # contaban como 3 min del modulo sin datos reales de
        # ese modulo. Solo tiempo real: juego en pantalla
        # para dardos/canastas, mineria activa para mineria.
        if estado in ("jugando", "aviso", "presion_larga") \
                and act in ("darts", "hoops"):
            clave = act
        elif getattr(self, "_mineria_activa", False) and not \
                getattr(self, "_mineria_sin_foco", False):
            clave = "mineria"
        else:
            return dict(self._recop_tiempos)
        try:
            _pr = self._recop_progreso()
            _pr["mineria"]["golpes_ctrl"] = max(
                int(_pr["mineria"].get("golpes_ctrl") or 0),
                int(getattr(self, "_ctrl_pulsaciones", 0) or 0))
            _pr["mineria"]["drops_vistos"] = max(
                int(_pr["mineria"].get("drops_vistos") or 0),
                int(getattr(self, "_mineria_vistos", 0) or 0))
        except Exception:
            pass
        antes = self._recop_tiempos.get(clave, 0.0)
        self._recop_tiempos[clave] = min(180.0, antes + dt)
        self.cfg["recop_tiempos"] = dict(self._recop_tiempos)
        self.cfg["recop_tiempos_version"] = PROGRAMA_VERSION
        _completo_ahora = antes < 180.0 <= \
            self._recop_tiempos[clave]
        if hasattr(self, "_persistir") and (_completo_ahora
                or ahora - getattr(
                    self, "_recop_persist_t", 0.0) >= 15.0):
            self._recop_persist_t = ahora
            self._persistir()
        if clave == "mineria" and antes < 180.0 <= \
                self._recop_tiempos[clave]:
            log("RECOPILACION_MODULO_COMPLETO", modulo=clave,
                tiempos=dict(self._recop_tiempos),
                nota="mineria 3:00: ya no recopilo datos de "
                     "este modulo, sigo con el que falte")
            self._set_status(
                "Mineria ya junto sus 3 min: ya no recopilo "
                "datos de ese modulo, sigo con el que falte.")
            self._recop_progreso_guardar(forzar=True)
        return dict(self._recop_tiempos)

    def _salir_minijuego_atascado(self, motivo="atasco"):
        """Jose 2026-12-17: atascado dentro del minijuego, solo
        dar EXIT (no parar la corrida ni mandar el archivo por
        eso). True si clicó EXIT y sigue vivo."""
        act = getattr(self, "actividad", None)
        if act not in ("darts", "hoops"):
            return False
        if getattr(self, "estado", None) not in (
                "jugando", "aprendiendo", "esperando"):
            return False
        frame = getattr(self, "_last_full", None)
        if frame is None:
            return False
        n = getattr(self, "_exit_atasco_seguidos", 0) + 1
        self._exit_atasco_seguidos = n
        if n > 3:
            return False  # EXIT no saca: parada real con datos
        punto = _punto_exit(frame, n - 1)
        log("EXIT_ATASCO_MINIJUEGO", actividad=act, intento=n,
            punto=[round(punto[0]), round(punto[1])],
            motivo=motivo,
            nota="atascado en minijuego: solo EXIT y sigo "
                 "recopilando, no paro ni mando el archivo")
        if not self._es_prueba():
            self._click(punto)
        if hasattr(self, "_partida_cerrar"):
            self._partida_cerrar(act, "EXIT por atasco")
        self._tiro_pendiente = None
        term = getattr(self, "_terminada_sin_cd", None)
        if term is None:
            term = self._terminada_sin_cd = {}
        term[act] = time.time()
        self._game_over_bloqueo_hasta = time.time() + 4
        self._learn = {"modo": None, "buenos": 0, "muestras": []}
        self._recuperaciones = []
        self._atasco_desde = None
        self._loop_hist = []
        self._loop_detecciones = 0
        self._ultimo_avance_t = time.time()
        self._ultimo_avance = "EXIT por atasco en minijuego"
        self._pausa_progreso_acumulada = 0.0
        self._pausa_progreso_desde = None
        self._set_estado("aprendiendo",
                         "salí con EXIT por atasco en minijuego")
        self._set_status("Me atasqué en el minijuego: di EXIT "
                         "y sigo solo recopilando.")
        return True


    def _dev_paso(self):
        if self._enviando():
            return  # ni revisar versión ni actualizar enviando
        if _desarrollo is None:
            return
        dev = self._dev_cfg()
        if not dev.get("activo"):
            return
        cliente = _desarrollo.GitHubLectura()
        # ¿Versión nueva de Natalia? (tras mandar, minando; o en
        # cualquier momento del modo desarrollo). Si la última
        # verificación falló, no reintentar cada 30 s en silencio.
        if time.time() >= getattr(self, "_dev_proxima_revision", 0):
            # raw puede servir cache vieja aun con anti-cache
            # (verificado: alterna copias). El boton Actualizar
            # confirma por API siempre y por eso si actualizo;
            # la automatica confirmaba cada 600 s y raw le
            # devolvia su propia version: no disparaba. Ahora
            # confirma por API cada 300 s (12/h, bajo el limite
            # sin token) si raw no da una mayor.
            confirmar = time.time() >= getattr(
                self, "_dev_proxima_api", 0)
            if confirmar:
                self._dev_proxima_api = time.time() + 300
            rev = _desarrollo.revisar_version(
                cliente, PROGRAMA_VERSION,
                confirmar_api=confirmar)
            # Salida en cada revision: GitHub vs propia y
            # cuando reintenta, aunque no cambie nada.
            # Sin red/GitHub caido: backoff 120 s, no martillar
            # ni loguear cada 30 s para siempre.
            _espera_rev = 120 if rev["error"] else 30
            if rev["error"]:
                self._dev_proxima_revision = (
                    time.time() + _espera_rev)
            log("DESARROLLO_REVISION_VERSION",
                version_github=rev["version_github"] or "-",
                version_propia=PROGRAMA_VERSION,
                via=rev["via"] or "-",
                confirmada_api="si" if confirmar else "no",
                proxima_revision_s=_espera_rev,
                error=rev["error"] or "-")
            self._dev_estado = (
                "Modo desarrollo: GitHub %s, yo %s; reviso "
                "de nuevo en %d s." % (
                    rev["version_github"] or "sin leer",
                    PROGRAMA_VERSION, _espera_rev))
            self._dev_reflejar()
            if rev["nueva"]:
                self._dev_actualizar(cliente, rev["nueva"])
                return
        atasco = bool(getattr(self, "_sin_avance_info", None)
                      or getattr(self, "_loop_info", None))
        # Cualquier parada no manual manda el diagnóstico solo
        # (atasco, loop, error, ventana no al frente...), aunque
        # la corrida ya se detuvo, una vez por parada; si el
        # envío falló (p. ej. Chrome abierto sin acceso, como en
        # diag-c201) se reintenta al vencer la espera.
        parada = getattr(self, "_parada_info", None)
        if parada and not self._dev_enviando and \
                time.time() >= self._dev_proximo_intento and \
                getattr(self, "_parada_enviada_id", None) != \
                parada["id"]:
            self._dev_enviar_parada(parada)
            return
        if not self.running or dev.get("esperando_actualizacion"):
            return
        if self._dev_corrida_desde is None:
            self._dev_corrida_desde = time.time()
        aprendizaje_nuevo = max(0, (
            getattr(self, "_aprendizaje_total", 0)
            - int(dev.get("aprendizaje_enviado") or 0)))
        cal = {}
        try:
            cal = self._mineria_cal_cfg()
        except Exception:
            pass
        ctrl_nueva = bool(cal.get("elegido")) and \
            dev.get("ctrl_enviada") != cal.get("elegido")
        tiempos_recop = self._acumular_recopilacion()
        suficiente, motivo = _desarrollo.datos_suficientes(
            aprendizaje_nuevo,
            time.time() - self._dev_corrida_desde,
            ctrl_recien_medida=ctrl_nueva,
            atasco=atasco,
            tiempos_actividad=tiempos_recop,
            progreso=self._recop_progreso())
        if (suficiente and not self._dev_enviando
                and time.time() >= self._dev_proximo_intento):
            self._dev_enviar(motivo, cal)
        elif not dev.get("esperando_actualizacion"):
            lleva = int(time.time() - self._dev_corrida_desde)
            self._dev_estado = self._texto_criterio_envio()
            self._dev_reflejar()

    def _captura_para_envio(self, motivo=""):
        """Captura de pantalla de la PC para mandar junto al
        diagnóstico (Jose 2026-12-17): ventana del juego +
        ventana del programa apiladas; pantalla completa solo si
        no se conocen las ventanas o el juego la ocupa casi toda.
        Si falla: error en Salida y diagnóstico, y el archivo se
        manda igual sin captura. Devuelve ruta o None."""
        try:
            import mss
            partes = []
            with getattr(mss, "MSS", mss.mss)() as sct:
                mon = sct.monitors[1]
                self._mon = mon
                self._actualizar_ventana(mon)
                def _grab_rect(rect):
                    x, y, w, h = [int(v) for v in rect]
                    x = max(mon["left"], x)
                    y = max(mon["top"], y)
                    w = min(w, mon["left"] + mon["width"] - x)
                    h = min(h, mon["top"] + mon["height"] - y)
                    if w < 80 or h < 80:
                        return None
                    img = np.array(sct.grab(
                        {"left": x, "top": y, "width": w,
                         "height": h}))[:, :, :3][:, :, ::-1]
                    return np.ascontiguousarray(img)
                juego = self._ventana
                juego_casi_todo = bool(juego) and (
                    juego[2] >= mon["width"] * 0.95
                    and juego[3] >= mon["height"] * 0.95)
                if juego and not juego_casi_todo:
                    img = _grab_rect(juego)
                    if img is not None:
                        partes.append(("IdleOn", img))
                rect_prog = getattr(self, "_rect_programa", None)
                if rect_prog and not juego_casi_todo:
                    img = _grab_rect(rect_prog)
                    if img is not None:
                        partes.append(("Programa IdleOn minijuegos",
                                       img))
                if not partes:
                    img = _grab_rect(
                        (mon["left"], mon["top"], mon["width"],
                         mon["height"]))
                    if img is not None:
                        partes.append(
                            ("Pantalla completa de mi PC", img))
            if not partes:
                raise RuntimeError("no pude capturar ninguna ventana")
            imagen = _componer_captura_envio(
                partes,
                titulo="Captura al mandar el diagnostico "
                       "IdleOn v" + PROGRAMA_VERSION,
                detalle="%s | estado=%s | %s" % (
                    datetime.datetime.now().strftime(
                        "%Y-%m-%d %H:%M:%S"),
                    getattr(self, "estado", "-"), motivo))
            os.makedirs(self._capture_dir, exist_ok=True)
            ruta = os.path.join(
                self._capture_dir,
                "captura-envio-%s.jpg" % datetime.datetime.now(
                ).strftime("%Y%m%d-%H%M%S"))
            imagen.save(ruta, quality=92)
            self._captura_envio_ruta = ruta
            self._captura_envio_error = None
            log("CAPTURA_ENVIO", archivo=os.path.basename(ruta),
                partes="+".join(t for t, _ in partes),
                tamano="%dx%d" % imagen.size)
            return ruta
        except Exception as e:
            self._captura_envio_ruta = None
            self._captura_envio_error = str(e)
            log_error("captura de pantalla para el envio")
            log("ERROR", contexto="captura_envio",
                detalle="no pude tomar la captura (%s); mando "
                        "el archivo igual" % e)
            return None

    def _probar_envio(self):
        """Botón «Probar envío a Natalia»: manda el diagnóstico +
        captura por la MISMA vía WhatsApp (ventana Chrome ya
        abierta), con verificación; el paso del fallo queda en
        Salida. No espera recopilación ni datos nuevos y no
        pasa a solo-minar con IdleOn al frente (Jose)."""
        if getattr(self, "_dev_enviando", False):
            self._set_status("Ya hay un envío en curso; espera a "
                             "que termine.")
            return
        dev = self._dev_cfg()
        if not (dev.get("chat_whatsapp") or "").strip():
            log("ERROR", contexto="probar_envio",
                detalle="escribe el nombre del chat de WhatsApp "
                        "en la ventana para poder probar")
            self._set_status("Escribe el nombre del chat de "
                             "WhatsApp y vuelve a dar al botón.")
            return
        log("DESARROLLO_PRUEBA_ENVIO",
            nota="Jose dio al botón Probar envío a Natalia")
        threading.Thread(
            target=self._dev_enviar,
            args=("prueba_boton", {}),
            kwargs={"prueba": True}, daemon=True).start()

    def _dev_enviar(self, motivo, cal, parada=None, prueba=False):
        """Manda el diagnóstico por WhatsApp Web desde esta PC.
        Solo se da por mandado si se verifica en el chat; si
        falla, sigue minando/corriendo y reintenta con espera."""
        dev = self._dev_cfg()
        nombre_chat = (dev.get("chat_whatsapp") or "").strip()
        if not nombre_chat:
            self._dev_estado = (
                "Modo desarrollo: escribe el nombre del chat "
                "de WhatsApp para poder mandar el diagnóstico.")
            self._dev_reflejar()
            return
        if _whatsapp is None:
            self._dev_estado = "Falta la parte de WhatsApp Web."
            self._dev_reflejar()
            return
        if getattr(self, "_dev_enviando", False):
            log("DESARROLLO_ENVIO_DUPLICADO_EVITADO", motivo=motivo)
            return
        self._dev_enviando = True
        self._dev_enviando_desde = time.time()
        resultado_envio = None
        _envio_t0 = time.time()
        # Jose: detener TODO al mandar. Soltar mouse/Ctrl y dar
        # un instante a que bucle/watchdog/timers vean la bandera
        # y se queden quietos; desde aquí el foco es de Chrome.
        try:
            self._soltar_mouse()
        except Exception:
            pass
        log("ENVIO_TODO_DETENIDO", motivo=motivo, prueba=prueba,
            nota="bucle, minería, Ctrl, clics, acomodo de "
                 "ventanas, auto-actualización y diagnósticos "
                 "detenidos hasta terminar el envío")
        time.sleep(0.35)
        try:
            # Captura primero: queda SOLO dentro del
            # diagnóstico (Jose: ya no mandarla como imagen
            # en WhatsApp). Si falla, el error ya quedó en
            # la Salida y se manda igual.
            captura_envio = self._captura_para_envio(
                motivo=(parada["detalle"] if parada else motivo))
            ruta = self.create_diagnostic(
                "envio_desarrollo", automatico=True)
            if not ruta or not os.path.exists(ruta):
                raise RuntimeError("sin diagnóstico que mandar")
            self._dev_estado = (
                "Mandando el diagnóstico por tu WhatsApp Web "
                "(uso tu sesión ya iniciada).")
            self._dev_reflejar()
            log("DESARROLLO_ENVIO_INICIO", chat=nombre_chat,
                motivo=motivo)
            vias = []
            def _reg(via, det=""):
                vias.append({"via": via, "detalle": det})
                log("DESARROLLO_WHATSAPP_VIA", via=via, detalle=det)
                self._recop_registrar("whatsapp_via", {
                    "via": via, "detalle": str(det)[:300]})
            captura = os.path.join(
                self._capture_dir,
                "whatsapp-fallo-%s.jpg" % datetime.datetime.now(
                ).strftime("%Y%m%d-%H%M%S"))
            resultado, detalle = \
                _whatsapp.enviar_diagnostico_whatsapp(
                    EXE_DIR, nombre_chat, ruta,
                    "diagnóstico IdleOn v" + PROGRAMA_VERSION
                    + (" — prueba de envío (botón)" if prueba else "")
                    + ((" — me detuve: " + parada["detalle"])
                       if parada else ""),
                    registro=_reg, captura_ruta=captura,
                    ruta_imagen=None, mensaje_imagen=None,
                    # Jose: tras verificar el zip en el chat,
                    # escribir la versión como texto en el
                    # mismo chat (todo sigue detenido y el
                    # foco en WhatsApp hasta terminar).
                    mensaje_version=(
                        "diagnóstico v" + PROGRAMA_VERSION))
            resultado_envio = resultado
            # Jose: si no logra mandarlo por WhatsApp, el detalle
            # va agregándose al diagnóstico en cada intento.
            intentos = dev.setdefault("envio_intentos", [])
            intentos.append({
                "hora": datetime.datetime.now().isoformat(
                    timespec="seconds"),
                "duracion_s": round(time.time() - _envio_t0, 1),
                "resultado": resultado, "detalle": detalle,
                "vias_intentadas": vias, "chat": nombre_chat,
                "motivo": motivo,
                "captura": (os.path.basename(captura)
                            if os.path.exists(captura) else None),
                "captura_envio": (os.path.basename(captura_envio)
                                  if captura_envio else None),
                "captura_envio_error": getattr(
                    self, "_captura_envio_error", None),
                "version": PROGRAMA_VERSION})
            del intentos[:-20]
            self._persistir()
            if resultado != "ok":
                log("ERROR", contexto="envio_whatsapp",
                    resultado=resultado, detalle=detalle,
                    nota="paso del fallo arriba en DESARROLLO_"
                         "WHATSAPP_VIA; no se contó como mandado")
                if parada:
                    parada["intentos_envio"] = parada.get(
                        "intentos_envio", 0) + 1
                log("DESARROLLO_ENVIO_FALLO_EN_DIAGNOSTICO",
                    resultado=resultado, detalle=detalle,
                    nota="detalle agregado al diagnóstico; "
                         "también sale en la salida de la ventana")
                self.create_diagnostic(
                    "envio_whatsapp_" + resultado,
                    automatico=True)
            log("DESARROLLO_ENVIO_WHATSAPP",
                resultado=resultado, detalle=detalle,
                motivo=motivo)
            if resultado == "ok":
                self.create_diagnostic("envio_whatsapp_ok",
                                       automatico=True)
            if resultado == "ok" and prueba:
                self._dev_estado = (
                    "Prueba de envío OK: el diagnóstico llegó "
                    "al chat «%s» (sin captura suelta)."
                    % nombre_chat)
                self._dev_fallos = 0
            elif resultado == "ok":
                if parada:
                    self._parada_enviada_id = parada["id"]
                dev["ultimo_envio_t"] = time.time()
                self._recop_prog = None
                self.cfg.pop("recop_progreso", None)
                self._recop_tiempos = {"darts": 0.0,
                                       "hoops": 0.0,
                                       "mineria": 0.0}
                self.cfg["recop_tiempos"] = dict(
                    self._recop_tiempos)
                self.cfg["recop_tiempos_version"] = \
                    PROGRAMA_VERSION
                self._aviso_bloqueos_veces = {}
                self._recop_ultimo_t = time.time()
                dev["aprendizaje_enviado"] = getattr(
                    self, "_aprendizaje_total", 0)
                if cal.get("elegido"):
                    dev["ctrl_enviada"] = cal["elegido"]
                self._persistir()
                self._dev_fallos = 0
                if parada:
                    self._dev_estado = (
                        "Diagnóstico de la parada mandado por "
                        "WhatsApp: %s. Vuelvo al juego y sigo "
                        "solo minando." % parada["detalle"])
                else:
                    self._dev_estado = (
                        "Diagnóstico mandado por WhatsApp. Ahora "
                        "solo mino mientras Natalia sube la "
                        "versión nueva.")
            elif prueba:
                self._dev_estado = (
                    "Prueba de envío FALLÓ (%s): %s — el paso "
                    "exacto quedó en la Salida."
                    % (resultado, detalle))
            elif resultado == "chrome_abierto":
                self._dev_estado = (
                    "Tu Chrome ya está abierto con WhatsApp: "
                    "uso esa misma ventana, sin abrir otra. "
                    "Reintento en un rato. Sigo minando.")
                self._dev_proximo_intento = time.time() + (120 if parada else 300)
            elif resultado == "qr":
                self._dev_estado = (
                    "No pude usar tu sesión ya iniciada: "
                    "escanea el QR de la ventana que se abrió "
                    "una vez. Sigo minando y reintento en "
                    "unos minutos.")
                self._dev_proximo_intento = time.time() + (120 if parada else 300)
            elif resultado == "chat_no_encontrado":
                self._dev_estado = (
                    "No encontré el chat «%s» en tu WhatsApp. "
                    "Revisa el nombre tal como aparece. Sigo "
                    "corriendo." % nombre_chat)
                self._dev_proximo_intento = time.time() + 600
            else:
                self._dev_fallos += 1
                espera = min(1800, 300 * self._dev_fallos)
                self._dev_proximo_intento = time.time() + espera
                self._dev_estado = (
                    "No pude mandar el diagnóstico (%s). Sigo "
                    "corriendo, el archivo local se actualiza "
                    "y reintento en %d min."
                    % (detalle, espera // 60))
        except Exception as e:
            # diag-fedee: la excepción ni quedaba como intento
            # (3 envíos muertos sin rastro en envio_whatsapp).
            try:
                intentos_e = dev.setdefault("envio_intentos", [])
                intentos_e.append({
                    "hora": datetime.datetime.now().isoformat(
                        timespec="seconds"),
                    "resultado": "excepcion",
                    "detalle": "%s: %s" % (type(e).__name__, e),
                    "chat": nombre_chat, "motivo": motivo,
                    "version": PROGRAMA_VERSION})
                del intentos_e[:-20]
                self._persistir()
            except Exception:
                pass
            self._dev_fallos += 1
            self._dev_proximo_intento = time.time() + 300
            self._dev_estado = (
                "No pude mandar el diagnóstico (%s). Sigo "
                "corriendo y reintento en un rato." % e)
            log("DESARROLLO_ENVIO_FALLO", error=str(e))
        finally:
            self._dev_enviando = False
            # Reglas Jose: prueba de envío NO pasa a solo-minar;
            # envío automático OK sí solo-minar (desmarca
            # Dardos/Canastas y sigue minando); si falla, volver
            # al frente sin cambiar checkboxes; pausa manual de
            # esta corrida se respeta (desmarca igual, pero no
            # rearranca); QR se queda al frente.
            if prueba:
                log("DESARROLLO_PRUEBA_SIN_SOLO_MINAR",
                    resultado=resultado_envio,
                    nota="prueba de envío: no cambio Minar/Dardos/"
                         "Canastas ni rearranco")
            elif dev.get("activo") and resultado_envio != "qr":
                if resultado_envio == "ok":
                    if dev.get("pausa_manual"):
                        log("PAUSA_MOTIVO",
                            motivo="pausa manual tras envío OK: "
                                   "desmarco Dardos/Canastas "
                                   "pero no rearranco solo")
                        self._dev_solo_minar(arrancar=False)
                    else:
                        self._dev_solo_minar(arrancar=True)
                elif (motivo.startswith("recopilacion_completa") and not parada):
                    # diag-1afa5b02: envio 3+3+3 fallo y siguio
                    # jugando canastas con el modulo ya completo.
                    # Recopilacion completa: solo minar hasta el
                    # reintento, sin seguir recopilando juegos.
                    log("DESARROLLO_ENVIO_FALLO_SOLO_MINAR",
                        resultado=resultado_envio,
                        nota="recopilacion completa y envio fallo: solo "
                             "mino hasta reintentar")
                    if dev.get("pausa_manual"):
                        self._dev_solo_minar(arrancar=False)
                    else:
                        self._dev_solo_minar(arrancar=True)
                else:
                    parada_guardada = parada
                    self._asegurar_idleon_al_frente(
                        "tras fallo de envío, sigo como estaba")
                    if parada_guardada is not None:
                        def _restaurar_parada(info=parada_guardada):
                            self._parada_info = info
                        try:
                            self.root.after(50, _restaurar_parada)
                        except Exception:
                            _restaurar_parada()
            self._dev_reflejar()
            # Una parada registrada DURANTE este envío (p. ej.
            # IdleOn no llegó al frente tras mandar) no pudo
            # disparar su envío porque este estaba en curso.
            pendiente = getattr(self, "_parada_info", None)
            if pendiente and getattr(
                    self, "_parada_enviada_id", None) != \
                    pendiente["id"] and pendiente is not parada:
                threading.Thread(
                    target=self._dev_enviar_parada,
                    args=(pendiente,), daemon=True).start()

    def _dev_actualizar(self, cliente, nueva):
        if self._enviando():
            log("ACTUALIZACION_POSPUESTA_ENVIANDO",
                version=nueva.get("version"),
                nota="no actualizo ni reinicio mientras mando "
                     "el diagnóstico")
            return
        if getattr(self, "_actualizando", False):
            log("ACTUALIZACION_SOLAPE_EVITADO", version=nueva.get("version"))
            return
        if _EXE:
            # Exe no se reemplaza: avisar UNA vez por versión y
            # espaciar revisiones, sin bucle de avisos.
            if getattr(self, "_exe_avisada_version", None) != nueva.get("version"):
                self._exe_avisada_version = nueva.get("version")
                self._dev_estado = (
                    "Hay versión nueva (%s) pero corriendo como exe "
                    "no me reemplazo solo: usa el zip." % nueva.get("version"))
                log("ACTUALIZACION_EXE_AVISO_UNICO", version=nueva.get("version"))
                self._dev_reflejar()
            self._dev_proxima_revision = time.time() + 3600
            return
        self._actualizando = True
        try:
            return self._dev_actualizar_locked(cliente, nueva)
        finally:
            self._actualizando = False

    def _dev_actualizar_locked(self, cliente, nueva):
        ok, detalle = _desarrollo.aplicar_actualizacion(
            cliente, nueva, BASE)
        log("DESARROLLO_ACTUALIZACION", ok=ok, detalle=detalle,
            version=nueva.get("version"))
        if not ok:
            self._dev_proxima_revision = time.time() + 300
            log("ERROR", contexto="actualizacion",
                detalle="la version %s no paso la verificacion "
                        "(%s); sigo con la %s y reviso de nuevo "
                        "en 5 min" % (nueva.get("version"), detalle,
                                      PROGRAMA_VERSION))
            self._dev_estado = (
                "La versión nueva no pasó la verificación (%s). "
                "Sigo con la actual y reviso de nuevo en 5 min."
                % detalle)
            self._dev_reflejar()
            # Fallo de actualización: también se manda el
            # diagnóstico solo, una vez por versión que falló.
            clave = "actualizacion:%s:%s" % (
                nueva.get("version"), detalle)
            if getattr(self, "_fallo_actualizacion_enviado",
                       None) != clave:
                self._fallo_actualizacion_enviado = clave
                self._registrar_parada(
                    "actualizacion_fallo",
                    "no pude actualizar a %s (%s); sigo con la %s"
                    % (nueva.get("version"), detalle,
                       PROGRAMA_VERSION),
                    detiene=False)
            return
        # Health-check antes de matar el proceso viejo: los .py
        # nuevos compilan en disco; si no, no reinicio a ciegas.
        pys = [(a.get("destino") or "")
               for a in _desarrollo.archivos_lista(nueva)
               if (a.get("destino") or "").endswith(".py")]
        if pys and hasattr(_desarrollo, "verificar_salud"):
            sano, det_salud = _desarrollo.verificar_salud(BASE, pys)
            log("ACTUALIZACION_HEALTH_CHECK", ok=sano, detalle=det_salud)
            if not sano:
                _rest, _sin = ([], [])
                if hasattr(_desarrollo, "restaurar_respaldo"):
                    _rest, _sin = _desarrollo.restaurar_respaldo(
                        BASE, _desarrollo.archivos_lista(nueva))
                log("ACTUALIZACION_ROLLBACK_BAK",
                    restaurados=_rest, sin_respaldo=_sin,
                    nota="health-check fallo tras reemplazar: "
                         "vuelvo a los .bak y no reinicio")
                self._dev_estado = ("La versión nueva no pasó el "
                                    "health-check (%s); restauré la "
                                    "anterior y no reinicio." % det_salud)
                self._dev_proxima_revision = time.time() + 1800
                self._dev_reflejar()
                return
        dev = self._dev_cfg()
        # Autoarranque tras actualizar: en modo desarrollo
        # siempre, aunque Jose hubiera pausado antes (regla
        # 2026-12-17: desarrollo marcado al abrir manda y la
        # pausa previa se limpia al arrancar); fuera de
        # desarrollo, solo si estaba corriendo, para no
        # quedar en pausa de la nada.
        dev["autoarranque"] = bool(
            dev.get("activo")
            or (self.running and not dev.get("pausa_manual")))
        if dev.get("pausa_manual") and not dev.get("activo"):
            dev["motivo_pausa"] = (
                "pausaste tú antes de actualizar")
        self._persistir()
        log("ACTUALIZACION_AUTOARRANQUE",
            autoarranque=dev["autoarranque"],
            pausa_manual=bool(dev.get("pausa_manual")),
            nota=("al reiniciar arranco solo con Minar, Dardos "
                  "y Canastas"
                  + ("; la pausa manual previa se limpia"
                     if dev.get("activo")
                     and dev.get("pausa_manual") else ""))
                 if dev["autoarranque"] else
                 "al reiniciar quedo en pausa y digo el motivo")
        self._dev_estado = (
            "Actualizado a %s. Me reinicio solo…" % nueva.get(
                "version"))
        self._dev_reflejar()
        self._terminar_mineria("actualización")
        self._soltar_mouse()
        script = os.path.join(BASE, "idleon_minijuegos.py")
        import subprocess as _sp
        _sp.Popen([sys.executable, script] +
                  (["--dev-autoarranque"]
                   if dev.get("autoarranque") else []),
                  cwd=EXE_DIR)
        log("DESARROLLO_REINICIO", version=nueva.get("version"))
        os._exit(0)

    def _salida_agregar(self, linea, clase="funcionamiento"):
        try:
            texto = (getattr(self, "salidas", {}) or {}).get(
                clase) or self.salida
            texto.configure(state="normal")
            texto.insert("end", _linea_corta_salida(linea) + "\n",
                         "clase" if clase != "funcionamiento"
                         else None)
            total = int(texto.index("end-1c").split(".")[0])
            if total > 120:
                texto.delete("1.0", "%d.0" % (total - 120))
            texto.see("end")
            texto.configure(state="disabled")
        except Exception:
            pass

    def _actualizar_manual(self):
        """Botón Actualizar (Jose): revisa GitHub y actualiza si
        hay versión nueva, aunque modo desarrollo esté apagado."""
        if getattr(self, "_actualizando_manual", False):
            return
        if self._enviando():
            self._set_status("Mandando el diagnóstico: la "
                             "actualización espera a que salga.")
            return
        self._actualizando_manual = True
        self._dev_estado = "Buscando actualización…"
        self._dev_reflejar()
        log("ACTUALIZAR_MANUAL", nota="Jose dio al botón Actualizar")
        def trabajo():
            try:
                if _desarrollo is None:
                    self._dev_estado = ("No pude revisar: falta la "
                                        "parte de actualización.")
                    log("ACTUALIZAR_MANUAL_ERROR",
                        detalle="sin modulo desarrollo")
                    return
                cliente = _desarrollo.GitHubLectura()
                # Manual: siempre sin caché y confirmado por la
                # API si raw devuelve menor/igual (caché CDN).
                rev = _desarrollo.revisar_version(
                    cliente, PROGRAMA_VERSION)
                if rev["error"]:
                    self._dev_estado = (
                        "No pude revisar GitHub (%s). Tú tienes "
                        "la %s; intenta de nuevo en un rato."
                        % (rev["error"], PROGRAMA_VERSION))
                    log("ACTUALIZAR_MANUAL_ERROR",
                        detalle=rev["error"],
                        version_propia=PROGRAMA_VERSION)
                    return
                if not rev["nueva"]:
                    self._dev_estado = (
                        "Ya estás en la última versión: GitHub "
                        "tiene la %s y tú tienes la %s."
                        % (rev["version_github"],
                           PROGRAMA_VERSION))
                    log("ACTUALIZAR_MANUAL_SIN_NUEVA",
                        version_github=rev["version_github"],
                        version_propia=PROGRAMA_VERSION,
                        via=rev["via"])
                    return
                nueva = rev["nueva"]
                self._dev_estado = (
                    "GitHub tiene la %s y tú tienes la %s. "
                    "Actualizando…" % (rev["version_github"],
                                        PROGRAMA_VERSION))
                log("ACTUALIZAR_MANUAL_NUEVA",
                    version_github=nueva.get("version"),
                    version_propia=PROGRAMA_VERSION,
                    via=rev["via"])
                self._dev_actualizar(cliente, nueva)
            except Exception as e:
                self._dev_estado = ("Error al actualizar: %s" % e)
                log("ACTUALIZAR_MANUAL_ERROR", detalle=str(e))
            finally:
                self._actualizando_manual = False
                self._dev_reflejar()
        threading.Thread(target=trabajo, daemon=True).start()

    def _dev_reflejar(self):
        try:
            self.root.after(0, self.dev_label.set,
                            self._dev_estado)
        except Exception:
            pass

    def _modo_actual(self):
        return getattr(self, "_modo_cache", None) or "darts"

    def _es_prueba(self):
        return bool(getattr(self, "_test_cache", False))

    def _set_checks_hacer(self, valores):
        """Cambio programático de checkboxes (solo-minar/autoarranque):
        actualiza caché+cfg y la UI sin disparar la lógica de usuario."""
        cache = {k: bool(valores.get(k, getattr(self, "_hacer_cache", {}).get(k, True)))
                 for k in CHECKS_HACER}
        self._hacer_cache = cache
        self.cfg["hacer"] = dict(cache)
        self._persistir()
        def aplicar():
            self._suprimir_checkbox = True
            try:
                for k, var in (getattr(self, "checks_hacer", {}) or {}).items():
                    var.set(cache[k])
            finally:
                self._suprimir_checkbox = False
        try:
            self.root.after(0, aplicar)
        except Exception:
            aplicar()
        log("CHECKBOXES_PROGRAMATICOS", hacer=cache)

    def _hacer(self):
        """{'minar': bool, 'darts': bool, 'hoops': bool} marcados.
        Desde la caché (hilos trabajadores nunca tocan Tk)."""
        cache = getattr(self, "_hacer_cache", None)
        guardado = self.cfg.get("hacer") or {}
        if isinstance(cache, dict) and cache:
            return {k: bool(cache.get(
                k, guardado.get(k, True))) for k in CHECKS_HACER}
        return {k: bool(guardado.get(k, True)) for k in CHECKS_HACER}

    def _actividades_permitidas(self):
        # Prioridad de Jose (2026-12-17): canastas, dardos, minería.
        # La minería ya va última: solo cuando ambas actividades
        # marcadas están en cooldown confirmado (_debe_minar).
        hacer = self._hacer()
        return [m for m in ("hoops", "darts") if hacer[m]]

    def _actividad_permitida(self, modo):
        return modo in self._actividades_permitidas()

    def _aviso_bloqueada(self, modo, ahora=None):
        ahora = time.time() if ahora is None else ahora
        return (getattr(self, "_aviso_bloqueo_hasta", {})
                .get(modo, 0) > ahora)

    def _bloqueo_hasta(self, modo):
        """diag-c3b343f6: UNA sola fuente de vencimiento.
        El bloqueo por aviso no detectado vivia en otro dict
        y set_estado/mineria/espera_legitima solo miraban
        cooldown_hasta: falta_inicial=0, salvaguarda falsa a
        los 15 s minando en espera legitima y loop a la
        segunda (4 paradas, 12 KeyError 'hoops')."""
        return max(float((getattr(self, "cooldown_hasta", {})
                          or {}).get(modo, 0) or 0),
                   float((getattr(self, "_aviso_bloqueo_hasta", {})
                          or {}).get(modo, 0) or 0))

    def _bloqueada(self, modo, ahora=None):
        ahora = time.time() if ahora is None else ahora
        return self._bloqueo_hasta(modo) > ahora and (
            self._cd_bloquea(modo, ahora)
            or self._aviso_bloqueada(modo, ahora))

    def _debe_minar(self, ahora=None):
        """Minar si está marcado y (no hay minijuegos marcados o
        todos los marcados están en cooldown confirmado). Sin
        Minar marcado, en cooldown se espera sin minar."""
        if not self._hacer()["minar"]:
            return False
        ahora = time.time() if ahora is None else ahora
        permitidas = self._actividades_permitidas()
        if not permitidas:
            return True
        if permitidas and all(
                self._modulo_recop_completo(m)
                for m in permitidas) and \
                not self._modulo_recop_completo("mineria"):
            return True  # falta juntar los 3 min de mineria
        return all(self._cd_bloquea(m, ahora)
                   or self._aviso_bloqueada(m, ahora)
                   or self._modulo_recop_completo(m)
                   for m in permitidas)

    def _texto_hacer(self):
        marcados = [CHECKS_HACER[k] for k, v in self._hacer().items() if v]
        return ", ".join(marcados) if marcados else "ninguno"

    def _al_cambiar_checkbox(self):
        if getattr(self, "_suprimir_checkbox", False):
            return
        # Hilo UI: aquí sí se leen las variables Tk y se cachean.
        _previo = dict(getattr(self, "_hacer_cache", {}) or {})
        _previo.update({k: bool(v.get()) for k, v in
                        (getattr(self, "checks_hacer", {})
                         or {}).items()})
        self._hacer_cache = _previo
        hacer = self._hacer()
        self.cfg["hacer"] = hacer
        self._persistir()
        log("CHECKBOXES_HACER", hacer=hacer, corriendo=self.running,
            nota="elección de Jose; se guarda y aplica sin reiniciar")
        if not any(hacer.values()):
            self._terminar_mineria("ningún checkbox marcado")
            self._soltar_mouse()
            self._tiro_pendiente = None
            self._set_status("Marca al menos uno: Minar, Dardos o "
                             "Canastas, y sigo solo.")
            return
        if not self.running:
            self._set_status(
                f"Haré: {self._texto_hacer()}. Pulsa F8 y sigo solo.")
            return
        # Aplicar ya: soltar lo que esté haciendo y re-detectar.
        self._terminar_mineria("cambio de checkboxes")
        self._soltar_mouse()
        self._tiro_pendiente = None
        self._inicio_dardos = False
        self._learn = {"modo": None, "buenos": 0, "muestras": []}
        permitidas = self._actividades_permitidas()
        self.actividad = permitidas[0] if len(permitidas) == 1 else None
        self._reiniciar_progreso("cambio de checkboxes")
        self._set_estado("aprendiendo",
                         "cambio de checkboxes: re-detecto estado")
        self._set_status(
            f"Haré: {self._texto_hacer()}. Re-detecto y sigo solo.")

    def _set_estado(self, nuevo, razon=""):
        if (self.estado == "pausa" and nuevo != "pausa"
                and not any(k in str(razon).lower() for k in
                            ("f8", "manual", "inicio", "arranque",
                             "actualiz"))):
            log("PAUSA_RESURRECCION_BLOQUEADA", a=nuevo,
                razon=razon)
            return
        if nuevo != self.estado:
            log("ESTADO_MAQUINA", de=self.estado, a=nuevo, razon=razon,
                actividad=self.actividad)
            anterior = self.estado
            self.estado = nuevo
            self.estado_desde = time.time()
            self._recop_snapshot("estado->" + str(nuevo))
            self._recop_registrar("estado", {
                "de": anterior, "a": nuevo, "razon": razon,
                "actividad": self.actividad})
            self._persistir()
            if nuevo != "pausa":
                self._registrar_loop("estado", nuevo)
            # Solo transiciones útiles cuentan como avance; repetir el
            # mismo nivel en bucle (p. ej. buscar item -> aviso no visto
            # -> buscar item) NO reinicia el conteo de sin avance.
            if nuevo == "jugando":
                # Entro de verdad: el conteo de avisos no
                # vistos de esa actividad empieza de cero.
                if self.actividad:
                    (getattr(self, "_aviso_bloqueos_veces", {})
                     or {}).pop(self.actividad, None)
                    (getattr(self, "_aviso_fallos_seguidos", {})
                     or {}).pop(self.actividad, None)
                self._cooldown_salidas = 0
                self._cooldown_extensiones = 0
                self._cooldown_vence_base = None
            niveles = {"buscando_item": 1, "presion_larga": 4,
                       "aviso": 5, "jugando": 8}
            if nuevo in niveles:
                self._marcar_avance(f"estado {nuevo} ({razon})", niveles[nuevo])
            elif nuevo == "cooldown":
                ahora_cd = time.time()
                futuros = [self._bloqueo_hasta(m) - ahora_cd
                           for m in self._actividades_permitidas()
                           if self._bloqueada(m, ahora_cd)]
                self._cooldown_desde = ahora_cd
                self._cooldown_falta_inicial = min(futuros) if futuros else 0.0
                self._cooldown_ultima_falta = None
                self._cooldown_ultimo_baja_t = ahora_cd
                # Reentrar a cooldown seguido NO es avance nuevo: si un
                # banner falso lo rearma cada pocos segundos, marcar
                # avance/hito aquí apagaba sin_avance y el detector de
                # loop para siempre (cuenta clavada en «espero 2 s»).
                if ahora_cd - self._ultimo_cooldown_t >= 60:
                    self._marcar_avance(f"cooldown ({razon})", forzar=True,
                                        reiniciar_nivel=True)
                else:
                    log("COOLDOWN_REENTRADA_SIN_AVANCE", razon=razon,
                        nota="reentrada seguida a cooldown, no reinicia watchdogs")
                self._ultimo_cooldown_t = ahora_cd

    def _persistir(self):
        """Guarda estado/cooldowns/intentos/aprendido para reanudar tras reinicio."""
        try:
            self.cfg["cooldown_hasta"] = self.cooldown_hasta
            self.cfg["intentos"] = self.intentos
            self.cfg["ultimo_estado"] = self.estado
            save_cfg(self.cfg)
        except Exception:
            log_error("persistir estado")

    # ---------- watchdog de progreso: sin avance -> parar + diagnóstico ----------
    def _reiniciar_progreso(self, tipo):
        self._ultimo_avance_t = time.time()
        self._ultimo_avance = tipo
        self._avance_nivel = 0
        self._pausa_progreso_desde = None
        self._pausa_progreso_motivo = ""
        self._pausa_progreso_acumulada = 0.0
        self._sin_avance_disparado = False
        self._sin_avance_info = None
        self._loop_hist = []
        self._loop_disparado = False
        self._loop_info = None
        self._loop_detecciones = 0
        self._loop_suprimir_hasta = 0
        self._atasco_desde = None
        self._avance_episodio = set()
        self._aprendizaje_episodio = set()
        self._recuperaciones = []
        log("PROGRESO_REINICIO", avance=tipo, limite_s=LIMITE_SIN_AVANCE_S)

    # ---------- detector de loop: secuencia/acción repetida sin hito ----------
    _HITOS_LOOP = ("tiro hecho", "resultado observado",
                   "actividad terminada", "cooldown leído/entrado",
                   "cooldown (")

    def _hito_loop(self, tipo):
        """Hito real: reinicia el historial de loop. Tiros repetidos con
        resultado y cambios de actividad tras cooldown nunca disparan."""
        if tipo.startswith(self._HITOS_LOOP):
            if self._loop_hist:
                log("LOOP_HISTORIAL_REINICIO", hito=tipo)
            self._loop_hist = []
            self._loop_detecciones = 0
            self._loop_suprimir_hasta = 0
            self._atasco_desde = None
            self._avance_episodio = set()
            self._aprendizaje_episodio = set()
            self._recuperaciones = []

    @staticmethod
    def _token_loop(entrada, con_destino=False):
        token = entrada["tipo"] + ":" + entrada["nombre"]
        if con_destino and entrada.get("destino"):
            x, y = entrada["destino"]
            token += f"@{round(x / 40)},{round(y / 40)}"
        return token

    def _detectar_loop(self):
        """Revisa el historial (ya sin hitos: esos lo reinician).
        Devuelve dict de detección o None."""
        hist = self._loop_hist
        tokens = [self._token_loop(e) for e in hist]
        # (b) misma acción con clic 5+ veces sin estado útil entre medias
        if hist and hist[-1]["tipo"] == "accion":
            token_accion = self._token_loop(hist[-1], con_destino=True)
            indices = [i for i, e in enumerate(hist)
                       if e["tipo"] == "accion"
                       and self._token_loop(e, con_destino=True) == token_accion]
            if len(indices) >= LOOP_ACCION_REPETICIONES:
                entre = hist[indices[0]:indices[-1] + 1]
                util = any(e["tipo"] == "estado" and e["nombre"] in
                           ("jugando", "cooldown") for e in entre)
                if not util:
                    return {"tipo_deteccion": "accion_repetida",
                            "secuencia": [token_accion],
                            "repeticiones": len(indices),
                            "desde": hist[indices[0]]["t"],
                            "hasta": hist[indices[-1]]["t"]}
        # (d) mismo estado entrando una y otra vez sin hito entre
        # medias (ciclo largo o con ruido que la secuencia exacta
        # no caza): 6 entradas al mismo estado en la ventana.
        conteos_estado = {}
        for e in hist:
            if e["tipo"] == "estado":
                conteos_estado[e["nombre"]] = \
                    conteos_estado.get(e["nombre"], 0) + 1
        for nombre, veces in conteos_estado.items():
            if veces >= 6 and nombre not in ("jugando", "cooldown"):
                entradas = [e for e in hist if e["tipo"] == "estado"
                            and e["nombre"] == nombre]
                return {"tipo_deteccion": "estado_repetido",
                        "secuencia": ["estado:" + nombre],
                        "repeticiones": veces,
                        "desde": entradas[0]["t"],
                        "hasta": entradas[-1]["t"]}
        # (a)/(c) secuencia de 2-6 repetida (L=2 es alternancia;
        # ciclos largos de 5-6 bastan 2 vueltas sin hito)
        for largo in (2, 3, 4, 5, 6):
            reps = LOOP_SECUENCIA_REPETICIONES if largo <= 4 else 2
            total = largo * reps
            if len(tokens) < total:
                continue
            cola = tokens[-total:]
            bloque = cola[:largo]
            if len(set(bloque)) < 2:
                continue  # AAAA no es secuencia
            if all(cola[i:i + largo] == bloque
                   for i in range(0, total, largo)):
                return {"tipo_deteccion": ("alternancia" if largo == 2
                                           else "secuencia"),
                        "secuencia": bloque,
                        "repeticiones": reps,
                        "desde": hist[-total]["t"],
                        "hasta": hist[-1]["t"]}
        return None

    def _registrar_loop(self, tipo, nombre, destino=None):
        """Anota una transición de estado o acción con clic y revisa si
        hay loop. True si detectó loop y detuvo la corrida (el que iba
        a clicar debe abortar ese clic)."""
        if not self.running or self._loop_disparado:
            return False
        ahora = time.time()
        self._loop_hist = [e for e in self._loop_hist
                           if ahora - e["t"] <= LOOP_VENTANA_S]
        self._loop_hist.append({
            "t": ahora, "tipo": tipo, "nombre": nombre,
            "destino": [int(destino[0]), int(destino[1])] if destino else None,
            "estado": self.estado})
        if len(self._loop_hist) < getattr(
                self, "_loop_suprimir_hasta", 0) and \
                time.time() < getattr(self, "_loop_suprimir_hasta_t", 0):
            return False  # gracia tras recuperar (conteo Y tiempo)
        deteccion = self._detectar_loop()
        if deteccion:
            self._loop_detecciones = getattr(
                self, "_loop_detecciones", 0) + 1
            log("LOOP_DETECCION_EPISODIO",
                deteccion=self._loop_detecciones,
                tipo_deteccion=deteccion["tipo_deteccion"],
                secuencia=deteccion["secuencia"],
                nota="si la recuperacion no lo saca, la siguiente "
                     "deteccion para y manda el diagnostico")
            if self._intentar_recuperacion(
                    "loop sin hitos ni aprendizaje"):
                return True   # abortar el clic, seguir vivo
            self._detener_por_loop(deteccion, ahora)
            return True
        return False

    def _detener_por_loop(self, deteccion, ahora):
        if self._salir_minijuego_atascado("loop"):
            return True
        """Termina la corrida (no sigue en loop) y genera el diagnóstico
        con motivo «loop» para Natalia."""
        conteos = {}
        for e in self._loop_hist:
            token = self._token_loop(e)
            conteos[token] = conteos.get(token, 0) + 1
        info = {"motivo": "loop",
                "tipo_deteccion": deteccion["tipo_deteccion"],
                "secuencia_repetida": deteccion["secuencia"],
                "repeticiones": deteccion["repeticiones"],
                "conteos": conteos,
                "primera_vez": datetime.datetime.fromtimestamp(
                    deteccion["desde"]).isoformat(timespec="seconds"),
                "ultima_vez": datetime.datetime.fromtimestamp(
                    deteccion["hasta"]).isoformat(timespec="seconds"),
                "duracion_s": round(deteccion["hasta"] - deteccion["desde"], 1),
                "ventana_historial_s": LOOP_VENTANA_S,
                "estado_donde_se_quedo": self.estado,
                "actividad": self.actividad,
                "estado_completo": self._estado_completo,
                "sonda_juego_disponible": bool(self._sonda),
                "historial": [{
                    "hora": datetime.datetime.fromtimestamp(
                        e["t"]).isoformat(timespec="seconds"),
                    "tipo": e["tipo"], "nombre": e["nombre"],
                    "destino": e["destino"], "estado": e["estado"]}
                    for e in self._loop_hist[-40:]]}
        self._loop_info = info
        self._recop_congelar("loop", {"info": info})
        self._recop_snapshot("loop")
        self._loop_disparado = True
        log("LOOP_DETECTADO", motivo="loop",
            tipo_deteccion=info["tipo_deteccion"],
            secuencia=info["secuencia_repetida"],
            repeticiones=info["repeticiones"], conteos=conteos,
            duracion_s=info["duracion_s"], estado=self.estado,
            actividad=self.actividad,
            estado_completo=self._estado_completo,
            sonda_disponible=bool(self._sonda),
            nota="detengo la corrida y genero diagnóstico para Natalia")
        self._soltar_mouse()
        if self._active_since:
            self.stats["active_s"] += ahora - self._active_since
            self._active_since = None
        self.running = False
        self._pausa_progreso_desde = None
        self._set_estado("pausa", "loop detectado: detengo la corrida")
        self._set_status(
            "Pare de emergencia: loop sin aprender nada nuevo "
            "ni recuperarme solo. Generando el diagnostico "
            "para Natalia…")
        self._captura_fallo(
            "loop-detectado", motivo="loop %s x%d en %s: %s" % (
                info["tipo_deteccion"], info["repeticiones"],
                self.estado, info["secuencia_repetida"]),
            sincrona=True)
        ruta = self.create_diagnostic("loop", automatico=True)
        if ruta:
            self._set_status("Me detuve porque entré en un loop sin avanzar. "
                            f"Diagnóstico actualizado en {os.path.basename(ruta)}"
                            " — ese es el que debes mandar a Natalia.")
        else:
            self._set_status("Me detuve por un loop y no pude crear el "
                            "diagnóstico; revisa el log y mándaselo a Natalia.")
        log("LOOP_DETENIDO", diagnostico=ruta)
        self._registrar_parada(
            "loop", "entré en un loop sin avanzar ni aprender "
                    "nada nuevo")
        return True

    def _marcar_avance(self, tipo, nivel=0, forzar=False, reiniciar_nivel=False):
        """Avance real: transición útil, item/aviso encontrado, clic de
        acción, tiro hecho, resultado observado, cooldown leído o
        actividad terminada. Detecciones repetidas sin cambio y repetir
        un nivel ya alcanzado en el ciclo NO cuentan. Devuelve si contó."""
        if not self.running or self._sin_avance_disparado:
            return False
        self._hito_loop(tipo)
        ahora = time.time()
        if not forzar and nivel <= self._avance_nivel:
            return False
        if tipo == self._ultimo_avance and ahora - self._ultimo_avance_t < 2.0:
            return False  # mismo avance reportado dos veces seguidas
        # diag-9c03 clase completa: un avance forzado repetido sin
        # hito entre medias (partida terminada que no sale, minijuego
        # visible que se retoma y se pierde...) no reinicia el
        # watchdog cada vuelta; solo la primera vez del episodio.
        clave_avance = re.sub(r"\d+", "#", tipo)
        if forzar and clave_avance in getattr(
                self, "_avance_episodio", set()):
            log("AVANCE_REPETIDO_SIN_REINICIO", avance=tipo,
                nota="ya conto en este episodio sin hito nuevo")
            return False
        if forzar:
            if not hasattr(self, "_avance_episodio"):
                self._avance_episodio = set()
            self._avance_episodio.add(clave_avance)
        self._ultimo_avance_t = ahora
        self._ultimo_avance = tipo
        self._avance_nivel = 0 if reiniciar_nivel else max(self._avance_nivel, nivel)
        self._pausa_progreso_desde = None
        self._pausa_progreso_motivo = ""
        self._pausa_progreso_acumulada = 0.0
        log("AVANCE", avance=tipo, nivel=self._avance_nivel, estado=self.estado,
            actividad=self.actividad)
        return True

    def _marcar_aprendizaje(self, tipo, texto_ventana=None):
        """Jose 03:46: el paro de emergencia SOLO si se atasca;
        mientras aprenda de verdad, sigue aunque falle tiros.
        Aprendizaje = observacion nueva, ajuste de objetivo/
        angulo, digito aprendido, lectura nueva de cooldown/
        XP/ores, intervalo Ctrl medido, drop recogido. Reinicia
        el conteo sin avance y el historial de loop, y la
        ventana dice en simple que esta aprendiendo."""
        ahora = time.time()
        # Aprendizaje repetido del mismo tipo (ore tras ore, aviso
        # tras aviso) no es informacion nueva: no borra el historial
        # de loop ni las recuperaciones ni cuenta como dato nuevo.
        clave_apr = re.sub(r"\d+", "#", tipo)
        if not hasattr(self, "_aprendizaje_episodio"):
            self._aprendizaje_episodio = set()
        repetido = clave_apr in self._aprendizaje_episodio
        self._aprendizaje_episodio.add(clave_apr)
        self._ultimo_aprendizaje = tipo
        self._ultimo_aprendizaje_t = ahora
        if repetido:
            log("APRENDIZAJE_REPETIDO", tipo=tipo,
                nota="mismo tipo ya aprendido en este episodio: "
                     "no reinicia watchdogs ni cuenta dato nuevo")
            return
        self._exit_atasco_seguidos = 0
        self._aprendizaje_total = getattr(
            self, "_aprendizaje_total", 0) + 1
        self._recuperaciones = []
        self._atasco_desde = None
        self._loop_detecciones = 0
        if getattr(self, "running", False):
            self._ultimo_avance_t = ahora
            self._ultimo_avance = "aprendizaje: " + tipo
            self._pausa_progreso_acumulada = 0.0
            self._pausa_progreso_desde = None
            if getattr(self, "_loop_hist", None):
                self._loop_hist = []
            log("APRENDIZAJE", tipo=tipo,
                total=self._aprendizaje_total,
                nota="sigo aprendiendo: no hay paro de "
                     "emergencia mientras haya informacion nueva")
            if texto_ventana and ahora - getattr(
                    self, "_aprendizaje_status_t", 0) >= 3.0:
                self._aprendizaje_status_t = ahora
                self._set_status(texto_ventana)
        # aprendizaje nuevo importante: el archivo para Natalia
        # se actualiza solo (con limite, en hilo aparte)
        self._diag_periodico_si_toca(ahora, importante=True)

    def _intentar_recuperacion(self, motivo_atasco):
        """Antes de parar: estrategias distintas segun el
        atasco, anotadas. True si intento una (darle otros
        90 s); False si ya se agotaron y toca paro real."""
        intentos = getattr(self, "_recuperaciones", None)
        if intentos is None:
            intentos = self._recuperaciones = []
        ahora_rec = time.time()
        if getattr(self, "_atasco_desde", None) is None:
            self._atasco_desde = ahora_rec
        if (len(intentos) >= RECUPERACION_MAX_EPISODIO
                or ahora_rec - self._atasco_desde
                >= ATASCO_EPISODIO_MAX_S):
            log("RECUPERACION_AGOTADA", intentos=intentos,
                atasco_s=round(ahora_rec - self._atasco_desde, 1),
                nota="episodio de atasco sin hito ni aprendizaje "
                     "nuevo: paro y mando el diagnostico ya, sin "
                     "esperar datos nuevos ni 5 min")
            return False
        if self.estado == "jugando" and \
                self._salir_minijuego_atascado(motivo_atasco):
            return True
        estrategias = []
        if self.estado in ("buscando_item", "aviso", "error",
                           "aprendiendo"):
            estrategias = ["re-detectar estado desde cero",
                           "cerrar/abrir inventario (ITEMS)",
                           "cambiar de actividad marcada",
                           "esperar un cooldown corto y reintentar"]
        elif self.estado == "cooldown":
            estrategias = ["re-detectar estado desde cero",
                           "volver a mineria si esta marcada",
                           "esperar un cooldown corto y reintentar"]
        else:
            estrategias = ["re-detectar estado desde cero",
                           "esperar un cooldown corto y reintentar"]
        for estrategia in estrategias:
            if estrategia in intentos:
                continue
            intentos.append(estrategia)
            log("RECUPERACION_INTENTO", estrategia=estrategia,
                motivo=motivo_atasco, estado=self.estado,
                actividad=self.actividad,
                intentos=intentos,
                nota="atasco sin informacion nueva: intento "
                     "recuperarme solo antes de parar")
            self._set_status(
                "Me atasque un poco (%s): intento %s y sigo "
                "aprendiendo." % (motivo_atasco, estrategia))
            self._soltar_mouse()
            self._learn = {"modo": None, "buenos": 0,
                           "muestras": []}
            self._tiro_pendiente = None
            if estrategia.startswith("cerrar/abrir"):
                self._items_espera_hasta = 0.0
                self._inventario_abierto = None
            if estrategia.startswith("cambiar de actividad"):
                permitidas = [m for m in
                              self._actividades_permitidas()
                              if m != self.actividad]
                if permitidas:
                    self.actividad = permitidas[0]
            if estrategia.startswith("esperar"):
                self._next_try = time.time() + 8.0
            if estrategia.startswith("volver a mineria") \
                    and self._hacer().get("minar"):
                self._mineria_activa = False
            # diag-66fc80ca: la supresion se ponia DESPUES de
            # _set_estado, asi que la propia transicion de la
            # recuperacion disparaba la siguiente deteccion y
            # agotaba las estrategias en el mismo segundo sin
            # darles oportunidad. Supresion primero.
            self._loop_suprimir_hasta_t = time.time() + 600
            self._loop_suprimir_hasta = len(
                getattr(self, "_loop_hist", [])) + 8
            self._set_estado("aprendiendo",
                             "recuperacion: " + estrategia)
            # Gracia corta, no otros 90 s (diag-9c03: 4 estrategias
            # x 90 s = loop de 4 min sin envio). El historial de
            # loop NO se borra: se suprime la deteccion unas
            # entradas para juntar evidencia nueva y, si el patron
            # sigue, la siguiente deteccion para y manda.
            self._ultimo_avance_t = (time.time()
                                     - LIMITE_SIN_AVANCE_S
                                     + RECUPERACION_GRACIA_S)
            self._ultimo_avance = "recuperacion: " + estrategia
            self._pausa_progreso_acumulada = 0.0
            self._pausa_progreso_desde = None
            return True
        return False

    def _espera_legitima(self, ahora):
        """Espera con cuenta regresiva propia que pausa el conteo de sin
        avance. Devuelve (hasta, motivo) o (0, "")."""
        candidatos = []
        if getattr(self, "_admin_bloqueo_clics", False):
            candidatos.append((ahora + 60.0,
                               "juego elevado: degradado sin clics, "
                               "reviso cada minuto"))
        if getattr(self, "_dev_enviando", False):
            desde = getattr(self, "_dev_enviando_desde", ahora)
            candidatos.append((desde + 180.0,
                               "mandando el diagnóstico por WhatsApp"))
        if not any(self._hacer().values()):
            return (ahora + 3600.0, "ningún checkbox marcado")
        if self.estado == "cooldown" and self._debe_minar(ahora) \
                and self._actividades_permitidas() and all(
                    self._bloqueada(m, ahora)
                    for m in self._actividades_permitidas()):
            # Minando en cooldown: la espera legitima topa al
            # vencimiento del cooldown + 15 s; si el temporizador
            # se rearma, no pausa el watchdog para siempre.
            tope_mina = min(
                self._bloqueo_hasta(m)
                for m in self._actividades_permitidas()) + 15.0
            if getattr(self, "_cooldown_desde", 0):
                # Banner falso que rearma: manda lo anunciado al
                # entrar, no el vencimiento inventado.
                tope_mina = min(
                    tope_mina,
                    self._cooldown_desde
                    + self._cooldown_falta_inicial + 15.0)
            if ahora <= tope_mina:
                candidatos.append((tope_mina,
                                   "minando en cooldown confirmado"))
        if self.estado == "cooldown" and self._debe_minar(ahora) \
                and not self._actividades_permitidas():
            # Solo minar: minar continuo es el avance esperado.
            return (ahora + 3600.0, "solo minar: minería continua")
        if self.estado == "cooldown" and self._actividades_permitidas() \
                and all(self._bloqueada(m, ahora)
                        for m in self._actividades_permitidas()):
            # Tope: la pausa legítima dura lo anunciado al entrar + 15 s.
            # Si el temporizador se rearma, no pausa los watchdogs siempre.
            tope = (self._cooldown_desde + self._cooldown_falta_inicial + 15.0
                    if self._cooldown_desde else ahora + 15.0)
            if ahora <= tope:
                candidatos.append((min(min(
                    self._bloqueo_hasta(m)
                    for m in self._actividades_permitidas()), tope),
                    "cooldown confirmado de las actividades marcadas"))
        if self.estado == "esperando" and self._espera_hasta > ahora:
            candidatos.append((self._espera_hasta, "pausa breve de protección"))
        if self.estado == "presion_larga" and self._press_until > ahora:
            candidatos.append((self._press_until, "presión larga del item"))
        if self._tiro_pendiente:
            candidatos.append((self._tiro_pendiente["t"] + 3.5,
                               "observando el resultado del tiro"))
        if self._items_espera_hasta > ahora:
            candidatos.append((self._items_espera_hasta,
                               "esperando a que abra el inventario"))
        if self.estado in ("aprendiendo", "buscando_item", "error") \
                and self._next_try > ahora:
            # diag-fa1a: reintentos crecientes pausaban el watchdog
            # para siempre (115 s acumulados y subiendo) y nunca se
            # declaró el atasco. La pausa por reintentos tiene tope
            # acumulado desde el último avance: pasado el tope, el
            # conteo sin avance corre y dispara recuperación/paro.
            pausado = self._pausa_progreso_acumulada + (
                ahora - self._pausa_progreso_desde
                if self._pausa_progreso_desde else 0.0)
            if pausado < 25.0:
                candidatos.append((self._next_try,
                                   "reintento programado"))
        candidatos = [c for c in candidatos if c[0] > ahora]
        return max(candidatos) if candidatos else (0.0, "")

    def _info_progreso(self, ahora=None):
        ahora = time.time() if ahora is None else ahora
        pausado = self._pausa_progreso_acumulada + (
            ahora - self._pausa_progreso_desde
            if self._pausa_progreso_desde else 0.0)
        return {"limite_sin_avance_s": LIMITE_SIN_AVANCE_S,
                "ultimo_avance": self._ultimo_avance,
                "ultimo_avance_hora": datetime.datetime.fromtimestamp(
                    self._ultimo_avance_t).isoformat(timespec="seconds"),
                "segundos_sin_avance": round(
                    max(0.0, ahora - self._ultimo_avance_t - pausado), 1),
                "espera_legitima_pausada_s": round(pausado, 1),
                "nivel_ciclo": self._avance_nivel,
                "ultimo_aprendizaje": getattr(
                    self, "_ultimo_aprendizaje", None),
                "aprendizaje_total": getattr(
                    self, "_aprendizaje_total", 0),
                "recuperaciones_intentadas": list(getattr(
                    self, "_recuperaciones", [])),
                "estado": self.estado, "actividad": self.actividad,
                "estado_completo": self._estado_completo,
                "sonda_juego_disponible": bool(self._sonda)}

    def _revisar_progreso(self, ahora=None):
        """True si se detuvo por sin avance. No actúa si Jose pausó (F8/F9)
        ni durante esperas legítimas: esas pausan el conteo."""
        if not self.running or self._sin_avance_disparado:
            return False
        ahora = time.time() if ahora is None else ahora
        hasta, motivo = self._espera_legitima(ahora)
        if hasta > ahora:
            if self._pausa_progreso_desde is None:
                self._pausa_progreso_desde = ahora
                self._pausa_progreso_motivo = motivo
                log("PROGRESO_ESPERA_LEGITIMA", motivo=motivo,
                    espera_s=round(hasta - ahora, 1),
                    nota="conteo de sin avance pausado durante la espera")
            return False
        if self._pausa_progreso_desde is not None:
            pausado = ahora - self._pausa_progreso_desde
            self._pausa_progreso_acumulada += pausado
            log("PROGRESO_ESPERA_FIN", motivo=self._pausa_progreso_motivo,
                pausado_s=round(pausado, 1),
                acumulado_s=round(self._pausa_progreso_acumulada, 1))
            self._pausa_progreso_desde = None
            self._pausa_progreso_motivo = ""
        sin_avance = (ahora - self._ultimo_avance_t
                      - self._pausa_progreso_acumulada)
        if sin_avance >= LIMITE_SIN_AVANCE_S:
            # Jose 03:46: paro solo si de verdad esta atascado
            # sin informacion nueva tras recuperarse solo
            if self._intentar_recuperacion(
                    "%.0f s sin avance ni aprendizaje"
                    % sin_avance):
                return False
            return self._detener_por_sin_avance(ahora, sin_avance)
        return False

    def _detener_por_sin_avance(self, ahora, sin_avance,
                                motivo="sin_avance", detalle=""):
        if self._salir_minijuego_atascado(motivo):
            return False
        """Termina la corrida (no reintenta en bucle) y genera el
        diagnóstico con motivo «sin_avance» para Natalia."""
        info = self._info_progreso(ahora)
        info.update({"motivo": motivo, "detalle": detalle,
                     "estado_donde_se_quedo": self.estado,
                     "tiempo_sin_avanzar_s": round(sin_avance, 1)})
        self._sin_avance_info = info
        self._sin_avance_disparado = True
        log("SIN_AVANCE", motivo=motivo, detalle=detalle,
            estado=self.estado,
            actividad=self.actividad,
            tiempo_sin_avanzar_s=round(sin_avance, 1),
            limite_s=LIMITE_SIN_AVANCE_S,
            ultimo_avance=self._ultimo_avance,
            ultimo_avance_hora=info["ultimo_avance_hora"],
            estado_completo=self._estado_completo,
            sonda_disponible=bool(self._sonda),
            nota="detengo la corrida y genero diagnóstico para Natalia")
        self._soltar_mouse()
        if self._active_since:
            self.stats["active_s"] += ahora - self._active_since
            self._active_since = None
        self.running = False
        self._pausa_progreso_desde = None
        self._set_estado("pausa", "sin avance: detengo la corrida")
        self._set_status(
            "Pare de emergencia: me atasque sin aprender nada "
            "nuevo ni recuperarme solo. Generando el "
            "diagnostico para Natalia…")
        self._captura_fallo(
            "sin-avance-atasco",
            motivo=detalle or "sin avance %d s" % int(sin_avance),
            sincrona=True)
        ruta = self.create_diagnostic(motivo, automatico=True)
        if ruta:
            self._set_status(
                "Me detuve: %s. Diagnóstico actualizado en %s — "
                "ese es el que debes mandar a Natalia."
                % (detalle or "no avancé en %d s"
                   % int(LIMITE_SIN_AVANCE_S),
                   os.path.basename(ruta)))
        else:
            self._set_status("Me detuve porque no avancé y no pude crear "
                            "el diagnóstico; revisa el log y mándaselo a Natalia.")
        log("SIN_AVANCE_DETENIDO", diagnostico=ruta)
        self._registrar_parada(
            motivo, detalle or
            "no avancé ni aprendí nada nuevo en %d s"
            % int(LIMITE_SIN_AVANCE_S))
        return True

    def _watchdog(self):
        while True:
            time.sleep(5)
            if self._enviando():
                self._watchdog_beat = time.time()
                continue
            # v48 RAM también en cooldown/minería/pausa: el
            # bloque 1 s del bucle no corre en esos estados.
            try:
                _rec = self._asegurar_recop()
                _ult = (_rec.serie_fps_cpu[-1]["t"]
                        if _rec.serie_fps_cpu else 0)
                if time.time() - _ult > 4:
                    _rec.serie("serie_fps_cpu", {
                        "t": round(time.time(), 3), "fps": None,
                        "cpu_pct_1_nucleo": None,
                        **(_ram_proceso_mb() or {"ram_mb": None}),
                        "estado": self.estado,
                        "actividad": getattr(self, "actividad", None),
                        "muestra": "watchdog"}, 600)
            except Exception:
                pass
            # diag-33: actualizar el reloj de recopilación
            # también en pausa; si no, el F8 acreditaba el hueco.
            self._acumular_recopilacion()
            if not self.running:
                continue
            if time.time() - getattr(
                    self, "_cdp_revision_t", 0) >= 120:
                self._cdp_revision_t = time.time()
                threading.Thread(
                    target=self._cdp_revisar_si_aparece,
                    daemon=True).start()
            # Primero progreso: si lleva 90 s sin avance real, termina la
            # corrida con diagnóstico en vez de reiniciar en bucle.
            self._diag_periodico_si_toca()
            if self._revisar_progreso():
                continue
            if time.time() - self._watchdog_beat > 20:
                log("WATCHDOG", nota="bucle sin latido >20s, reinicio el ciclo")
                self._soltar_mouse()
                self._learn = {"modo": None, "buenos": 0, "muestras": []}
                self._set_estado("aprendiendo", "watchdog")
                self._watchdog_beat = time.time()

    def _soltar_mouse(self):
        self._soltar_ctrl()
        if getattr(self, "_mouse_down", False):
            try:
                from pynput.mouse import Button, Controller
                Controller().release(Button.left)
            except Exception:
                pass
            self._mouse_down = False
            log("MOUSE_SOLTADO")

    # ---------- cooldown por actividad (confirmado vs persistido) ----------
    def _asegurar_cd(self):
        # Segunda pasada: _detectar_banner/_cuenta_anterior_cd
        # explotaban si estos no existian (App a medias).
        for _clave, _defecto in (
                ("cooldown_hasta", {}), ("intentos", {}),
                ("sin_confirmar", {"darts": 0, "hoops": 0}),
                ("_banner_aceptada", {}),
                ("_banner_pendiente", {}),
                ("_ultima_partida_fin_t", {}),
                ("_historial_partidas", []),
                ("_partidas", {})):
            if not hasattr(self, _clave):
                setattr(self, _clave, _defecto)
        if not hasattr(self, "_cd_estado"):
            self._cd_estado = {m: {"tipo": "sin_leer"}
                               for m in ("darts", "hoops")}
        if not hasattr(self, "_stats_mineria"):
            self._stats_mineria = self._stats_mineria_nuevas()
        if not hasattr(self, "_lectura_cd"):
            self._lectura_cd = {"exitos": 0, "fallos": 0,
                                "tiempos_ms": [], "aprendidos": 0,
                                "cache_hits": 0}
            self._banner_cache = {}
            self._banner_obs = []
            self._glifos_banner = None
            self._glifos_xp = None
            self._ocr_banner_pendiente = None
        if not hasattr(self, "cooldown_confirmado"):
            self.cooldown_confirmado = set()
        if not hasattr(self, "cooldown_tiempo_confirmado"):
            self.cooldown_tiempo_confirmado = set()
        if not hasattr(self, "_cooldown_registrado_en"):
            self._cooldown_registrado_en = {}
        if not hasattr(self, "_cooldown_espera_s"):
            self._cooldown_espera_s = {}
        if not hasattr(self, "_banner_ilegible_veces"):
            self._banner_ilegible_veces = {}
        if not hasattr(self, "_cd_placeholder"):
            self._cd_placeholder = set()
        if not hasattr(self, "_ultimo_intento_actividad"):
            self._ultimo_intento_actividad = None
            self._ultimo_intento_t = 0.0
            self._banner_ignorado_log_t = 0.0
        if not hasattr(self, "_banner_base"):
            self._banner_base = None
        if not hasattr(self, "_dialogo_clics"):
            self._dialogo_clics = 0
            self._dialogo_clic_t = 0.0

    def _cd_bloquea(self, modo, ahora):
        """True solo si el cooldown de esa actividad está confirmado en
        esta sesión y aún no vence. Persistido/conservador sin confirmar
        no bloquea: esa actividad se intenta de verdad."""
        self._asegurar_cd()
        return (modo in self.cooldown_confirmado
                and self.cooldown_hasta.get(modo, 0) > ahora)

    def _cd_reverificable(self, modo, ahora):
        """Cooldown confirmado pero con tiempo no confirmado (banner sin
        dígitos legibles / conservador): pasado un margen razonable se
        puede reintentar para que el banner real diga cuánto falta."""
        self._asegurar_cd()
        if modo not in self.cooldown_confirmado:
            return False
        if modo in self.cooldown_tiempo_confirmado:
            return False
        if self._cuenta_anterior_cd(modo, ahora):
            return False
        registrado = self._cooldown_registrado_en.get(modo, 0)
        espera = self._cooldown_espera_s.get(
            modo, COOLDOWN_REVERIFICAR_TRAS_S)
        return bool(registrado and ahora - registrado >= espera)

    def _siguiente_tras_cooldown(self, modo, segundos, ahora,
                                 tiempo_confirmado=True, razon=""):
        """Tras registrar el cooldown de `modo`: probar la otra actividad
        si no está confirmada en cooldown (aunque tenga uno persistido),
        o esperar solo si ambas están confirmadas."""
        # diag-33: tras F9, una relectura de banner hizo
        # pausa -> buscando_item sin F8 y quedo zombi 700 s.
        # En pausa se registra el cooldown, pero NO se cambia
        # de estado ni se reanuda: manda Jose con F8.
        if not getattr(self, "running", False) \
                or getattr(self, "estado", None) == "pausa":
            log("COOLDOWN_EN_PAUSA_SIN_REANUDAR", actividad=modo,
                nota="cooldown registrado en pausa; no cambio de "
                     "estado hasta F8")
            return
        disp = self._actividad_disponible(ahora)
        nombre = NOMBRES_ACTIVIDAD.get(modo, modo)
        if disp:
            self.actividad = disp
            if self.cooldown_hasta.get(disp, 0) > ahora:
                log("COOLDOWN_SIN_CONFIRMAR_SE_INTENTA", actividad=disp,
                    restante_s=round(self.cooldown_hasta[disp] - ahora),
                    nota="persistido/conservador sin confirmar en esta "
                         "sesión: se intenta de verdad, el banner manda")
            otro = NOMBRES_ACTIVIDAD.get(disp, disp)
            if tiempo_confirmado:
                self._set_status(
                    f"{nombre.capitalize()} en cooldown {int(segundos)} s, "
                    f"pruebo {otro}.")
            elif razon.startswith("banner sin"):
                self._set_status(
                    f"No pude leer cuánto falta de {nombre}, "
                    f"pruebo {otro}.")
            else:
                self._set_status(
                    f"{nombre.capitalize()} en cooldown, pruebo {otro}.")
            self._set_estado(
                "buscando_item",
                f"{modo} en cooldown confirmado, pruebo {disp}")
        else:
            self._set_estado(
                "cooldown",
                "actividades marcadas en cooldown confirmado: "
                + ("mino mientras tanto" if self._hacer()["minar"]
                   else "espero sin minar (Minar no marcado)"))

    def _minijuego_en_pantalla(self, frame=None):
        """(modo, det) si un minijuego está clasificado en pantalla
        ahora mismo, o (None, {}). La partida visible manda sobre
        cualquier cooldown: diag-0223 entró a canastas, metió 4 y el
        programa se fue a «ambas en cooldown» con la partida viva."""
        frame = self._last_full if frame is None else frame
        if frame is None:
            return None, {}
        try:
            H, W = frame.shape[:2]
            half = cv2.resize(frame, (max(2, W // 2), max(2, H // 2)))
            return self._clasificar(half, (W, H))
        except Exception:
            return None, {}

    def _salir_partida_terminada(self, frame, modo, det, origen):
        """Pantalla «Game over» (canastas y dardos): la partida terminó, no se
        retoma ni se sigue clicando. Clic en EXIT (rojo abajo a la
        derecha, verificado en la captura) para reclamar puntos y
        volver al flujo inventario/cooldown. Bloqueo breve para no
        retomar la misma pantalla si EXIT no respondió."""
        # diag-33: una sola detección falsa (aviso de viento)
        # clicó EXIT con 3 vidas. Game over real persiste en
        # pantalla: exigir 2 detecciones seguidas del mismo
        # modo antes de salir; la primera solo se anota.
        ahora_go = time.time()
        if ahora_go < getattr(self,
                              "_game_over_bloqueo_hasta", 0):
            # EXIT ya clicado: no acumular sospecha durante
            # el bloqueo para salir de golpe al vencer.
            self._game_over_sospecha = None
            return False
        previo_go = getattr(self, "_game_over_sospecha", None)
        if previo_go and previo_go[0] == modo and (
                ahora_go - previo_go[1] < 0.2):
            return False  # misma mirada, no confirmacion
        if not previo_go or previo_go[0] != modo \
                or ahora_go - previo_go[1] > 4.0:
            self._game_over_sospecha = (modo, ahora_go)
            log("GAME_OVER_SOSPECHOSO", actividad=modo,
                origen=origen, game_over=det.get("game_over"),
                nota="primera deteccion: no clico EXIT hasta "
                     "confirmar en la siguiente mirada; un aviso "
                     "transitorio no saca la partida")
            return False
        self._game_over_sospecha = None
        H, W = frame.shape[:2]
        self.actividad = modo
        self._tiro_pendiente = None
        self.sin_confirmar[modo] = 0
        reg = self.intentos.setdefault(
            modo, {"clics": 0, "aciertos": 0, "fallos": 0})
        reg["fallos"] = 0
        # Resultado registrado: partida terminada; su cooldown aun
        # no se leyo (sale el banner al reintentar entrar). Mientras
        # tanto la otra actividad marcada va primero y, si ambas
        # estan asi/en cooldown, se mina segun checkboxes.
        term = getattr(self, "_terminada_sin_cd", None)
        if term is None:
            term = self._terminada_sin_cd = {}
        term[modo] = time.time()
        if not hasattr(self, "_cd_estado"):
            self._cd_estado = {}
        self._cd_estado[modo] = {"tipo": "sin_leer"}
        # diag-61170143: bloqueo de 15 s con el clic en la
        # banda negra = 13 reintentos identicos y loop.
        # Reintento a los 4 s variando el punto detectado.
        self._game_over_bloqueo_hasta = time.time() + 4
        intento_exit = getattr(self, "_exit_intentos", 0)
        self._exit_intentos = intento_exit + 1
        self._partida_cerrar(modo, "Game over → EXIT")
        log("PARTIDA_TERMINADA", actividad=modo, origen=origen,
            game_over=det.get("game_over"), intentos=reg,
            nota="«Game over» en pantalla: clic en EXIT para reclamar "
                 "y volver al flujo, no sigo clicando la partida")
        self._marcar_avance(f"partida terminada detectada ({modo})",
                            forzar=True, reiniciar_nivel=True)
        punto_exit = _punto_exit(frame, intento_exit)
        log("EXIT_CLIC", actividad=modo, intento=intento_exit + 1,
            punto=[round(punto_exit[0]), round(punto_exit[1])],
            ventana=[W, H],
            detectado=_detectar_boton_exit(frame) is not None,
            nota="EXIT anclado al boton/contenido, no a 0.95H "
                 "de la ventana con bandas negras")
        if not self._es_prueba():
            self._click(punto_exit)
        self._learn = {"modo": None, "buenos": 0, "muestras": []}
        self._set_estado("aprendiendo",
                         "partida terminada, salí con EXIT")
        self._set_status("Partida terminada: salí con EXIT y sigo solo.")
        return True

    def _prioridad_minijuego_visible(self, frame, origen):
        """Si hay minijuego en pantalla, salir de cooldown/esperando/
        buscando_item a jugarlo de inmediato. True si tomó el control."""
        modo, det = self._minijuego_en_pantalla(frame)
        if not modo:
            return False
        # Puerta de movimiento para TODOS, también marcado:
        # plataforma+aro falsos en el mapa tomaban el control
        # y borraban el cooldown sin moverse. Excepciones:
        # Game over / texto de inicio (evidencia propia) y la
        # entrada recién presionada de ESA actividad.
        _presionada_mov = getattr(
            self, "_ultimo_intento_actividad", None)
        _entrada_propia = (
            getattr(self, "estado", None) in ("aviso", "aprendiendo")
            and _presionada_mov == modo)
        if not det.get("game_over") and not det.get("texto_inicio") \
                and not _entrada_propia:
            firma_mov = None
            if modo == "hoops" and det.get("platform") \
                    and det.get("rim"):
                firma_mov = (det["platform"]["cx"],
                             det["platform"]["cy"],
                             det["rim"]["cx"], det["rim"]["cy"])
            elif modo == "darts" and det.get("arm"):
                firma_mov = (float(det["arm"][0]) * 57.2958,)
            if firma_mov is not None:
                ahora_mov = time.time()
                previa_mov = getattr(
                    self, "_visible_sospecha", None)
                _umbral_mov = 4.0 if modo == "darts" else max(
                    3.0, frame.shape[1] / 960.0 * 4.0)
                movio = bool(
                    previa_mov and previa_mov[0] == modo
                    and ahora_mov - previa_mov[1] <= 3.0
                    and len(previa_mov[2]) == len(firma_mov)
                    and max(abs(a - b) for a, b in zip(
                        firma_mov, previa_mov[2])) > _umbral_mov)
                if not movio:
                    if not previa_mov or previa_mov[0] != modo \
                            or ahora_mov - previa_mov[1] > 3.0:
                        self._visible_sospecha = (
                            modo, ahora_mov, firma_mov)
                    if ahora_mov - getattr(
                            self, "_visible_sospecha_log_t", 0) > 10:
                        self._visible_sospecha_log_t = ahora_mov
                        log("MINIJUEGO_VISIBLE_SIN_MOVIMIENTO",
                            actividad=modo, origen=origen,
                            nota="posible falso positivo en el "
                                 "mapa: sigo con lo marcado "
                                 "hasta ver movimiento")
                    return False
                self._visible_sospecha = None
        if not self._actividad_permitida(modo) and not det.get("game_over"):
            # Minijuego visible pero no marcado: no lo juego ni mino
            # dentro de él; espero a que Jose salga o lo marque.
            if time.time() - getattr(self, "_bloqueo_modo_log_t", 0) > 10:
                self._bloqueo_modo_log_t = time.time()
                log("MINIJUEGO_NO_MARCADO", actividad=modo,
                    hacer=self._hacer(),
                    nota="visible pero no marcado en los checkboxes: "
                         "no lo juego")
            self._set_status(
                f"Veo {NOMBRES_ACTIVIDAD.get(modo, modo)} pero no está "
                "marcado. Sal del minijuego o márcalo y sigo solo.")
            return True
        if det.get("game_over"):
            # Partida terminada visible: salir, no retomarla. Si ya
            # clicqué EXIT y sigue ahí, esperar el bloqueo sin ciclar.
            if time.time() < getattr(self, "_game_over_bloqueo_hasta", 0):
                # EXIT ya clicado y la pantalla sigue: esperar el
                # bloqueo aqui, nunca caer a buscar ITEMS dentro
                # del minijuego (loop diag-769d).
                self._set_status("Partida terminada: espero a que "
                                 "salga con EXIT y sigo solo.")
                return True
            # Primera sospecha sin confirmar: esperar la segunda
            # mirada aquí, sin caer a buscar ITEMS en el minijuego.
            self._salir_partida_terminada(frame, modo, det, origen)
            return True
        if (origen == "esperando"
                and time.time() < getattr(self, "_espera_hasta", 0)):
            # Pausa de protección vigente: respetarla. diag-0236:
            # esperando retomaba al instante por esta prioridad y el
            # ciclo resultado-no-observable -> cooldown-en-partida se
            # repitió generando diagnósticos sin pausa real.
            return False
        # Pantalla inicial de dardos que no arrancó tras los intentos:
        # respetar la espera de protección en vez de retomarla al
        # instante (diag-0227: 4 ciclos de lanzamientos + diagnóstico
        # cooldown-en-partida seguidos, sin pausa real).
        if (modo == "darts" and det.get("texto_inicio")
                and time.time() < getattr(self, "_inicio_bloqueo_hasta", 0)):
            return False
        estado_previo = self.estado
        if estado_previo == "jugando" and self.actividad == modo:
            return False
        # Su cooldown era falso: la partida está viva en pantalla.
        tenia_cd = modo in self.cooldown_hasta
        self._asegurar_cd()
        self._cd_estado[modo] = {"tipo": "listo"}
        self.cooldown_hasta.pop(modo, None)
        self.cooldown_confirmado.discard(modo)
        self.cooldown_tiempo_confirmado.discard(modo)
        self._cooldown_registrado_en.pop(modo, None)
        self._cooldown_espera_s.pop(modo, None)
        reg = self.intentos.setdefault(
            modo, {"clics": 0, "aciertos": 0, "fallos": 0})
        reg["fallos"] = 0
        self.sin_confirmar[modo] = 0
        self.actividad = modo
        self._partida_iniciar(modo, "partida en curso detectada")
        log("MINIJUEGO_VISIBLE_PRIORIDAD", actividad=modo,
            estado_previo=estado_previo, origen=origen,
            cooldown_descartado=tenia_cd,
            nota="partida viva en pantalla: el cooldown no manda, "
                 "vuelvo a jugarla")
        if estado_previo in ("cooldown", "esperando"):
            self._queue_annotated(frame, modo, "cooldown-en-partida", det)
            self._diag_episodio = False
            self._auto_diag("cooldown-en-partida")
        self._persistir()
        self._marcar_avance(f"minijuego visible, retomo partida ({modo})",
                            forzar=True)
        if modo == "darts" and det.get("texto_inicio"):
            self._preparar_inicio_dardos(det, origen)
        else:
            self._learn = {"modo": None, "buenos": 0, "muestras": []}
            self._set_estado("aprendiendo",
                             "minijuego visible en pantalla, retomo partida")
        return True

    def _entrar_cooldown(self, modo, segundos, razon, confirmado=True,
                         tiempo_confirmado=True, ahora=None):
        """Registra el cooldown de UNA actividad.

        confirmado: el banner real nombró esa actividad en esta sesión,
        o se intentó y el juego la rechazó con banner (o 3 fallos
        observados). tiempo_confirmado: los segundos salieron del
        banner y mandan tal cual, sin max() contra un conservador o
        persistido mayor. Sin dígitos legibles NO se inventan 600 s: espera corta de
        re-verificación y se reintenta (ver _registrar_banner_cooldown);
        el conservador largo solo tras varios reintentos cortos.
        """
        self._asegurar_cd()
        ahora = time.time() if ahora is None else ahora
        # Nunca declarar cooldown de una actividad cuya partida sigue
        # visible (con vidas en pantalla): solo termina cuando la
        # pantalla de minijuego desaparece o el banner lo confirma
        # tras salir. diag-0223: 3 «paso» falsos por el icono de
        # recompensa y cooldown con Score 4 en pantalla.
        if self.estado == "jugando":
            visto, det_visto = self._minijuego_en_pantalla()
            if visto == modo:
                log("COOLDOWN_EN_PARTIDA_BLOQUEADO", actividad=modo,
                    razon=razon, segundos_pedidos=int(segundos),
                    intentos=self.intentos.get(modo),
                    nota="la partida sigue visible: no entro a "
                         "cooldown, sigo jugando y dejo diagnóstico")
                if self._last_full is not None:
                    self._queue_annotated(self._last_full, modo,
                                          "cooldown-en-partida", det_visto)
                self._diag_episodio = False
                self._auto_diag("cooldown-en-partida")
                reg = self.intentos.setdefault(
                    modo, {"clics": 0, "aciertos": 0, "fallos": 0})
                reg["fallos"] = 0
                self.sin_confirmar[modo] = 0
                self._persistir()
                self._set_status("La partida sigue en pantalla, sigo "
                                 "jugando (diagnóstico generado).")
                return False
        segundos = float(segundos)
        hasta = ahora + segundos
        previo = self.cooldown_hasta.get(modo, 0)
        if tiempo_confirmado and segundos:
            # diag-1532: canastas heredó el banner de dardos
            # (828 s, vencía el mismo segundo que dardos) cuando
            # le quedaban 241 s: tiempo de más inventado. Un
            # cooldown no puede SALTAR hacia arriba si la
            # actividad no se jugó desde que se registró, ni
            # vencer justo cuando vence la otra: eso es el
            # banner de la otra actividad mal atribuido.
            otra = "hoops" if modo == "darts" else "darts"
            otra_hasta = self.cooldown_hasta.get(otra, 0)
            # Salto arriba LEGÍTIMO: se jugó/terminó la partida desde
            # el registro, o el previo era placeholder/sin confirmar
            # (la espera corta de 20 s no descarta la lectura real).
            jugo_desde = (
                getattr(self, "_terminada_sin_cd", {}).get(modo)
                or (getattr(self, "_ultima_partida_fin_t", {}) or {}).get(modo, 0)
                > self._cooldown_registrado_en.get(modo, 0))
            previo_firme = (modo in self.cooldown_tiempo_confirmado
                            and modo not in getattr(self, "_cd_placeholder", set()))
            salto = (previo_firme and not jugo_desde and previo > ahora
                     and segundos > (previo - ahora) + 30)
            misma_hora = (not jugo_desde and otra_hasta > ahora
                          and abs(hasta - otra_hasta) <= 6
                          and (previo <= ahora
                               or abs(previo - otra_hasta) > 60))
            if salto or misma_hora:
                log("BANNER_TIEMPO_DE_MAS_RECHAZADO", actividad=modo,
                    segundos_leidos=int(segundos),
                    restante_previo_s=(round(previo - ahora)
                                       if previo > ahora else None),
                    otra=otra,
                    nota="el banner leído es de la otra actividad "
                         "o saltó hacia arriba: conservo el tiempo "
                         "real que ya tenía, sin agregar de más")
                self._set_status(
                    "Ese banner era de la otra actividad; no le "
                    "agrego tiempo de más a %s." % (
                        "dardos" if modo == "darts" else "canastas"))
                return False
        ya_confirmado = modo in self.cooldown_confirmado
        # Relectura del mismo banner: vencimiento casi igual al ya
        # registrado y confirmado. Se ajusta sin contar avance otra vez.
        # OJO: si el previo era persistido/conservador mayor (p. ej.
        # 578 s) y el banner dice 154 s, NO es relectura: manda el banner.
        if (ya_confirmado and previo > ahora
                and abs(hasta - previo) <= 5):
            self.cooldown_hasta[modo] = hasta
            if tiempo_confirmado:
                self.cooldown_tiempo_confirmado.add(modo)
                self._cd_placeholder.discard(modo)
            self._asegurar_cd()
            self._cd_estado[modo] = {
                "tipo": "cooldown", "hasta": hasta,
                "confirmado": bool(tiempo_confirmado)}
            self._persistir()
            log("COOLDOWN_RELECTURA", actividad=modo, segundos=int(segundos),
                razon=razon, nota="ya estaba confirmado, no rearmo watchdogs")
            self._siguiente_tras_cooldown(modo, segundos, ahora,
                                          tiempo_confirmado, razon)
            return
        self.cooldown_hasta[modo] = hasta
        if tiempo_confirmado:
            self._cd_placeholder.discard(modo)
        elif segundos <= COOLDOWN_ESPERA_CORTA_S:
            self._cd_placeholder.add(modo)
        getattr(self, "_terminada_sin_cd", {}).pop(modo, None)
        self._cd_estado[modo] = {
            "tipo": "cooldown", "hasta": hasta,
            "confirmado": bool(tiempo_confirmado)}
        if confirmado:
            self.cooldown_confirmado.add(modo)
            self._cooldown_registrado_en[modo] = ahora
            # Cuándo se puede re-verificar un tiempo no confirmado:
            # espera corta si el banner no se leyó; el conservador
            # largo solo se re-verifica pasado el margen.
            self._cooldown_espera_s[modo] = (
                segundos if (not tiempo_confirmado
                             and segundos <= COOLDOWN_ESPERA_CORTA_S)
                else COOLDOWN_REVERIFICAR_TRAS_S)
            if tiempo_confirmado:
                self.cooldown_tiempo_confirmado.add(modo)
            else:
                self.cooldown_tiempo_confirmado.discard(modo)
        reg = self.intentos.setdefault(modo, {"clics": 0, "aciertos": 0, "fallos": 0})
        reg["fallos"] = 0
        self.sin_confirmar[modo] = 0
        self._persistir()
        log("COOLDOWN", actividad=modo, segundos=int(segundos), razon=razon,
            confirmado=confirmado, tiempo_confirmado=tiempo_confirmado,
            previo_restante_s=(round(previo - ahora) if previo > ahora else None),
            hasta=datetime.datetime.fromtimestamp(hasta).strftime("%H:%M:%S"),
            nota=("segundos del banner mandan" if tiempo_confirmado else
                  "tiempo no confirmado, re-verificable en "
                  f"{int(self._cooldown_espera_s.get(modo, 0))} s"))
        self._marcar_avance(f"cooldown leído/entrado ({modo} {int(segundos)} s)",
                            forzar=True, reiniciar_nivel=True)
        self._siguiente_tras_cooldown(modo, segundos, ahora,
                                          tiempo_confirmado, razon)

    def _cd_visto_en_banner(self, actividad, segundos, ahora=None):
        """El banner nombró una actividad con segundos legibles:
        se muestra su cooldown en la ventana aunque no se la haya
        intentado ni esté marcada (sin bloquearla por esto)."""
        if actividad not in ("darts", "hoops") or not segundos:
            return
        ahora = time.time() if ahora is None else ahora
        self._asegurar_cd()
        self._asegurar_cd()
        otra = "hoops" if actividad == "darts" else "darts"
        otra_hasta = self.cooldown_hasta.get(otra, 0)
        previo = self.cooldown_hasta.get(actividad, 0)
        if (otra_hasta > ahora
                and abs((ahora + segundos) - otra_hasta) <= 6
                and (previo <= ahora
                     or abs(previo - otra_hasta) > 60)):
            log("BANNER_DE_LA_OTRA_IGNORADO", actividad=actividad,
                segundos=int(segundos), otra=otra,
                nota="vence igual que la otra: es su banner, "
                     "no le pongo ese tiempo a esta")
            return
        previo_firme = (actividad in self.cooldown_tiempo_confirmado
                        and actividad not in getattr(self, "_cd_placeholder", set()))
        if previo_firme and previo > ahora and segundos > (previo - ahora) + 30:
            log("BANNER_SALTO_IGNORADO", actividad=actividad,
                segundos=int(segundos),
                restante_previo_s=round(previo - ahora),
                nota="un cooldown no salta hacia arriba sin "
                     "jugar: conservo el tiempo real")
            return
        actual = self._cd_estado.get(actividad) or {}
        if actual.get("tipo") == "cooldown" and actual.get(
                "confirmado") and abs(
                actual.get("hasta", 0) - (ahora + segundos)) <= 5:
            return
        if actividad in self.cooldown_confirmado and previo > ahora:
            return  # ya bloquea con su tiempo: ventana y bloqueo coinciden
        # Visto en banner pero NO bloquea: la ventana lo dice así,
        # no muestra una cuenta firme que el bloqueo no respalda.
        self._cd_estado[actividad] = {
            "tipo": "cooldown", "hasta": ahora + segundos,
            "confirmado": False, "visto_sin_bloquear": True}

    def _banner_confirma(self, act_banner, segundos=None, ahora=None):
        """Un banner solo confirma la actividad recién intentada
        (presión larga en su item, estado aviso, hace <=20 s). El
        banner de dardos que sigue visible al pasar a canastas no
        confirma canastas: hay que presionar el balón y ver respuesta.
        Devuelve la actividad confirmada o None.

        diag-0218: dardos en cooldown real 30 s, se presionó el balón,
        salió el diálogo «Wanna shoot some hoops?» y el banner de
        dardos seguía visible arriba; como el lector no lee el título
        (actividad=None) se lo atribuyó a canastas y entró en «ambas
        en cooldown» con el diálogo en pantalla. Por eso, si ese
        banner ya estaba visible antes de presionar (base) y los
        segundos no subieron, es el banner anterior: no confirma."""
        self._asegurar_cd()
        ahora = time.time() if ahora is None else ahora
        intento = self._ultimo_intento_actividad
        if not intento or self.estado != "aviso":
            return None
        if ahora - self._ultimo_intento_t > 20.0:
            return None
        if act_banner and act_banner != intento:
            return None
        if segundos is not None and segundos <= 0:
            return None
        base = getattr(self, "_banner_base", None)
        if act_banner == intento and base is not None and \
                base.get("actividad") not in (None, intento):
            # El titulo nombra ESTA actividad y la base era
            # de la otra: no es el banner anterior, aunque
            # los segundos coincidan o sean ilegibles.
            return intento
        if base is not None:
            base_seg = base.get("segundos")
            if base_seg is None and segundos is None:
                # diag-0254: banner ilegible que sigue visible tras
                # presionar canastas, sin diálogo ni minijuego (eso
                # se chequea antes que el banner): pasados 4 s no es
                # «el banner anterior», es el juego rechazando esta
                # actividad. Antes se ignoraba y vencía el aviso con
                # AVISO_NO_DETECTADO sin registrar el cooldown.
                if ahora - getattr(self, "estado_desde", ahora) >= 4.0:
                    log("BANNER_BASE_PERSISTENTE", actividad=intento,
                        nota="banner ilegible persistente sin diálogo "
                             "ni minijuego: rechazo de esta actividad, "
                             "cooldown ilegible con espera corta")
                    return intento
                return None
            if base_seg is not None and segundos is None:
                return None  # ilegible: podría ser el banner anterior
            if (base_seg is not None and segundos is not None
                    and segundos <= base_seg + 2):
                return None
        return intento

    def _cuenta_anterior_cd(self, modo, ahora=None):
        """Cuenta firme ya aceptada de `modo` que sigue vigente:
        (hasta, restante_s, fuente) o None."""
        ahora = time.time() if ahora is None else ahora
        self._asegurar_cd()
        aceptada = (getattr(self, "_banner_aceptada", {})
                    or {}).get(modo)
        if aceptada:
            restante = float(aceptada["segundos"]) - (
                ahora - float(aceptada["t"]))
            if restante > 0:
                return (ahora + restante, restante,
                        "lectura_aceptada_anterior")
        hasta = self.cooldown_hasta.get(modo, 0)
        if (hasta > ahora
                and modo in self.cooldown_tiempo_confirmado
                and modo not in self._cd_placeholder):
            return hasta, hasta - ahora, "cooldown_confirmado"
        return None

    def _mantener_cuenta_y_releer(self, modo, motivo, ahora=None,
                                  evidencia=None):
        """Lectura inconsistente/ilegible con cuenta anterior
        firme: NO placeholder de 20 s que al vencer reintente el
        item en cooldown real (loop diag-63da). Se mantiene la
        cuenta anterior y se re-lee el banner en ~20 s sin salir
        de cooldown/minería. True si había cuenta que mantener."""
        ahora = time.time() if ahora is None else ahora
        cuenta = self._cuenta_anterior_cd(modo, ahora)
        if not cuenta:
            return False
        hasta, restante, fuente = cuenta
        self.cooldown_hasta[modo] = hasta
        self.cooldown_confirmado.add(modo)
        self.cooldown_tiempo_confirmado.add(modo)
        self._cd_placeholder.discard(modo)
        self._cd_estado[modo] = {"tipo": "cooldown",
                                 "hasta": hasta,
                                 "confirmado": True}
        if not hasattr(self, "_cd_relectura_en"):
            self._cd_relectura_en = {}
        self._cd_relectura_en[modo] = ahora + 20.0
        if hasattr(self, "_cd_relectura_veces"):
            self._cd_relectura_veces[modo] = 0
        log("COOLDOWN_CUENTA_MANTENIDA", actividad=modo,
            motivo=motivo, restante_s=round(restante),
            fuente=fuente, relectura_en_s=20,
            nota="lectura inconsistente/ilegible: mantengo la "
                 "cuenta anterior y re-leo el banner en 20 s "
                 "sin salir de cooldown/minería; nada de "
                 "placeholder que reintente el item")
        self._recop_registrar("cooldown_cuenta_mantenida", {
            "actividad": modo, "motivo": motivo,
            "restante_s": round(restante), "fuente": fuente,
            "evidencia": evidencia or {}})
        self._recop_congelar("cooldown_dudoso", {
            "actividad": modo, "motivo": motivo,
            "restante_s": round(restante)},
            min_intervalo_s=30.0)
        self._persistir()
        return True

    def _registrar_banner_cooldown(self, modo, segundos, ahora=None):
        """Registra el cooldown que el banner acaba de confirmar para
        `modo` (la actividad recién intentada). Segundos legibles
        mandan. Ilegibles: espera corta y reintento, sin inventar
        500+ s; el conservador de 600 s solo si el banner persiste
        ilegible tras varios reintentos cortos, y queda anotado."""
        self._asegurar_cd()
        ahora = time.time() if ahora is None else ahora
        if segundos:
            self._banner_ilegible_veces[modo] = 0
            if hasattr(self, "_banner_ilegible_ultimo_t"):
                self._banner_ilegible_ultimo_t.pop(modo, None)
            self._entrar_cooldown(modo, segundos, "banner leído",
                                  confirmado=True, tiempo_confirmado=True,
                                  ahora=ahora)
            return
        # diag-33: el mismo banner visible se conto 73 veces
        # (cada relectura = «reintento») y escalo 20 s -> 600 s
        # en 0.38 s, rearmando 600 en cada mirada. Un reintento
        # solo cuenta si paso la espera corta desde el anterior;
        # si no, es la misma mirada y no cambia nada.
        if not hasattr(self, "_banner_ilegible_ultimo_t"):
            self._banner_ilegible_ultimo_t = {}
        ultimo_ileg = self._banner_ilegible_ultimo_t.get(modo, 0)
        if ultimo_ileg and ahora - ultimo_ileg > 900.0:
            # Episodio de hace >15 min (pausa/otra partida):
            # no heredar veces y saltar al conservador.
            self._banner_ilegible_veces[modo] = 0
            ultimo_ileg = 0
        if ahora - ultimo_ileg < COOLDOWN_ESPERA_CORTA_S:
            log("BANNER_ILEGIBLE_MISMA_MIRADA", actividad=modo,
                veces=self._banner_ilegible_veces.get(modo, 0),
                nota="mismo banner sin esperar la espera corta: "
                     "no cuenta reintento ni rearma cooldown")
            return
        self._banner_ilegible_ultimo_t[modo] = ahora
        veces = self._banner_ilegible_veces.get(modo, 0) + 1
        self._banner_ilegible_veces[modo] = veces
        if self._mantener_cuenta_y_releer(
                modo, "banner ilegible vez %d" % veces, ahora):
            cuenta = self._cuenta_anterior_cd(modo, ahora)
            self._siguiente_tras_cooldown(
                modo, cuenta[1] if cuenta else 0, ahora, True,
                "banner ilegible, cuenta anterior mantenida")
            return
        # Captura del banner ilegible (ventana completa, se lee
        # el banner arriba a la derecha): la primera vez y cuando
        # ya persiste tras los reintentos cortos.
        if veces == 1 or veces == COOLDOWN_REINTENTOS_CORTOS + 1:
            self._captura_fallo(
                "cooldown-ilegible-" + modo, modo,
                motivo="banner de cooldown sin segundos legibles "
                       "(vez %d)" % veces)
        if veces <= COOLDOWN_REINTENTOS_CORTOS:
            log("BANNER_ILEGIBLE_ESPERA_CORTA", actividad=modo,
                veces=veces, espera_s=int(COOLDOWN_ESPERA_CORTA_S),
                nota="no pude leer los segundos: espera corta y "
                     "reintento, el banner real manda")
            self._entrar_cooldown(
                modo, COOLDOWN_ESPERA_CORTA_S,
                "banner sin número legible, espera corta de re-verificación",
                confirmado=True, tiempo_confirmado=False, ahora=ahora)
        else:
            log("BANNER_ILEGIBLE_CONSERVADOR", actividad=modo,
                veces=veces, espera_s=int(COOLDOWN_CONSERVADOR_S),
                nota="banner ilegible tras varios reintentos cortos: "
                     "conservador anotado, re-verificable")
            self._entrar_cooldown(
                modo, COOLDOWN_CONSERVADOR_S,
                "banner sin número legible tras reintentos cortos, "
                "temporizador conservador",
                confirmado=True, tiempo_confirmado=False, ahora=ahora)

    def _limpiar_cooldowns_vencidos(self, ahora=None):
        """Quita cooldowns vencidos. Un placeholder (espera corta
        sin leer) al vencer NO marca «listo» ni cuenta como
        vencido: queda «sin leer» para re-verificar de verdad."""
        self._asegurar_cd()
        ahora = time.time() if ahora is None else ahora
        vencidos = [k for k, v in list(self.cooldown_hasta.items())
                    if v <= ahora]
        # Placeholder vencido pero con cuenta anterior firme
        # vigente: se convierte a esa cuenta, nunca vence a
        # reintentar el item en cooldown real (diag-63da).
        for k in list(vencidos):
            if k in self._cd_placeholder and \
                    self._mantener_cuenta_y_releer(
                        k, "placeholder vencido con cuenta "
                           "anterior vigente", ahora):
                vencidos.remove(k)
        reales = []
        for k in vencidos:
            es_placeholder = k in self._cd_placeholder
            self._cd_estado[k] = ({"tipo": "sin_leer"} if es_placeholder
                                  else {"tipo": "listo"})
            del self.cooldown_hasta[k]
            self.cooldown_confirmado.discard(k)
            self.cooldown_tiempo_confirmado.discard(k)
            self._cd_placeholder.discard(k)
            self._cooldown_registrado_en.pop(k, None)
            self._cooldown_espera_s.pop(k, None)
            if hasattr(self, "_banner_ilegible_veces"):
                pass  # el episodio ilegible sigue hasta leer/jugar
            if not es_placeholder:
                reales.append(k)
            else:
                log("COOLDOWN_PLACEHOLDER_VENCIDO", actividad=k,
                    nota="espera corta sin leer vencida: no marco "
                         "listo, re-verifico con el banner real")
        if vencidos:
            self._persistir()
        if reales:
            log("COOLDOWN_VENCIDO_LIMPIADO", actividades=reales)
        return reales

    def _releer_banner_programado(self, ahora=None):
        """Re-lectura de banner tras una lectura inconsistente/
        ilegible, sin salir de cooldown/minería. diag-63240a1a:
        11 relecturas, todas None (minando no hay banner en
        pantalla) y 8 en pares el mismo segundo, una por
        actividad, detectando dos veces el mismo frame. Ahora:
        una sola deteccion por pasada para todas las vencidas,
        la lectura manda para la actividad que nombre el
        banner (no solo la que tocaba), y si no hay banner la
        espera crece 40/80/120 s en vez de re-mirar cada 20 s
        la misma pantalla de mineria (CPU 87% de un nucleo,
        fps 4.9 en el diag). La cuenta local sigue mandando
        hasta vencer; ahi el item y el banner real deciden."""
        ahora = time.time() if ahora is None else ahora
        pendientes = getattr(self, "_cd_relectura_en", {}) or {}
        vencidas = [m for m, cuando in list(pendientes.items())
                    if ahora >= cuando]
        if not vencidas:
            return
        frame = getattr(self, "_last_full", None)
        if frame is None:
            for modo in vencidas:
                pendientes[modo] = ahora + 5.0
            return
        for modo in vencidas:
            pendientes.pop(modo, None)
        t0 = time.perf_counter()
        resultado = self._detectar_banner(frame)
        self._recop_fase("cooldown_relectura", t0)
        segundos, actividad = (resultado if resultado
                               else (None, None))
        if not hasattr(self, "_cd_relectura_veces"):
            self._cd_relectura_veces = {}
        for modo in vencidas:
            self._recop_registrar("cooldown_relectura", {
                "actividad": modo, "segundos_leidos": segundos,
                "actividad_banner": actividad,
                "estado": getattr(self, "estado", None)})
            log("COOLDOWN_RELECTURA", actividad=modo,
                segundos_leidos=segundos,
                actividad_banner=actividad,
                nota="re-lectura sin salir de cooldown/minería")
        if segundos and actividad in ("darts", "hoops"):
            self._cd_relectura_veces[actividad] = 0
            self._entrar_cooldown(
                actividad, segundos,
                "banner re-leído consistente",
                confirmado=True, tiempo_confirmado=True,
                ahora=ahora)
            vencidas = [m for m in vencidas if m != actividad]
        for modo in vencidas:
            if self._cuenta_anterior_cd(modo, ahora):
                veces = self._cd_relectura_veces.get(modo, 0) + 1
                self._cd_relectura_veces[modo] = veces
                pendientes[modo] = ahora + min(
                    120.0, 20.0 * (2 ** veces))

    def _paso_cooldown(self, ahora=None):
        """Un paso de la espera de cooldown (el bucle duerme 0.5 s entre
        pasos: cuenta regresiva visible y latido fresco). Solo se espera
        aquí si AMBAS actividades están confirmadas en cooldown; la
        espera es hasta que venza la primera. Al vencer (o si una no
        está confirmada) pasa a buscando_item a intentarla. Salvaguarda:
        si la cuenta no baja en 10 s o la espera pasa de lo anunciado
        + 15 s, sale a re-detectar; si se repite, diagnóstico loop."""
        ahora = time.time() if ahora is None else ahora
        # diag-c3b343f6: F9 con una pasada en vuelo y la
        # salvaguarda resucitaba pausa->aprendiendo sin F8.
        if self.estado == "pausa" or not getattr(
                self, "running", True):
            return True
        self._watchdog_beat = ahora
        self._releer_banner_programado(ahora)
        if self.estado == "pausa" or not getattr(
                self, "running", True):
            return True
        self._limpiar_cooldowns_vencidos(ahora)
        disp = self._actividad_disponible(ahora)
        if disp:
            self.actividad = disp
            self._cooldown_ultima_falta = None
            # diag-1afa5b02: las salidas de salvaguarda se
            # acumulaban toda la sesion; tras jugar una partida
            # completa, la segunda salida paraba la corrida en
            # cooldown legitimo. Avance real = contador a cero.
            self._cooldown_salidas = 0
            self._cooldown_extensiones = 0
            self._cooldown_vence_base = None
            self._cooldown_desde = 0.0
            self._set_estado(
                "buscando_item",
                "re-verifico cooldown de tiempo no confirmado"
                if self.cooldown_hasta.get(disp, 0) > ahora
                else "venció un cooldown")
            return True
        # Ambas confirmadas: esperar a la primera en vencer. Si alguna
        # tiene tiempo no confirmado y ya pasó el margen, _actividad_
        # disponible la habría devuelto para re-verificarla.
        if not self._actividades_permitidas():
            # Solo minar: no hay cooldown que esperar, mino continuo.
            self._watchdog_beat = ahora
            self._set_status("Solo minar: mino continuo con Ctrl "
                             "derecho y recojo minerales.")
            return False
        futuros = [(m, self._bloqueo_hasta(m))
                   for m in self._actividades_permitidas()
                   if self._bloqueada(m, ahora)]
        if not futuros:
            if self._debe_minar(ahora) and \
                    self._actividad_disponible(ahora) is None:
                # Juegos con sus 3 min completos: mino a juntar
                # los de mineria sin seguir recopilando juegos.
                self._set_status(
                    "Dardos y canastas ya completaron sus datos: "
                    "mino a juntar los de mineria.")
                return False
            self._set_estado("buscando_item", "sin cooldown confirmado vigente")
            return True
        modo_primero, vence = min(futuros, key=lambda par: par[1])
        falta = vence - ahora
        if not self._cooldown_desde or (
                self._cooldown_falta_inicial <= 0 and falta > 0):
            # Base invalida (falta_inicial=0 con espera real):
            # rearmar, nunca contar salida de salvaguarda.
            self._cooldown_desde = ahora
            self._cooldown_falta_inicial = falta
            self._cooldown_ultimo_baja_t = ahora
        falta_previa = self._cooldown_ultima_falta
        if (falta_previa is None
                or falta < falta_previa - 0.4):
            self._cooldown_ultimo_baja_t = ahora
        self._cooldown_ultima_falta = falta
        nombre = NOMBRES_ACTIVIDAD.get(modo_primero, modo_primero)
        minando = self._hacer()["minar"]
        if modo_primero in self.cooldown_tiempo_confirmado:
            self._set_status(
                f"{nombre.capitalize()} en cooldown, "
                + (f"mino ~{max(0, int(falta))} s hasta que venza…"
                   if minando else
                   f"espero ~{max(0, int(falta))} s sin minar…"))
        else:
            self._set_status(
                f"No pude leer cuánto falta de {nombre}, "
                + ("mino y " if minando else "espero y ")
                + f"reintento en {max(0, int(falta))} s…")
        sin_bajar = ahora - self._cooldown_ultimo_baja_t
        excedido = ahora - self._cooldown_desde - self._cooldown_falta_inicial
        # diag-1afa5b02: al entrar a cooldown la falta inicial
        # podia ser un placeholder de 20 s y la lectura real
        # (dardos 73 s, canastas 879 s) la extendia; eso no es
        # rearme falso. Si el vencimiento minimo cambio, se
        # rearma la base (max 2 extensiones por episodio; la
        # tercera ya cuenta como salida de salvaguarda).
        vence_base = getattr(self, "_cooldown_vence_base", None)
        if vence_base is None:
            self._cooldown_vence_base = vence
        elif abs(vence - vence_base) > 2.0 and (
                falta_previa is not None
                and falta > falta_previa + 2.0):
            # Sin salto de falta en un paso es rearme que
            # se arrastra (cuenta clavada): no resetea la
            # salvaguarda (prueba_cooldown). El salto
            # placeholder 20 -> 73/879 si es extension.
            ext = getattr(self, "_cooldown_extensiones", 0) + 1
            self._cooldown_extensiones = ext
            self._cooldown_vence_base = vence
            if ext <= 2:
                log("COOLDOWN_BASE_REARMADA", falta_s=round(falta, 1),
                    extensiones=ext, actividad=modo_primero,
                    nota="vencimiento minimo nuevo por lectura/"
                         "partida terminada: rearmo la base, no "
                         "es loop")
                self._cooldown_desde = ahora
                self._cooldown_falta_inicial = falta
                self._cooldown_ultimo_baja_t = ahora
                excedido = 0.0
                sin_bajar = 0.0
        if sin_bajar >= 10.0 or excedido > 15.0:
            self._cooldown_salidas += 1
            log("COOLDOWN_SALVAGUARDA", falta_s=round(falta, 1),
                sin_bajar_s=round(sin_bajar, 1),
                excedido_s=round(excedido, 1),
                salidas=self._cooldown_salidas,
                cooldown_hasta=dict(self.cooldown_hasta),
                nota="la cuenta no baja o se rearmó: salgo a re-detectar estado")
            self._cooldown_desde = 0.0
            self._cooldown_ultima_falta = None
            self._cooldown_vence_base = None
            self._cooldown_extensiones = 0
            if self._cooldown_salidas >= 2:
                self._detener_por_loop(
                    {"tipo_deteccion": "cooldown_rearmado",
                     "secuencia": ["cooldown", "aprendiendo"],
                     "repeticiones": self._cooldown_salidas,
                     "desde": ahora - sin_bajar, "hasta": ahora}, ahora)
                return True
            self._learn = {"modo": None, "buenos": 0, "muestras": []}
            self._set_estado("aprendiendo",
                             "salvaguarda cooldown: re-detecto estado completo")
            return True
        return False


    # ---------- minería mientras ambas en cooldown ----------
    def _asegurar_mineria(self):
        """Atributos de minería/OCR con valores por defecto (las
        pruebas construyen App parcial sin __init__)."""
        defectos = {
            "_mineria_activa": False, "_mineria_desde": 0.0,
            "_ctrl_intervalo": MINERIA_CTRL_INTERVALO_S,
            "_ctrl_proximo": 0.0, "_ctrl_pulsaciones": 0,
            "_ctrl_abajo": False, "_mineria_clics": 0,
            "_mineria_detectados": 0, "_mineria_ultimo_scan": 0.0,
            "_mineria_sin_mineral_desde": 0.0, "_mineria_mejor_conf": 0.0,
            "_mineria_pausa_hasta": 0.0, "_mineria_mouse_esperado": None,
            "_mineria_prev_frame": None, "_mineria_sin_respuesta": 0,
            "_mineria_inv_intentos": 0, "_mineria_inv_abierto": None,
            "_mineria_clics_spot": {}, "_mineria_diag_sin_mineral": False,
            "_mineria_vistos": 0, "_mineria_recogidos": 0,
            "_mineria_no_recogidos": 0, "_mineria_pendiente": None,
            "_mineria_sitio_pausa": {}, "_mineria_ultimos_drops": [],
            "_mineria_diag_no_recogido": False,
            "_mineria_ultimo_log_sin": 0.0, "_mineria_sin_foco_log_t": 0.0,
            "_teclado": None, "_mineral_tpls": {},
            "_ocr_windows_estado": {}, "_ocr_windows_ultimo": 0.0,
            "_ocr_windows_avisado": False, "_cd_ultimo_frame": 0.0,
            "_cd_ultimo_check_full": 0.0,
            "_ctrl_intervalo_base": MINERIA_CTRL_INTERVALO_S,
            "_cal": None, "_cal_prev_zona": None,
            "_mineria_recogida_proxima": 0.0,
            "_mineria_recogida_espera_log_t": 0.0,
            "_mineria_sitios_no_recogidos": set(),
            "_mineria_recogida_pausa_hasta": 0.0,
            "_contexto_clave_actual": None,
            "_recurso_actual": None, "_ultima_huella": None,
            "_contexto_candidato": None,
            "_clics_spot_contextos": {},
            "_contexto_ultimo_check": 0.0,
        }
        for k, v in defectos.items():
            if not hasattr(self, k):
                setattr(self, k, v)

    def _soltar_ctrl(self):
        if not getattr(self, "_ctrl_abajo", False):
            return True
        for _intento in range(3):
            try:
                from pynput.keyboard import Controller, Key
                Controller().release(Key.ctrl_r)
                self._ctrl_abajo = False
                log("CTRL_SOLTADO", nota="Ctrl derecho soltado")
                return True
            except Exception:
                time.sleep(0.05)
        # Sigue abajo: flag encendido para reintentar en el
        # proximo paso/parada, no darlo por soltado.
        log("CTRL_NO_SOLTADO",
            nota="release de Ctrl derecho fallo 3 veces: "
                 "reintento al parar/minar, no lo doy por suelto")
        return False

    def _ventana_enfocada(self):
        """True si la ventana del juego tiene el foco (para que el
        Ctrl derecho no vaya a otra app). Fuera de Windows, True."""
        if os.name != "nt":
            return True
        hwnd = getattr(self, "_ventana_hwnd", None)
        if not hwnd:
            return False
        try:
            u32, _k = _win32()
            if not u32.IsWindow(hwnd):
                self._ventana_hwnd = None
                return False
            return u32.GetForegroundWindow() == hwnd
        except Exception:
            return False

    def _presionar_ctrl_derecho(self, ahora):
        """Pulsación corta de Ctrl derecho. Suelta siempre."""
        if self._enviando():
            return False
        self._asegurar_mineria()
        if self._es_prueba():
            self._ctrl_pulsaciones += 1
            log("MINERIA_CTRL_PRUEBA", intervalo_s=round(self._ctrl_intervalo, 2),
                pulsaciones=self._ctrl_pulsaciones,
                nota="modo prueba: no presiono")
            return True
        if getattr(self, "_admin_bloqueo_clics", False):
            return False
        if not self._ventana_enfocada():
            if ahora - getattr(self, "_mineria_frente_intento_t", 0) > 15:
                self._mineria_frente_intento_t = ahora
                self._activar_ventana_juego()
            if not self._ventana_enfocada() and ahora - self._mineria_sin_foco_log_t > 10:
                self._mineria_sin_foco_log_t = ahora
                log("MINERIA_SIN_FOCO",
                    nota="la ventana del juego no tiene el foco: no "
                         "presiono Ctrl para no mandarlo a otra app")
            return False
        try:
            from pynput.keyboard import Controller, Key
            tecla = getattr(Key, "ctrl_r", None)
            if tecla is None:
                log("MINERIA_CTRL_NO_DISPONIBLE",
                    nota="pynput sin Key.ctrl_r en esta plataforma")
                return False
            if self._teclado is None:
                self._teclado = Controller()
            try:
                self._teclado.press(tecla)
                self._ctrl_abajo = True
                time.sleep(0.05)
            finally:
                try:
                    self._teclado.release(tecla)
                    self._ctrl_abajo = False
                except Exception:
                    self._ctrl_abajo = True
                    self._soltar_ctrl()
            self._ctrl_pulsaciones += 1
            return True
        except Exception:
            self._soltar_ctrl()
            log_error("presionar Ctrl derecho")
            return False

    def _plantilla_mineral(self, tipo):
        """Plantilla de bordes del drop real, enmascarada al icono."""
        self._asegurar_mineria()
        if tipo not in self._mineral_tpls:
            ruta = os.path.join(BASE, "plantillas", f"mineral-{tipo}.png")
            img = cv2.imread(ruta, cv2.IMREAD_UNCHANGED)
            if img is None or img.shape[2] < 4:
                log("PLANTILLA_FALTA", nombre=f"mineral-{tipo}", ruta=ruta)
                self._mineral_tpls[tipo] = None
            else:
                rgba = cv2.cvtColor(img, cv2.COLOR_BGRA2RGBA)
                gris = cv2.cvtColor(rgba[:, :, :3], cv2.COLOR_RGB2GRAY)
                bordes = cv2.Canny(gris, 60, 160)
                mascara = cv2.dilate(rgba[:, :, 3],
                                     np.ones((3, 3), np.uint8))
                self._mineral_tpls[tipo] = np.where(
                    mascara > 0, bordes, 0).astype(np.uint8)
        return self._mineral_tpls[tipo]

    def _drop_descarte(self,cx,cy,w,h,motivo,valor=None):
        d=getattr(self,'_drops_descartes',None)
        if d is None: d=self._drops_descartes=[]
        if len(d)<40: d.append({'pos':[round(cx),round(cy)],'tam':[int(w),int(h)],'motivo':motivo,'valor':round(float(valor),3) if valor is not None else None})

    def _drops_temporales(self,norm,existentes):
        # Descubrimiento sin plantilla: objeto NUEVO vs fondo de
        # la escena que persiste; rompe la dependencia circular.
        Hn,Wn=norm.shape[:2]
        base=getattr(self,'_drop_fondo',None)
        ctx=getattr(self,'_contexto_clave_actual',None)
        if base is None or base.shape!=norm.shape or getattr(self,'_drop_fondo_ctx',None)!=ctx or getattr(self,'_mineria_inv_abierto',False):
            self._drop_fondo=norm.copy();self._drop_fondo_ctx=ctx;self._drop_fondo_huella=_huella_escena(norm);self._drop_fondo_t=time.time();return []
        _h=_huella_escena(norm);_hb=getattr(self,'_drop_fondo_huella',None)
        if _h and _hb and sum(abs(a-b) for a,b in zip(_h,_hb))/len(_h)>0.45:
            self._drop_fondo=norm.copy();self._drop_fondo_huella=_h;self._drop_fondo_t=time.time();self._temporal_spots={};return []
        dif=cv2.absdiff(norm,base).max(axis=2)
        if float((dif>35).mean())>0.18:
            self._drop_fondo=norm.copy();self._drop_fondo_t=time.time();return []
        if time.time()-getattr(self,'_drop_fondo_t',0)>45:
            self._drop_fondo=norm.copy();self._drop_fondo_t=time.time();return []
        masc=(dif>35).astype('uint8')
        masc[:int(Hn*0.42),:]=0;masc[int(Hn*0.86):,:]=0
        n,lab,stats,cents=cv2.connectedComponentsWithStats(masc,8)
        out=[];_vistos=set()
        for i in range(1,n):
            x,y,w,h,a=(int(v) for v in stats[i]);cx,cy=x+w/2,y+h/2
            if cy>Hn*0.84 or not(10<=w<=90 and 10<=h<=42 and a>=60): continue
            if a/(w*h)<0.35: continue
            if _motivo_zona_prohibida_mineria(cx,cy,Wn,Hn,inv_abierto=bool(self._mineria_inv_abierto),panel_chat=getattr(self,'_mineria_panel_chat',False)): continue
            if any(abs(d['x']-cx)<16 and abs(d['y']-cy)<16 for d in existentes): continue
            sub=norm[y:y+h,x:x+w].astype(int);m=lab[y:y+h,x:x+w]==i
            if m.sum()<40: continue
            if float((sub.max(axis=2)<45).mean())<0.08: continue
            media=sub[m].mean(axis=0)
            if media.max()<60: continue
            br=float((sub[m].max(axis=1)>150).mean())
            spot=(round(cx/18),round(cy/18));_vistos.add(spot);prev=getattr(self,'_temporal_spots',{}) or {}
            veces=prev.get(spot,0)+1;self._temporal_spots={**prev,spot:veces}
            if veces<2: continue
            out.append({'x':cx,'y':cy,'confianza':round(min(.95,.55+a/(w*h)*.4),3),'tipo':'log' if media[0]-media[2]>25 and media[0]<180 else 'desconocido','fuente':'temporal_nuevo','descriptor':_descriptor_drop(media,w,h,br),'solapados':1})
        self._temporal_spots={k:v for k,v in (getattr(self,'_temporal_spots',{}) or {}).items() if k in _vistos}
        return out

    def _detectar_minerales(self, frame):
        """TODOS los drops de mineral en el suelo, en píxeles de la
        ventana. Principal: contorno negro del icono (17-28 px de
        alto) con interior brillante, cualquier color de mineral;
        drops solapados con el contorno fundido se separan por
        ancho (~16 px por drop). Validado en 95 capturas únicas de
        diagnósticos: solo detectó drops reales (oro diag-0323,
        gris diag-0254/0144), sin falsos en minijuegos/HUD/texto.
        Respaldo si el contorno no ve nada: plantilla de bordes
        oro/gris con el clic desplazado al centro real del icono
        (la plantilla incluye la pila y su centro cae arriba)."""
        self._asegurar_mineria()
        H, W = frame.shape[:2]
        if W != 960:
            interp = cv2.INTER_AREA if W > 960 else cv2.INTER_LINEAR
            norm = cv2.resize(frame, (960, max(2, int(960 * H / W))),
                              interpolation=interp)
        else:
            norm = frame
        Hn, Wn = norm.shape[:2]
        esc_x, esc_y = W / Wn, H / Hn
        drops = []
        negro = (norm.max(axis=2) < 45).astype(np.uint8)
        n, _lab, stats, _cents = cv2.connectedComponentsWithStats(
            negro, 8)
        for i in range(1, n):
            x, y, w, h, a = (int(v) for v in stats[i])
            if _motivo_zona_prohibida_mineria(
                    x + w / 2, y + h / 2, Wn, Hn,
                    inv_abierto=bool(self._mineria_inv_abierto),
                    panel_chat=getattr(
                        self, "_mineria_panel_chat", False)):
                continue  # chat/avisos/portal/HUD/inventario
            if y+h/2>Hn*0.68 and (x+w/2<Wn*0.20 or x+w/2>Wn*0.80):
                self._drop_descarte(x+w/2,y+h/2,w,h,'barra_inferior_ui',(y+h/2)/Hn);continue
            if y+h/2 < Hn*0.40:
                self._drop_descarte(x+w/2,y+h/2,w,h,'fuera_suelo_ui',(y+h/2)/Hn);continue
            if not (14 <= h <= 34 and 12 <= w <= 80 and a >= 40):
                continue
            if a / (w * h) > 0.28:
                continue            # contorno fino, no mancha
            sub = norm[y:y + h, x:x + w].astype(int)
            interior = sub[negro[y:y + h, x:x + w] == 0]
            if len(interior) < 30:
                continue
            brillante = float((interior.max(axis=1) > 150).mean())
            media = interior.mean(axis=0)
            # diag-ef751304: tronco marron oscuro, interior poco
            # brillante; el umbral de mineral (0.70) lo descartaba
            _marron = media[0] - media[2] > 25 and 60 < media[0] < 200 and w>=24 and w/max(1,h)>=1.3
            if brillante < (0.0 if _marron else 0.70):
                self._drop_descarte(x+w/2,y+h/2,w,h,'brillo_interior',brillante)
                continue
            if _familia_recurso(getattr(
                    self, "_recurso_actual", None)) == "talar":
                tipo = "log"
            elif _marron and media[0] < 170:
                tipo = "log"
            elif media[0] - media[2] > 60 and media[0] > 140:
                tipo = "oro"
            elif media.max() - media.min() < 45:
                tipo = "gris"
            else:
                tipo = "otro"
            k = max(1, round(w / (34 if tipo=='log' else 16)))
            for j in range(k):
                drops.append({
                    "x": (x + w * (j + 0.5) / k) * esc_x,
                    "y": (y + h / 2) * esc_y,
                    "confianza": round(max(brillante,0.65 if _marron else 0),3), "tipo": tipo,
                    "fuente": "contorno",
                    "descriptor": _descriptor_drop(
                        media, w / k, h, brillante),
                    "solapados": k})
        # Recurso desconocido (otra forma/tamano/color): contorno
        # relajado solo se promueve si su apariencia coincide con
        # una aprendida de drops verificados, o si el mismo
        # candidato estable aparece 3 escaneos seguidos en el
        # mismo sitio (un brillo de fondo no se queda quieto asi
        # junto al nodo). Sin promover: queda evidencia en el
        # diagnostico, no se clica a ciegas.
        perfil = self._perfil_actual()
        aprendidas = [a for a in ((perfil or {}).get('apariencias') or []) if a.get('fuente') in ('contorno','temporal_nuevo','apariencia_aprendida')]
        estables = getattr(self, "_drops_candidatos", None)
        if estables is None:
            estables = self._drops_candidatos = {}
        vistos_ahora = set()
        for i in range(1, n):
            x, y, w, h, a = (int(v) for v in stats[i])
            if not (12 <= h <= 36 and 10 <= w <= 90 and a >= 30):
                continue
            if a / (w * h) > 0.35:
                continue
            cx, cy = x + w / 2, y + h / 2
            if _motivo_zona_prohibida_mineria(
                    cx, cy, Wn, Hn,
                    inv_abierto=bool(self._mineria_inv_abierto),
                    panel_chat=getattr(
                        self, "_mineria_panel_chat", False)):
                continue
            if any(abs(d["x"] / esc_x - cx) < 14
                   and abs(d["y"] / esc_y - cy) < 14
                   for d in drops):
                continue
            sub = norm[y:y + h, x:x + w].astype(int)
            interior = sub[negro[y:y + h, x:x + w] == 0]
            if len(interior) < 25:
                continue
            brillante = float((interior.max(axis=1) > 150).mean())
            if cy < Hn*0.42:
                self._drop_descarte(cx,cy,w,h,'desconocido_fuera_suelo_ui',cy/Hn);continue
            if brillante < 0.18:
                self._drop_descarte(cx,cy,w,h,'brillo_desconocido',brillante);continue
            desc = _descriptor_drop(interior.mean(axis=0), w, h,
                                    brillante)
            conocida = any(
                (_d := _distancia_descriptor(
                    desc, ap.get("descriptor"))) is not None
                and _d <= 0.12 for ap in aprendidas)
            spot = (round(cx / 18), round(cy / 18))
            vistos_ahora.add(spot)
            veces = estables.get(spot, {}).get("veces", 0) + 1 \
                if spot in estables else 1
            estables[spot] = {"veces": veces,
                              "descriptor": desc,
                              "pos": [round(cx), round(cy)]}
            if conocida:
                drops.append({
                    "x": cx * esc_x, "y": cy * esc_y,
                    "confianza": round(brillante, 3),
                    "tipo": "desconocido",
                    "fuente": ("apariencia_aprendida" if conocida
                               else "candidato_estable"),
                    "descriptor": desc, "solapados": 1})
        for spot in list(estables):
            if spot not in vistos_ahora:
                del estables[spot]
        self._drops_candidatos_diag = [
            {"pos": v["pos"], "veces": v["veces"],
             "descriptor": v["descriptor"]}
            for v in list(estables.values())[:12]]
        for _td in self._drops_temporales(norm,drops):
            _td['x']*=(W/Wn);_td['y']*=(H/Hn);drops.append(_td)
        if drops:
            self._mineria_mejor_conf = max(d["confianza"]
                                           for d in drops)
            return sorted(drops, key=lambda d: (d["y"], d["x"]))
        # respaldo: plantillas oro/gris (un drop, el más confiable)
        # Throttle: 2 matchTemplate de pantalla completa por scan
        # (1.2 s) sin drops es CPU tirada; cada 4 s basta.
        _ahora_tpl = time.time()
        if _ahora_tpl - getattr(
                self, "_mineria_tpl_ultimo", 0.0) < 4.0:
            return []
        self._mineria_tpl_ultimo = _ahora_tpl
        bordes = cv2.Canny(cv2.cvtColor(norm, cv2.COLOR_RGB2GRAY),
                           60, 160)
        mejor = None
        for tipo in ("oro", "gris"):
            tpl = self._plantilla_mineral(tipo)
            if tpl is None:
                continue
            r = cv2.matchTemplate(bordes, tpl, cv2.TM_CCOEFF_NORMED)
            r[:int(Hn * 0.06), :] = -1
            r[int(Hn * 0.86):, :] = -1
            r[:, :44] = -1          # icono chat/portal izquierdo
            r[:, int(Wn) - 24:] = -1  # portal derecho
            if getattr(self, "_mineria_panel_chat", False):
                r[int(Hn * 0.20):int(Hn * 0.50), :350] = -1
            if self._mineria_inv_abierto:
                r[:, int(Wn * 0.55):] = -1
            _, mx, _, loc = cv2.minMaxLoc(r)
            if mejor is None or mx > mejor[0]:
                mejor = (float(mx), loc, tipo, tpl.shape)
        if mejor is None:
            self._mineria_mejor_conf = 0.0
            return []
        conf, (x, y), tipo, (th, tw) = mejor
        self._mineria_mejor_conf = round(conf, 3)
        if conf < MINERAL_UMBRAL:
            return []
        ox, oy = MINERIA_PLANTILLA_OFFSET.get(tipo, (0, 0))
        return [{"x": (x + tw / 2 + ox) * esc_x,
                 "y": (y + th / 2 + oy) * esc_y,
                 "confianza": round(conf, 3), "tipo": tipo,
                 "fuente": "plantilla"}]

    def _detectar_mineral(self, frame):
        """Un drop (el primero) o None; compatibilidad."""
        drops = self._detectar_minerales(frame)
        return drops[0] if drops else None

    def _mineria_cerrar_inventario(self, frame, ahora):
        """Cerrar inventario con ITEMS (toggle) verificando: tras
        clicar se espera antes de re-clicar para no reabrirlo."""
        if ahora < getattr(self, "_mineria_inv_espera_hasta", 0):
            return
        if self._mineria_inv_abierto is False:
            return
        if self._mineria_inv_intentos >= 2:
            return
        self._mineria_panel_chat = _panel_chat_juego_abierto(frame)
        if self._mineria_panel_chat and ahora - getattr(
                self, "_mineria_panel_chat_log_t", 0.0) > 60:
            self._mineria_panel_chat_log_t = ahora
            log("MINERIA_PANEL_CHAT_ABIERTO",
                nota="panel de chat del juego abierto: no clico "
                     "drops bajo el ni el icono de chat; no lo "
                     "cierro clicando el icono (puede enfocar "
                     "el input), Jose lo cierra si quiere")
        hallado = (self._buscar_plantilla(frame, "balon")
                   or self._buscar_plantilla(frame, "dardos"))
        if not hallado:
            if self._mineria_inv_abierto:
                log("MINERIA_INVENTARIO_CERRADO",
                    nota="ya no se ven los items: inventario cerrado")
            self._mineria_inv_abierto = False
            return
        self._mineria_inv_abierto = True
        items = self._buscar_items(frame)
        if not items:
            log("MINERIA_INVENTARIO_ABIERTO",
                nota="no localicé ITEMS para cerrarlo: evito la zona "
                     "del inventario al clicar minerales")
            self._mineria_inv_intentos = 2
            return
        cx, cy, conf, _esc = items
        self._mineria_inv_intentos += 1
        log("MINERIA_CERRAR_INVENTARIO", pos=[cx, cy],
            intento=self._mineria_inv_intentos,
            nota="clic en ITEMS para cerrar el inventario y minar")
        if not self._es_prueba():
            _pos, pantalla = self._click((cx, cy))
            if pantalla is None:
                return
            self._mineria_mouse_esperado = pantalla
            self._mineria_inv_espera_hasta = ahora + 2.0


    # ---------- minar/talar: perfiles por lugar+recurso ----------
    def _perfiles_minar_talar(self):
        if not isinstance(getattr(self, "cfg", None), dict):
            self.cfg = {}
        perfiles = self.cfg.get("minar_talar_perfiles")
        if not isinstance(perfiles, dict):
            perfiles = {}
            self.cfg["minar_talar_perfiles"] = perfiles
        return perfiles

    def _perfil_actual(self):
        clave = getattr(self, "_contexto_clave_actual", None)
        if not clave:
            return None
        perfil = self._perfiles_minar_talar().get(clave)
        return perfil if isinstance(perfil, dict) else None

    def _perfil_sumar(self, campo, n=1):
        perfil = self._perfil_actual()
        if perfil is not None:
            try:
                perfil[campo] = perfil.get(campo, 0) + n
            except Exception:
                pass

    def _contexto_cambiar(self, clave, ahora, motivo,
                          distancia=None):
        """Entrar a un perfil: lo aprendido de clics de drop es
        por lugar (coords de pantalla), la calibracion en curso
        se guarda en el perfil viejo y el intervalo pasa a ser
        el aprendido en este lugar (manual de Jose manda)."""
        self._asegurar_mineria()
        vieja = self._contexto_clave_actual
        if vieja == clave:
            return
        # segmentar: tiempo/pulsaciones del tramo van al perfil
        # viejo, no al final de la sesion (mezclaba minar/talar)
        if vieja and getattr(self, "_mineria_activa", False):
            perfil_viejo = self._perfiles_minar_talar().get(vieja)
            if isinstance(perfil_viejo, dict):
                desde = getattr(self, "_segmento_desde", None) \
                    or getattr(self, "_mineria_desde", ahora)
                perfil_viejo["tiempo_s"] = round(float(
                    perfil_viejo.get("tiempo_s", 0)) + max(
                        0.0, ahora - desde), 1)
                perfil_viejo["pulsaciones"] = int(
                    perfil_viejo.get("pulsaciones", 0)) + max(
                        0, int(getattr(
                            self, "_ctrl_pulsaciones", 0)) - int(
                            getattr(self,
                                    "_segmento_pulsaciones", 0)))
        self._segmento_desde = ahora
        self._segmento_pulsaciones = int(getattr(
            self, "_ctrl_pulsaciones", 0))
        # XP de barra es por skill: al cambiar familia no se
        # hereda el delta de la otra
        fam_nueva = (self._perfiles_minar_talar().get(clave)
                     or {}).get("familia")
        if fam_nueva and fam_nueva != getattr(
                self, "_familia_xp_barra", None):
            self._familia_xp_barra = fam_nueva
            stats = getattr(self, "_stats_mineria", None)
            if isinstance(stats, dict):
                stats["xp_inicial"] = None
                stats["xp_actual"] = None
                stats["xp_ganada_barra"] = None
        if getattr(self, "_cal", None):
            self._mineria_cal_persistir(completa=False)
            self._cal = None
            self._cal_prev_zona = None
        if vieja:
            self._clics_spot_contextos[vieja] = dict(
                self._mineria_clics_spot or {})
        self._contexto_clave_actual = clave
        perfil = self._perfil_actual() or {}
        perfil["sesiones"] = int(perfil.get("sesiones", 0)) + 1
        perfil["ultimo_uso"] = ahora
        self._mineria_clics_spot = dict(
            self._clics_spot_contextos.get(clave) or {})
        self._mineria_sitio_pausa = {}
        self._mineria_sitios_no_recogidos = set()
        if self._mineria_intervalo_manual() is None:
            self._ctrl_intervalo_base = \
                self._mineria_intervalo_base()
            self._ctrl_intervalo = self._ctrl_intervalo_base
        log("MINAR_TALAR_CONTEXTO", contexto=clave,
            recurso=perfil.get("recurso"),
            familia=perfil.get("familia"), motivo=motivo,
            distancia_huella=(round(distancia, 3)
                              if distancia is not None else None),
            sesiones_en_lugar=perfil.get("sesiones"),
            intervalo_ctrl_s=self._mineria_intervalo_base(),
            nota="cada lugar+recurso aprende su zona de golpe, "
                 "umbrales, tabla e intervalo; volver reusa lo "
                 "aprendido ahi")
        try:
            self._persistir()
        except Exception:
            pass

    def _contexto_actualizar(self, frame=None, recurso=None,
                             ahora=None):
        """Identifica lugar+recurso y entra a su perfil.
        recurso fresco = leido de un aviso ahora; sin aviso se
        usa el ultimo conocido, salvo que la escena ya no sea
        la del perfil actual (ahi el recurso viejo no se hereda
        a ciegas: lo dira el proximo aviso). Lugar nuevo exige
        2 escaneos seguidos parecidos: un frame con inventario/
        banner/portal no crea un lugar falso."""
        self._asegurar_mineria()
        ahora = time.time() if ahora is None else ahora
        huella = _huella_escena(frame) if frame is not None \
            else getattr(self, "_ultima_huella", None)
        if huella:
            self._ultima_huella = huella
        if not huella:
            return self._contexto_clave_actual
        perfiles = self._perfiles_minar_talar()
        actual = self._perfil_actual()
        fresco = recurso is not None
        if fresco:
            recurso = _normalizar_tipo_recurso(recurso)
            self._recurso_actual = recurso
        else:
            recurso = getattr(self, "_recurso_actual", None)
            if recurso and actual is not None:
                d_actual = _distancia_huella(
                    huella, actual.get("huella"))
                if d_actual is not None and \
                        d_actual > MINAR_TALAR_UMBRAL_LUGAR * 2:
                    recurso = None
                    self._recurso_actual = None
        if fresco and actual is not None and recurso and \
                actual.get("recurso") not in (None, recurso) and \
                not actual.get("recursos_total"):
            d_actual = _distancia_huella(
                huella, actual.get("huella"))
            if d_actual is not None and \
                    d_actual <= MINAR_TALAR_UMBRAL_LUGAR:
                vieja = self._contexto_clave_actual
                actual["recurso"] = recurso
                actual["familia"] = _familia_recurso(recurso)
                nueva = "%s|lugar%d" % (recurso, len(perfiles) + 1)
                while nueva in perfiles:
                    nueva += "b"
                perfiles[nueva] = perfiles.pop(vieja)
                self._contexto_clave_actual = nueva
                log("MINAR_TALAR_CONTEXTO", contexto=nueva,
                    recurso=recurso,
                    motivo="recurso_corregido_por_aviso",
                    nota="el perfil se creo con el recurso "
                         "anterior heredado y aun no sumaba "
                         "nada: se renombra sin perder el lugar")
                return nueva
        clave, distancia = _contexto_clave(
            recurso, huella, perfiles)
        if clave:
            self._contexto_candidato = None
            perfil = perfiles[clave]
            if recurso and not perfil.get("recurso"):
                perfil["recurso"] = recurso
                perfil["familia"] = _familia_recurso(recurso)
                nueva = "%s|lugar%d" % (
                    recurso, len(perfiles) + 1)
                while nueva in perfiles:
                    nueva += "b"
                perfiles[nueva] = perfiles.pop(clave)
                if self._contexto_clave_actual == clave:
                    self._contexto_clave_actual = nueva
                clave = nueva
                log("MINAR_TALAR_CONTEXTO", contexto=clave,
                    recurso=recurso, motivo="recurso_identificado",
                    nota="el lugar ya existia sin recurso; ahora "
                         "queda identificado sin perder lo "
                         "aprendido")
            if clave != self._contexto_clave_actual:
                self._contexto_cambiar(
                    clave, ahora, "lugar_conocido", distancia)
            else:
                perfil["ultimo_uso"] = ahora
                if distancia is not None and distancia < 0.22:
                    vieja = perfil.get("huella") or huella
                    perfil["huella"] = [
                        round(float(v) + 0.02
                              * (float(h) - float(v)), 3)
                        for v, h in zip(vieja, huella)]
            return clave
        # lugar/recurso nuevo: confirmar con 2 escaneos
        cand = getattr(self, "_contexto_candidato", None)
        d_cand = (_distancia_huella(huella, cand.get("huella"))
                  if cand else None)
        if cand and cand.get("recurso") == recurso and \
                d_cand is not None and d_cand <= 0.20:
            cand["veces"] = cand.get("veces", 1) + 1
            cand["huella"] = huella
        else:
            cand = {"huella": huella, "recurso": recurso,
                    "veces": 1}
            self._contexto_candidato = cand
        if cand["veces"] < 2:
            return self._contexto_clave_actual
        self._contexto_candidato = None
        n = len(perfiles) + 1
        clave = "%s|lugar%d" % (recurso or "SIN_RECURSO", n)
        while clave in perfiles:
            n += 1
            clave = "%s|lugar%d" % (recurso or "SIN_RECURSO", n)
        cal = {"version": MINERIA_CAL_VERSION, "tabla": {},
               "completa": False}
        global_cal = (self.cfg.get("mineria_ctrl_calibracion")
                      or {})
        if recurso and _familia_recurso(recurso) == "minar" \
                and global_cal.get("elegido"):
            # prior, no evidencia: el intervalo global previo
            # sirve de arranque, la tabla de ESTE lugar se mide
            # desde cero (zona/umbrales del otro lugar no valen)
            cal["elegido_previo_global"] = \
                global_cal["elegido"]
            cal["origen_prior"] = "global_previa_sin_lugar"
        perfiles[clave] = {
            "recurso": recurso,
            "familia": (_familia_recurso(recurso)
                        if recurso else None),
            "huella": huella, "cal": cal, "sesiones": 0,
            "tiempo_s": 0.0, "pulsaciones": 0,
            "recursos_total": 0, "recursos_por_tipo": {},
            "xp_total": 0, "drops_recogidos": 0,
            "drops_no_recogidos": 0, "creado": ahora,
            "herramienta_inferida": ACTIVIDADES_RECOLECCION.get(
                _familia_recurso(recurso) if recurso else
                "recurso", {}).get("herramienta"),
            "apariencias": [], "zonas_aparicion": {},
            "estrategias": {}, "animacion": {},
            "recogida": {"clics": 0, "verificados": 0,
                         "fallidos": 0, "inaccesibles": 0},
            "ultimo_uso": ahora}
        while len(perfiles) > MINAR_TALAR_MAX_PERFILES:
            victimas = [k for k in perfiles if k != clave]
            if not victimas:
                break
            vieja = min(victimas, key=lambda k: (
                perfiles[k].get("ultimo_uso", 0),
                perfiles[k].get("recursos_total", 0)))
            log("MINAR_TALAR_PERFIL_OLVIDADO", contexto=vieja,
                nota="tope de perfiles: se olvida el lugar "
                     "menos usado")
            del perfiles[vieja]
        self._contexto_cambiar(clave, ahora, "lugar_nuevo",
                               distancia)
        return clave

    def _estrategia_sumar(self, campo, n):
        """Produccion real por intervalo en el perfil actual:
        comparar estrategias con datos, no asumir que Ctrl mas
        rapido produce mas."""
        perfil = self._perfil_actual()
        if perfil is None or getattr(self, "_cal", None):
            return
        iv = "%.2f" % float(getattr(
            self, "_ctrl_intervalo", 0.5) or 0.5)
        est = perfil.setdefault("estrategias", {}) \
            .setdefault(iv, {"tiempo_s": 0.0, "recursos": 0,
                             "xp": 0, "impactos": 0})
        est[campo] = est.get(campo, 0) + n

    def _aprender_apariencia_drop(self, descriptor, x_frac,
                                  y_frac, fuente='contorno'):
        """Solo drops VERIFICADOS recogidos ensenan apariencia y
        zona de aparicion; un candidato falso no contamina."""
        perfil = self._perfil_actual()
        if perfil is None or not descriptor:
            return
        aps = perfil.setdefault("apariencias", [])
        for ap in aps:
            d = _distancia_descriptor(descriptor,
                                      ap.get("descriptor"))
            if d is not None and d <= 0.12:
                n = int(ap.get("n", 1))
                ap["descriptor"] = [
                    round((float(a) * n + float(b)) / (n + 1), 3)
                    for a, b in zip(ap["descriptor"], descriptor)]
                ap["n"] = n + 1
                break
        else:
            aps.append({"descriptor": descriptor, "n": 1, "fuente": fuente})
            del aps[:-8]
        zona = "%d,%d" % (int(x_frac * 8), int(y_frac * 6))
        zonas = perfil.setdefault("zonas_aparicion", {})
        zonas[zona] = int(zonas.get(zona, 0)) + 1

    def _mineria_sesiones_contexto(self):
        perfil = self._perfil_actual()
        if perfil is not None:
            return int(perfil.get("sesiones", 0))
        return int((getattr(self, "cfg", {}) or {}).get(
            "mineria_sesiones", 0))

    # ---------- calibración del cooldown de Ctrl al minar ----------
    def _mineria_cal_cfg(self):
        cfg = getattr(self, "cfg", None) or {}
        perfil = self._perfil_actual()
        if perfil is not None and isinstance(
                perfil.get("cal"), dict):
            cal = perfil["cal"]
        else:
            cal = cfg.get("mineria_ctrl_calibracion")
        if not isinstance(cal, dict):
            return {}
        # Tabla completa guardada sin elegido (regla vieja la
        # descartó, diag-371e): re-elegir con la regla actual
        # sin tener que recalibrar.
        if cal.get("version") == MINERIA_CAL_VERSION \
                and cal.get("completa") and not cal.get("elegido") \
                and cal.get("tabla"):
            eleccion = _mineria_cal_elegir(cal["tabla"])
            if eleccion.get("elegido"):
                cal = dict(cal, **eleccion)
                if perfil is not None:
                    perfil["cal"] = cal
                cfg["mineria_ctrl_calibracion"] = cal
        return cal

    def _mineria_intervalo_manual(self):
        """Intervalo fijado por Jose con los botones -/+ de la
        tarjeta MINERIA, o None si nunca lo toco. Manda sobre
        la calibracion automatica: esta no lo pisa."""
        cfg = getattr(self, "cfg", {}) or {}
        por_familia = cfg.get("minar_talar_manual_s") or {}
        fam = _familia_recurso(getattr(
            self, "_recurso_actual", None))
        guardado = por_familia.get(fam)
        if guardado is None and fam == "minar":
            guardado = cfg.get("mineria_ctrl_manual_s")
        if guardado is None:
            return None
        try:
            return max(MINERIA_CTRL_MIN_S,
                       min(MINERIA_CTRL_MAX_S, float(guardado)))
        except (TypeError, ValueError):
            return None

    def _mineria_ajustar_velocidad(self, direccion):
        """Botones -/+ (mockup): +1 mina mas rapido (intervalo
        -0.05 s), -1 mas lento (+0.05 s), entre 0.15 y 0.80 s.
        Queda manual y persistido; la calibracion automatica
        ya no corre ni lo pisa. Si estaba calibrando, el
        barrido se corta y la tabla parcial queda guardada."""
        self._asegurar_mineria()
        if not isinstance(getattr(self, "cfg", None), dict):
            self.cfg = {}
        actual = self._mineria_intervalo_manual()
        if actual is None:
            actual = self._mineria_intervalo_base()
        nuevo = round(max(MINERIA_CTRL_MIN_S, min(
            MINERIA_CTRL_MAX_S,
            actual - direccion * MINERIA_CTRL_PASO_MANUAL_S)), 2)
        if getattr(self, "_cal", None):
            self._mineria_cal_persistir(completa=False)
            log("MINERIA_CALIBRACION", fase="cortada_manual",
                nota="Jose fijo la velocidad a mano: el barrido "
                     "se corta y no pisa su valor")
            self._cal = None
            self._cal_prev_zona = None
        fam = _familia_recurso(getattr(
            self, "_recurso_actual", None))
        if fam not in ("minar", "talar"):
            fam = "minar"
        self.cfg.setdefault("minar_talar_manual_s", {})[fam] = nuevo
        if fam == "minar":
            self.cfg["mineria_ctrl_manual_s"] = nuevo
        self._ctrl_intervalo_base = nuevo
        self._ctrl_intervalo = nuevo
        ahora = time.time()
        if getattr(self, "_mineria_activa", False):
            self._ctrl_proximo = min(
                getattr(self, "_ctrl_proximo", ahora) or ahora,
                ahora + nuevo)
        try:
            self._persistir()
        except Exception:
            pass
        var = getattr(self, "_velocidad_mineria_label", None)
        if var is not None:
            try:
                var.set("%.2f s" % nuevo)
            except Exception:
                pass
        log("MINERIA_VELOCIDAD_MANUAL", intervalo_s=nuevo,
            direccion=direccion,
            nota="+ mina mas rapido, - mas lento; paso 0.05 s; "
                 "la calibracion automatica no lo pisa")
        self._set_status("Velocidad de minería: Ctrl cada "
                         "%.2f s (manual)" % nuevo)
        return nuevo

    def _mineria_intervalo_base(self):
        """Intervalo en uso: el manual de Jose si lo fijo con
        los botones -/+; si no, el eficiente guardado si la
        calibración fue confiable; si no, el 0.5 s de siempre."""
        manual = self._mineria_intervalo_manual()
        if manual is not None:
            return manual
        cal = self._mineria_cal_cfg()
        if cal and cal.get("version") != MINERIA_CAL_VERSION:
            # Elegido v3 por EXP: Jose lo descartó, no se usa;
            # 0.5 s hasta que la v4 mida impactos del pico.
            return MINERIA_CTRL_INTERVALO_S
        if cal.get("elegido"):
            return max(MINERIA_CTRL_MIN_S,
                       min(MINERIA_CTRL_MAX_S, float(cal["elegido"])))
        if cal.get("elegido_previo_global"):
            return max(MINERIA_CTRL_MIN_S, min(
                MINERIA_CTRL_MAX_S,
                float(cal["elegido_previo_global"])))
        guardado = (getattr(self, "cfg", {}) or {}).get(
            "mineria_ctrl_intervalo_s")
        if guardado:
            return max(MINERIA_CTRL_MIN_S,
                       min(MINERIA_CTRL_MAX_S, float(guardado)))
        return MINERIA_CTRL_INTERVALO_S


    def _mineria_necesita_calibracion(self):
        if self._mineria_intervalo_manual() is not None:
            return False    # manual de Jose: no calibrar encima
        cal = self._mineria_cal_cfg()
        if cal.get("version") != MINERIA_CAL_VERSION:
            return True     # métrica nueva: la tabla v1 no sirve
        tabla = cal.get("tabla") or {}
        if len(tabla) < len(MINERIA_CAL_ORDEN):
            return True     # barrido incompleto: reanudar
        sesiones = self._mineria_sesiones_contexto()
        if cal.get("confianza") not in ("alta", "media") \
                or not cal.get("elegido"):
            # diag-0331: con confianza baja recalibrar en CADA
            # minería quemaba la espera entera. Reintentar recién
            # pasadas varias sesiones.
            return sesiones - int(cal.get("sesion", 0)) >= 5
        return sesiones - int(cal.get("sesion", 0)) \
            >= MINERIA_CAL_RECALIBRAR_SESIONES


    def _mineria_cal_iniciar(self, ahora):
        """Calibracion v4: impactos visuales del pico. Localizar la
        zona del golpe (movimiento tras presionar), baseline sin
        Ctrl y barrido contando impactos/s por intervalo. La tabla
        v3 por EXP no se reusa (Jose: velocidad = impacto). Si el
        barrido quedó a medias en esta versión se reanuda con la
        zona ya localizada y baseline nuevo."""
        cal_cfg = self._mineria_cal_cfg()
        misma = cal_cfg.get("version") == MINERIA_CAL_VERSION
        tabla = dict(cal_cfg.get("tabla") or {}) if misma else {}
        if len(tabla) >= len(MINERIA_CAL_ORDEN):
            previa = dict(cal_cfg); previa["tabla_previa"] = tabla
            self.cfg["mineria_ctrl_calibracion"] = previa
            tabla = {}
        pendientes = [iv for iv in MINERIA_CAL_ORDEN
                      if str(iv) not in tabla]
        zona = cal_cfg.get("zona_golpe_frac") if misma else None
        fase = "baseline" if (zona and tabla) else "localizar"
        self._cal = {
            "fase": fase,
            "tabla": tabla, "pendientes": pendientes,
            "intervalo": None, "t_activo": 0.0,
            "ultimo_frame_t": None, "fase_desde": 0.0,
            "serie": [], "baseline_serie": [], "pulsaciones": 0,
            "pulsaciones_t": [], "clics_mineral": 0, "clics_t": [],
            "umbral": None, "umbrales": None, "baseline": None,
            "desde": ahora, "captura_hecha": False,
            "zona_golpe": zona, "mapa_post": None,
            "mapa_amb": None, "n_post": 0, "n_amb": 0,
            "confirmado": False, "ultimo_frame": None,
            "impacto_activo": False, "ultimo_onset": -1e9,
            "capturas_impacto": 0, "capturas_sin_impacto": 0,
            "captura_intervalo": None,
        }
        self._cal_prev_zona = None
        self._cal_prev_full = None
        self._ctrl_intervalo = MINERIA_CTRL_INTERVALO_S
        self._ctrl_proximo = ahora
        if fase == "baseline":
            # baseline sin presionar: el Ctrl espera a que acabe
            self._ctrl_proximo = ahora + MINERIA_CAL_BASELINE_S + 0.5
        log("MINERIA_CALIBRACION", fase="inicio_v4",
            contexto=getattr(self, "_contexto_clave_actual", None),
            recurso=getattr(self, "_recurso_actual", None),
            pendientes=pendientes, ya_medidos=sorted(tabla),
            fase_inicial=fase, zona_golpe=zona,
            nota="barrido 0.25-0.70 contando impactos visuales "
                 "del pico por segundo; ores/EXP solo estadistica")
        self._set_status("Mino y mido la velocidad de Ctrl por "
                         "los impactos del pico…")

    def _mineria_cal_persistir(self, completa=False, eleccion=None):
        cal = getattr(self, "_cal", None)
        tabla = dict(cal["tabla"]) if cal else dict(
            self._mineria_cal_cfg().get("tabla") or {})
        datos = {"tabla": tabla, "completa": completa,
                 "version": MINERIA_CAL_VERSION,
                 "zona_golpe_frac": (cal.get("zona_golpe") if cal
                                     else self._mineria_cal_cfg()
                                     .get("zona_golpe_frac")),
                 "cuando": datetime.datetime.now().isoformat(
                     timespec="seconds"),
                 "sesion": self._mineria_sesiones_contexto(),
                 "contexto": getattr(
                     self, "_contexto_clave_actual", None),
                 "recurso": getattr(
                     self, "_recurso_actual", None),
                 "umbral_dif": cal.get("umbral") if cal else
                 self._mineria_cal_cfg().get("umbral_dif"),
                 "baseline": cal.get("baseline") if cal else
                 self._mineria_cal_cfg().get("baseline"),
                 "umbrales_impacto": cal.get("umbrales") if cal
                 else self._mineria_cal_cfg()
                 .get("umbrales_impacto"),
                 "metrica": "v4_impacto_pico"}
        previa = self._mineria_cal_cfg()
        if previa.get("tabla_previa"):
            datos["tabla_previa"] = previa["tabla_previa"]
        if previa.get("elegido_previo_global"):
            datos["elegido_previo_global"] = \
                previa["elegido_previo_global"]
            datos["origen_prior"] = previa.get("origen_prior")
        if eleccion is not None and eleccion.get("elegido"):
            datos.update({"elegido": eleccion["elegido"],
                          "confianza": eleccion["confianza"],
                          "cooldown_estimado_s": eleccion["cooldown_estimado_s"],
                          "razon": eleccion["razon"]})
        else:
            for k in ("elegido", "confianza", "cooldown_estimado_s", "razon"):
                if k in previa:
                    datos[k] = previa[k]
            if eleccion is not None:
                datos["ultima_eleccion_sin_elegido"] = eleccion.get("razon")
                if not datos.get("elegido"):
                    datos["confianza"] = eleccion.get(
                        "confianza", "baja")
        try:
            perfil = self._perfil_actual()
            if perfil is not None:
                perfil["cal"] = datos
                perfil["ultimo_uso"] = time.time()
            # espejo global: compatibilidad/diagnostico y prior
            # para el proximo lugar de minar
            self.cfg["mineria_ctrl_calibracion"] = datos
            if datos.get("elegido") and \
                    self._mineria_intervalo_manual() is None:
                self.cfg["mineria_ctrl_intervalo_s"] = datos["elegido"]
            self._persistir()
        except Exception:
            log_error("persistir calibración de minería")
        return datos


    def _mineria_cal_senal(self, frame):
        """(mov, flash) en la zona del golpe vs el frame anterior:
        mov = fracción de píxeles que cambian (pico/roca se
        mueven), flash = fracción que se ilumina de golpe
        (destello/partículas del impacto). None sin frame previo."""
        H, W = frame.shape[:2]
        zona_frac = (getattr(self, "_cal", None) or {}).get(
            "zona_golpe") or (0.03, 0.25, 0.32, 0.62)
        x0, y0, x1, y1 = zona_frac
        zona = frame[int(H * y0):int(H * y1), int(W * x0):int(W * x1)]
        if zona.size == 0:
            return None
        gris = cv2.cvtColor(zona, cv2.COLOR_RGB2GRAY)
        prev = self._cal_prev_zona
        self._cal_prev_zona = gris
        if prev is None or prev.shape != gris.shape:
            return None
        dif = cv2.absdiff(gris, prev)
        mov = float((dif > 28).mean())
        sube = gris.astype(np.int16) - prev.astype(np.int16)
        flash = float(((sube > 55) & (gris > 170)).mean())
        return mov, flash

    def _mineria_cal_dif_zona(self, frame):
        senal = self._mineria_cal_senal(frame)
        return None if senal is None else senal[0]

    def _mineria_cal_localizar(self, frame, ahora):
        """Mapa diferencial: movimiento en los 0.5 s tras presionar
        Ctrl menos movimiento ambiente. El cluster que más responde
        a la pulsación (fuera de HUD, barra e inventario) es la
        zona del golpe: pico + roca + destello."""
        cal = self._cal
        H, W = frame.shape[:2]
        gris = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)
        prev = getattr(self, "_cal_prev_full", None)
        self._cal_prev_full = gris
        if prev is not None and prev.shape == gris.shape:
            mov = (cv2.absdiff(gris, prev) > 28).astype(np.uint8)
            mov[:int(H * 0.08), :] = 0
            mov[int(H * 0.78):, :] = 0   # barra y avisos EXP/ores
            mov[:, :int(W * 0.03)] = 0   # portal/borde diag-33
            mov[:, int(W * 0.65):] = 0
            ultima = cal["pulsaciones_t"][-1] \
                if cal["pulsaciones_t"] else None
            tras_ctrl = ultima is not None \
                and 0.0 <= cal["t_activo"] - ultima <= 0.5
            clave, nclave = (("mapa_post", "n_post") if tras_ctrl
                             else ("mapa_amb", "n_amb"))
            if cal[clave] is None or cal[clave].shape != mov.shape:
                cal[clave] = mov.astype(np.float32)
            else:
                cal[clave] += mov
            cal[nclave] += 1
        if cal["t_activo"] - cal["fase_desde"] \
                < MINERIA_CAL_LOCALIZAR_S:
            return
        zona = None
        post, amb = cal.get("mapa_post"), cal.get("mapa_amb")
        if post is not None and cal["n_post"] >= 3:
            puntaje = post / max(1, cal["n_post"])
            if amb is not None and cal["n_amb"] >= 3 \
                    and amb.shape == post.shape:
                puntaje = puntaje - amb / cal["n_amb"]
            mascara = (puntaje >= 0.25).astype(np.uint8)
            mascara = cv2.dilate(mascara, np.ones((15, 15), np.uint8))
            n, _lab, stats, _c = cv2.connectedComponentsWithStats(
                mascara, 8)
            if n > 1:
                x, y, w, h, a = max(
                    (tuple(int(v) for v in stats[i])
                     for i in range(1, n)), key=lambda t: t[4])
                # Zona chica alrededor del cluster: una enorme
                # diluye el impacto (fallo v1/v2).
                cx, cy = x + w / 2.0, y + h / 2.0
                w = min(w, int(W * 0.30)); h = min(h, int(H * 0.34))
                pad = 12
                zona = [round(max(W * 0.03,
                                  cx - w / 2 - pad) / W, 3),
                        round(max(0, cy - h / 2 - pad) / H, 3),
                        round(min(W, cx + w / 2 + pad) / W, 3),
                        round(min(H, cy + h / 2 + pad) / H, 3)]
        if not zona:
            zona = [0.03, 0.25, 0.32, 0.62]
            log("MINERIA_CALIBRACION", fase="zona_fallback",
                zona_golpe=zona,
                nota="no se localizó cluster que responda al Ctrl: "
                     "zona del personaje a la izquierda")
        cal["zona_golpe"] = zona
        cal["fase"] = "baseline"
        cal["fase_desde"] = cal["t_activo"]
        cal["baseline_serie"] = []
        self._cal_prev_zona = None
        self._ctrl_proximo = ahora + MINERIA_CAL_BASELINE_S + 0.5
        log("MINERIA_CALIBRACION", fase="zona_golpe",
            zona_golpe=zona,
            nota="zona del golpe localizada por movimiento tras "
                 "Ctrl; baseline sin presionar")
        self._queue_annotated(
            frame, "mineria", "mineria-calibracion-zona",
            {"zona_calibracion": [int(W * zona[0]), int(H * zona[1]),
                                  int(W * zona[2]), int(H * zona[3])],
             "texto_zona": "zona del impacto del pico (Ctrl)"})

    def _mineria_cal_segmento(self, ahora):
        """Siguiente intervalo del barrido fino (o terminar)."""
        cal = self._cal
        if not cal["pendientes"]:
            self._mineria_cal_terminar(ahora)
            return
        iv = cal["pendientes"].pop(0)
        cal["fase"] = "barrido"
        cal["intervalo"] = iv
        cal["fase_desde"] = cal["t_activo"]
        cal["duracion"] = 6.0
        stats = getattr(self, "_stats_mineria", {}) or {}
        cal["exp_inicio"] = stats.get("xp_avisos_total", 0)
        cal["ores_inicio"] = stats.get("ores_avisos_total", 0)
        cal["serie"] = []
        cal["pulsaciones"] = 0
        cal["pulsaciones_t"] = []
        cal["clics_mineral"] = 0
        cal["clics_t"] = []
        cal["impacto_activo"] = False
        cal["ultimo_onset"] = -1e9
        self._ctrl_intervalo = iv
        self._ctrl_proximo = ahora
        log("MINERIA_CALIBRACION", fase="intervalo", intervalo_s=iv,
            duracion_s=cal["duracion"],
            nota="Ctrl cada %.2f s, impactos del pico por "
                 "segundo" % iv)
        self._set_status("Midiendo Ctrl: probando cada %.2f s…"
                         % iv)


    def _mineria_cal_cerrar_segmento(self, ahora):
        cal = self._cal
        iv = cal["intervalo"]
        # Ventana de conteo sin el arranque del bloque (impacto
        # del intervalo anterior): pulsaciones, impactos y
        # duración salen de la misma ventana.
        t0 = cal["fase_desde"] + 0.3
        dur = max(0.1, cal["t_activo"] - t0)
        serie = [m for m in cal["serie"] if m[0] >= t0]
        puls_t = [t for t in cal["pulsaciones_t"] if t >= t0]
        umbral_mov, umbral_flash = cal.get("umbrales") or (0.02, 0.01)
        onsets = _mineria_impactos_serie(
            serie, umbral_mov, umbral_flash)
        # Un clic de recogida mueve el mouse y hace desaparecer el
        # drop: ese movimiento no es impacto del pico.
        clics_t = [t for t in cal.get("clics_t", []) if t >= t0]
        validos = [t for t in onsets
                   if not any(0.0 <= t - tc <= 0.4 for tc in clics_t)]
        excluidos = len(onsets) - len(validos)
        respuestas, latencias = _mineria_atribuir_impactos(
            puls_t, validos)
        impactos = len(validos)
        puls = len(puls_t)
        # Ores/EXP del bloque: SOLO estadística (Jose 2026-12-17),
        # no cuentan golpes ni eligen el intervalo.
        stats = getattr(self, "_stats_mineria", {}) or {}
        exp_delta = max(0, stats.get("xp_avisos_total", 0)
                        - cal.get("exp_inicio", 0))
        ores_delta = max(0, stats.get("ores_avisos_total", 0)
                         - cal.get("ores_inicio", 0))
        base = cal.get("baseline") or {}
        previa = cal["tabla"].get(str(iv))
        serie_rel = [[round(t - t0, 2), round(mov, 4),
                      round(fl, 4)] for t, mov, fl in serie]
        impactos_t = [round(t - t0, 2) for t in validos]
        if previa and cal.get("confirmando") == iv:
            # bloque de confirmación del mejor: se suma a su fila
            puls += previa["pulsaciones"]
            respuestas += previa["respuestas"]
            impactos += previa.get("impactos", previa["respuestas"])
            dur += previa["duracion_s"]
            exp_delta += previa.get("exp_delta", 0)
            ores_delta += previa.get("ores_delta", 0)
            excluidos += previa.get("impactos_excluidos_clic", 0)
            cal["confirmando"] = None
        sin_ctrl_fila = base.get("impactos_sin_ctrl_s")
        ruido = bool(sin_ctrl_fila is not None
                     and impactos / dur <= float(sin_ctrl_fila))
        fila = {"pulsaciones": puls, "respuestas": respuestas,
                "impactos": impactos,
                # diag-33: fila con más impactos sin Ctrl que
                # con Ctrl es ruido, no una medición válida.
                "insuficiente": puls < 5 or ruido,
                "ruido_baseline": ruido,
                "impactos_s": round(impactos / dur, 3),
                "golpes_s": round(impactos / dur, 3),
                "fraccion": round(min(1.0, respuestas / puls), 3)
                if puls else 0.0,
                "duracion_s": round(dur, 1),
                "clics_mineral": cal["clics_mineral"],
                "impactos_excluidos_clic": excluidos,
                "latencia_mediana_s": (
                    round(float(np.median(latencias)), 3)
                    if latencias else None),
                "impactos_sin_ctrl_s": base.get(
                    "impactos_sin_ctrl_s"),
                "umbrales_impacto": [umbral_mov, umbral_flash],
                "zona_golpe_frac": cal.get("zona_golpe"),
                "dif_media": round(float(np.mean(
                    [m[1] for m in serie])) if serie else 0.0, 4),
                "dif_max": round(max([m[1] for m in serie],
                                     default=0.0), 4),
                "flash_max": round(max([m[2] for m in serie],
                                       default=0.0), 4),
                "exp_delta": exp_delta,
                "exp_s": round(exp_delta / dur, 2),
                "ores_delta": ores_delta,
                "estadistica_nota": "exp/ores del bloque, no "
                                    "eligen el intervalo",
                "pulsaciones_t": [round(t - t0, 2) for t in puls_t],
                "impactos_t": impactos_t,
                "serie_impacto": serie_rel,
                "metrica": "v4_impacto_pico"}
        cal["tabla"][str(iv)] = fila
        if not fila["insuficiente"]:
            self._marcar_aprendizaje(
                "intervalo Ctrl medido %.2f s" % iv,
                "Aprendiendo: medi Ctrl cada %.2f s (%.2f impactos "
                "del pico/s)." % (iv, fila["impactos_s"]))
        log("MINERIA_CALIBRACION", fase="medido", intervalo_s=iv,
            **{k: v for k, v in fila.items()
               if k != "serie_impacto"})
        self._mineria_cal_persistir(completa=False)
        self._mineria_cal_segmento(ahora)

    def _mineria_cal_terminar(self, ahora):
        cal = self._cal
        eleccion = _mineria_cal_elegir(cal["tabla"])
        # Confirmar el mejor candidato repitiendo su bloque una
        # vez: si la elección era ruido, la fracción cae y se
        # re-elige con la fila ya sumada.
        if eleccion["elegido"] and not cal.get("confirmado"):
            cal["confirmado"] = True
            cal["confirmando"] = eleccion["elegido"]
            cal["pendientes"] = [eleccion["elegido"]]
            log("MINERIA_CALIBRACION", fase="confirmar_mejor",
                intervalo_s=eleccion["elegido"],
                nota="repito el mejor intervalo para confirmar")
            self._mineria_cal_segmento(ahora)
            return
        # impactos frecuentes sin presionar: la métrica vale menos
        base = cal.get("baseline") or {}
        sin_ctrl = base.get("impactos_sin_ctrl_s") or 0
        if sin_ctrl > 0.5 and eleccion["confianza"] == "alta":
            eleccion["confianza"] = "media"
            eleccion["razon"] += ("; confianza bajada a media: ya "
                                  "había %.2f impactos/s sin "
                                  "presionar" % sin_ctrl)
        datos = self._mineria_cal_persistir(completa=True,
                                            eleccion=eleccion)
        self._ctrl_intervalo_base = self._mineria_intervalo_base()
        self._ctrl_intervalo = self._ctrl_intervalo_base
        self._ctrl_proximo = ahora + self._ctrl_intervalo
        log("MINERIA_CALIBRACION", fase="fin",
            elegido=eleccion["elegido"],
            confianza=eleccion["confianza"],
            cooldown_estimado_s=eleccion["cooldown_estimado_s"],
            razon=eleccion["razon"], tabla=datos["tabla"],
            nota="intervalo de Ctrl que usaré al minar: %.2f s"
                 % self._ctrl_intervalo_base)
        self._set_status(
            "Velocidad de minado calculada: Ctrl cada %.2f s%s."
            % (self._ctrl_intervalo_base,
               " (confianza %s)" % eleccion["confianza"]
               if eleccion["elegido"] else
               " (no se pudo medir confiable, dejo 0.5 s)"))
        self._cal = None
        self._cal_prev_zona = None


    def _mineria_cal_observar(self, frame, ahora):
        """Un frame durante la calibración v4: localizar zona,
        baseline sin Ctrl y barrido registrando la señal de
        impacto frame a frame. El tiempo activo no avanza en
        pausas (mouse de Jose)."""
        cal = getattr(self, "_cal", None)
        if not cal:
            return
        if cal["ultimo_frame_t"] is not None:
            dt = ahora - cal["ultimo_frame_t"]
            if 0 < dt <= 0.25:
                cal["t_activo"] += dt
        cal["ultimo_frame_t"] = ahora
        cal["ultimo_frame"] = frame
        if cal["fase"] == "localizar":
            self._mineria_cal_localizar(frame, ahora)
            return
        senal = self._mineria_cal_senal(frame)
        if senal is None:
            return
        mov, flash = senal
        if cal["fase"] == "baseline":
            cal["baseline_serie"].append(
                (cal["t_activo"], mov, flash))
            if cal["t_activo"] - cal["fase_desde"] \
                    >= MINERIA_CAL_BASELINE_S:
                serie = cal["baseline_serie"]
                umbrales = _mineria_umbrales_impacto(serie)
                dur = max(0.1, cal["t_activo"] - cal["fase_desde"])
                onsets = _mineria_impactos_serie(serie, *umbrales)
                # diag-33: baseline dio 3.27 impactos/s sin
                # Ctrl contra 1.40 con Ctrl: umbral/zona
                # contaban ambiente. Subir umbral hasta que
                # el baseline sea creíble o declarar ruido.
                factor = 1.0
                while len(onsets) / dur > 0.5 and factor < 4.0:
                    factor *= 1.5
                    umbrales = (umbrales[0] * 1.5,
                                umbrales[1] * 1.5)
                    onsets = _mineria_impactos_serie(
                        serie, *umbrales)
                cal["umbrales"] = list(umbrales)
                cal["umbral"] = umbrales[0]
                movs = [m[1] for m in serie]
                cal["baseline"] = {
                    "mediana_dif": round(float(np.median(movs)), 4)
                    if movs else 0.0,
                    "p90": round(float(np.percentile(movs, 90)), 4)
                    if movs else 0.0,
                    "muestras": int(len(serie)),
                    "impactos_sin_ctrl_s": round(
                        len(onsets) / dur, 3)}
                log("MINERIA_CALIBRACION", fase="baseline",
                    **cal["baseline"],
                    umbrales_impacto=list(umbrales),
                    nota="impactos sin presionar; un impacto del "
                         "pico debe cruzar el umbral tras el Ctrl")
                self._mineria_cal_segmento(ahora)
            return
        # barrido: serie completa para el diagnóstico + captura
        # de evidencia del primer impacto de cada intervalo
        cal["serie"].append((cal["t_activo"], mov, flash))
        umbral_mov, umbral_flash = cal.get("umbrales") or (0.02, 0.01)
        fuerte = mov >= umbral_mov or flash >= umbral_flash
        debil = mov < 0.65 * umbral_mov \
            and flash < 0.65 * umbral_flash
        if fuerte and not cal["impacto_activo"] \
                and cal["t_activo"] - cal["ultimo_onset"] >= 0.16:
            cal["ultimo_onset"] = cal["t_activo"]
            if cal["capturas_impacto"] < 6 \
                    and cal["captura_intervalo"] != cal["intervalo"]:
                cal["captura_intervalo"] = cal["intervalo"]
                cal["capturas_impacto"] += 1
                H, W = frame.shape[:2]
                zona = cal.get("zona_golpe") or [0.03, 0.25,
                                                 0.32, 0.62]
                self._queue_annotated(
                    frame, "mineria", "mineria-impacto-pico",
                    {"zona_calibracion": [
                        int(W * zona[0]), int(H * zona[1]),
                        int(W * zona[2]), int(H * zona[3])],
                     "texto_zona": "impacto del pico, Ctrl cada "
                                   "%.2f s (mov %.3f flash %.3f)"
                                   % (cal["intervalo"] or 0,
                                      mov, flash)})
        if fuerte:
            cal["impacto_activo"] = True
        elif debil:
            cal["impacto_activo"] = False
        transcurrido = cal["t_activo"] - cal["fase_desde"]
        if transcurrido >= cal["duracion"] and (
                cal["pulsaciones"] >= 5
                or transcurrido >= cal["duracion"] * 2):
            self._mineria_cal_cerrar_segmento(ahora)

    def _mineria_cal_resumen(self):
        """Sección del diagnóstico: tabla del barrido por impactos
        del pico (serie frame a frame por intervalo), elegido y
        confianza (en curso si está calibrando ahora)."""
        datos = dict(self._mineria_cal_cfg())
        cal = getattr(self, "_cal", None)
        if cal:
            datos["tabla"] = dict(cal["tabla"])
            datos["en_curso"] = {"fase": cal["fase"],
                                 "intervalo": cal["intervalo"],
                                 "pendientes": list(cal["pendientes"]),
                                 "umbrales_impacto":
                                     cal.get("umbrales"),
                                 "baseline": cal.get("baseline"),
                                 "zona_golpe_frac":
                                     cal.get("zona_golpe"),
                                 "capturas_impacto":
                                     cal.get("capturas_impacto", 0)}
        datos.setdefault("tabla", {})
        datos["intervalo_manual_s"] = \
            self._mineria_intervalo_manual()
        datos["intervalo_en_uso_s"] = \
            self._mineria_intervalo_base()
        datos["zona_medida_frac"] = datos.get("zona_golpe_frac") \
            or list(MINERIA_CAL_ZONA)
        if datos.get("version") == MINERIA_CAL_VERSION:
            datos["metrica"] = ("v4: impactos visuales del pico "
                                "(movimiento/destello en la zona "
                                "del golpe) por bloque de "
                                "intervalo; impactos/s elige, "
                                "ores/EXP solo estadistica")
            datos["pendiente_medicion"] = bool(
                not datos.get("completa") and not cal)
        else:
            datos["metrica"] = ("tabla anterior v%d descartada "
                                "(la v3 era EXP de avisos; Jose "
                                "pidio medir el impacto del "
                                "pico); la medicion v4 corre en "
                                "la proxima mineria"
                                % int(datos.get("version") or 1))
            datos["pendiente_medicion"] = True
        return datos

    def _mineria_observar_respuesta(self, frame, ahora):
        """Ajuste del intervalo según respuesta observable: si la
        escena no cambia nada entre escaneos (juego congelado, sin
        foco, personaje quieto) presionar seguido no sirve de nada
        y se alarga hasta 0.8; si vuelve a cambiar, regresa al
        intervalo base (el calibrado, o 0.5 sin calibración)."""
        if getattr(self, "_cal", None):
            return      # el barrido manda el intervalo
        if self._mineria_intervalo_manual() is not None:
            return      # manual de Jose: exacto, no se adapta
        H, W = frame.shape[:2]
        zona = frame[int(H * 0.08):int(H * 0.86)]
        chico = cv2.resize(cv2.cvtColor(zona, cv2.COLOR_RGB2GRAY),
                           (320, max(2, int(320 * zona.shape[0] / W))))
        if self._mineria_prev_frame is None \
                or self._mineria_prev_frame.shape != chico.shape:
            self._mineria_prev_frame = chico
            return
        dif = float(cv2.absdiff(chico, self._mineria_prev_frame).mean())
        self._mineria_prev_frame = chico
        if dif < 0.35:
            self._mineria_sin_respuesta += 1
            if self._mineria_sin_respuesta >= 4 \
                    and self._ctrl_intervalo < MINERIA_CTRL_MAX_S:
                self._ctrl_intervalo = min(
                    MINERIA_CTRL_MAX_S, self._ctrl_intervalo + 0.1)
                self._mineria_sin_respuesta = 0
                log("MINERIA_INTERVALO", intervalo_s=round(
                    self._ctrl_intervalo, 2), dif_escena=round(dif, 3),
                    razon="la escena no cambia entre escaneos: alargo "
                          "el intervalo (tope 0.8 s)")
        else:
            self._mineria_sin_respuesta = 0
            base = getattr(self, "_ctrl_intervalo_base",
                           MINERIA_CTRL_INTERVALO_S)
            if self._ctrl_intervalo > base:
                self._ctrl_intervalo = max(
                    base, self._ctrl_intervalo - 0.1)
                log("MINERIA_INTERVALO", intervalo_s=round(
                    self._ctrl_intervalo, 2), dif_escena=round(dif, 3),
                    razon="la escena responde: vuelvo hacia el "
                          "intervalo base %.2f s" % base)

    def _mineria_mouse_movido(self):
        """True si Jose movió el mouse desde donde lo dejamos."""
        try:
            from pynput.mouse import Controller
            pos = Controller().position
        except Exception:
            return False
        if self._mineria_mouse_esperado is None:
            self._mineria_mouse_esperado = pos
            return False
        ex, ey = self._mineria_mouse_esperado
        return abs(pos[0] - ex) > 35 or abs(pos[1] - ey) > 35

    def _terminar_mineria(self, razon):
        self._asegurar_mineria()
        if not self._mineria_activa:
            return
        self._soltar_ctrl()
        # diag-63240a1a: rearmar recogida previa al salir de
        # mineria, no solo al cerrar partida
        self._ores_previos_hecho = False
        self._ores_previos_revisado = False
        self._ores_previos_inv_intentos = 0
        if getattr(self, "_cal", None):
            # barrido a medias (venció un cooldown, Jose paró): la
            # tabla parcial queda guardada y se reanuda en la
            # próxima minería; el diagnóstico la trae igual
            self._mineria_cal_persistir(completa=False)
            log("MINERIA_CALIBRACION", fase="pospuesta", razon=razon,
                medidos=sorted(self._cal["tabla"]),
                pendientes=self._cal["pendientes"],
                nota="sigo el barrido en la próxima minería")
            self._cal = None
            self._cal_prev_zona = None
        stats = getattr(self, "_stats_mineria", None)
        if stats and stats.get("minando_desde"):
            stats["tiempo_minando_s"] += max(
                0.0, time.time() - stats["minando_desde"])
            stats["minando_desde"] = None
        perfil = self._perfil_actual()
        if perfil is not None:
            perfil["tiempo_s"] = round(
                float(perfil.get("tiempo_s", 0.0)) + max(
                    0.0, time.time() - (getattr(
                        self, "_segmento_desde", None)
                        or self._mineria_desde)), 1)
            perfil["pulsaciones"] = int(
                perfil.get("pulsaciones", 0)) + max(
                    0, int(self._ctrl_pulsaciones) - int(
                        getattr(self,
                                "_segmento_pulsaciones", 0)))
            perfil["ultimo_uso"] = time.time()
            iv = "%.2f" % float(getattr(
                self, "_ctrl_intervalo", 0.5) or 0.5)
            est = perfil.setdefault("estrategias", {}) \
                .setdefault(iv, {"tiempo_s": 0.0, "recursos": 0,
                                 "xp": 0, "impactos": 0})
            est["tiempo_s"] = round(float(
                est.get("tiempo_s", 0)) + max(
                    0.0, time.time() - self._mineria_desde), 1)
            cal = perfil.get("cal") or {}
            tabla = cal.get("tabla") or {}
            fila = tabla.get(str(cal.get("elegido"))) or {}
            if fila:
                perfil["animacion"] = {
                    "impactos_s": fila.get("impactos_s"),
                    "fraccion_respuesta": fila.get("fraccion"),
                    "latencia_mediana_s": fila.get(
                        "latencia_mediana"),
                    "herramienta_inferida": perfil.get(
                        "herramienta_inferida")}
            try:
                self._persistir()
            except Exception:
                pass
        log("MINERIA_FIN", razon=razon,
            contexto=getattr(self, "_contexto_clave_actual", None),
            recurso=getattr(self, "_recurso_actual", None),
            duracion_s=round(time.time() - self._mineria_desde, 1),
            pulsaciones_ctrl=self._ctrl_pulsaciones,
            minerales_clicados=self._mineria_clics,
            minerales_detectados=self._mineria_detectados,
            drops_vistos=getattr(self, "_mineria_vistos", 0),
            drops_recogidos=getattr(self, "_mineria_recogidos", 0),
            drops_no_recogidos=getattr(
                self, "_mineria_no_recogidos", 0),
            intervalo_s=round(self._ctrl_intervalo, 2))
        self._mineria_activa = False
        self._mineria_prev_frame = None

    def _paso_mineria(self, frame, ahora=None):
        """Un paso de minería: solo con AMBAS actividades en
        cooldown confirmado (la espera que antes dormía). Ctrl
        derecho al intervalo calibrado (o 0.5 s) y clic a minerales
        detectados con confianza, uno a la vez. Si toca calibrar
        el cooldown de Ctrl, el barrido corre dentro de esta misma
        minería sin dejar de recoger. frame=None entre escaneos:
        solo toca el Ctrl si ya es hora. True si sigue minando."""
        self._asegurar_mineria()
        ahora = time.time() if ahora is None else ahora
        if self.estado != "cooldown" or not self._debe_minar(ahora):
            self._terminar_mineria(
                "ya no toca minar según los checkboxes/cooldown")
            return False
        if not self._mineria_activa:
            self._mineria_activa = True
            self._mineria_desde = ahora
            self._asegurar_cd()
            self._stats_mineria["minando_desde"] = ahora
            try:
                self.cfg["mineria_sesiones"] = int(
                    self.cfg.get("mineria_sesiones", 0)) + 1
            except Exception:
                pass
            self._ctrl_intervalo_base = self._mineria_intervalo_base()
            self._ctrl_intervalo = self._ctrl_intervalo_base
            self._ctrl_proximo = ahora
            self._ctrl_pulsaciones = 0
            self._segmento_desde = ahora
            self._segmento_pulsaciones = 0
            self._mineria_clics = 0
            self._mineria_detectados = 0
            self._mineria_vistos = 0
            self._mineria_recogidos = 0
            self._mineria_no_recogidos = 0
            self._mineria_pendiente = None
            self._mineria_recogida_pausa_hasta = 0.0
            self._mineria_sitios_no_recogidos = set()
            self._mineria_sin_mineral_desde = ahora
            self._mineria_diag_sin_mineral = False
            self._mineria_inv_intentos = 0
            self._mineria_inv_abierto = None
            # _mineria_clics_spot NO se reinicia entre sesiones de
            # minería: si un sitio ya falló, el patrón de
            # desplazamientos sigue donde iba (diag-0323 clicaba
            # el mismo punto en cada sesión y abandonaba)
            self._mineria_mouse_esperado = None
            self._mineria_prev_frame = None
            self._mineria_sin_respuesta = 0
            # primera recogida al primer escaneo; luego cada 10 s
            self._mineria_recogida_proxima = ahora
            permitidas = self._actividades_permitidas()
            primero = (min(permitidas,
                           key=lambda m: self._bloqueo_hasta(m))
                       if permitidas else None)
            _vence_primero = (self._bloqueo_hasta(primero)
                              if primero else 0)
            log("MINERIA_INICIO",
                contexto=getattr(
                    self, "_contexto_clave_actual", None),
                recurso=getattr(self, "_recurso_actual", None),
                hacer=self._hacer(),
                minara_s=(round(_vence_primero - ahora)
                          if _vence_primero > ahora else None),
                hasta_que_venza=primero,
                tiempo_confirmado=bool(
                    primero
                    and primero in self.cooldown_tiempo_confirmado),
                intervalo_ctrl_s=self._ctrl_intervalo,
                nota=("solo minar marcado: minería continua"
                      if not permitidas else
                      "actividades marcadas en cooldown: mino con "
                      "Ctrl derecho y recojo minerales hasta que "
                      "venza la primera"))
            self._activar_ventana_juego()
            if frame is not None and not self._mineria_inv_abierto:
                self._contexto_actualizar(frame, ahora=ahora)
            if self._contexto_clave_actual and \
                    self._mineria_necesita_calibracion():
                self._mineria_cal_iniciar(ahora)
        if ahora < self._mineria_pausa_hasta:
            return True  # Jose movió el mouse: pausa breve, no peleo
        if frame is not None:
            self._last_full = frame
            self._releer_banner_programado(ahora)
            t0_min = time.perf_counter()
            self._actualizar_avisos(frame, ahora)
            self._recop_fase("paso_mineria_avisos", t0_min)
        if frame is not None and getattr(self, "_cal", None):
            # cada frame (el bucle captura rápido al calibrar); el
            # tiempo activo no avanza en pausas, el barrido reanuda
            self._mineria_cal_observar(frame, ahora)
        if frame is not None and ahora - self._mineria_ultimo_scan >= 1.2:
            self._mineria_ultimo_scan = ahora
            if self._mineria_mouse_movido():
                self._soltar_ctrl()
                self._mineria_pausa_hasta = ahora + 5.0
                self._mineria_mouse_esperado = None
                log("MINERIA_PAUSA_MOUSE",
                    nota="Jose movió el mouse: pauso la minería 5 s")
                self._set_status("Moviste el mouse: pauso la minería "
                                 "unos segundos y sigo solo.")
                return True
            self._mineria_cerrar_inventario(frame, ahora)
            if not self._mineria_inv_abierto:
                self._contexto_actualizar(frame, ahora=ahora)
            if self._contexto_clave_actual and \
                    not getattr(self, "_cal", None) and \
                    self._mineria_necesita_calibracion():
                self._mineria_cal_iniciar(ahora)
            self._mineria_observar_respuesta(frame, ahora)
            self._actualizar_xp(frame, ahora)
            drops = self._detectar_minerales(frame)
            self._mineria_ultimos_drops = [
                [round(d["x"]), round(d["y"]), d["tipo"]]
                for d in drops]
            # verificar el clic anterior: ¿desapareció ese drop?
            if self._mineria_pendiente:
                # diag-63240a1a: rafaga de recogida, verificar
                # TODOS los clicados, no solo uno.
                _pends = self._mineria_pendiente
                if isinstance(_pends, tuple):
                    _pends = [_pends]
                self._mineria_pendiente = None
                _vistos_spot = set()
                _pends_unicos = []
                for _p in _pends:
                    _sp = _p[3] if len(_p) > 3 else (
                        round(_p[0] / 18), round(_p[1] / 18))
                    if _sp in _vistos_spot:
                        continue
                    _vistos_spot.add(_sp)
                    _pends_unicos.append(_p)
                if not getattr(self,'_mineria_diag_despues',False):
                    self._mineria_diag_despues=True
                    self._queue_annotated(frame,"mineria","mineria-recogida-despues",{"minerales":self._mineria_ultimos_drops})
                for pend in _pends_unicos:
                    px, py = pend[0], pend[1]
                    tipo_pend = pend[2] if len(pend) > 2 else "otro"
                    spot_pend = pend[3] if len(pend) > 3 else None
                    if self._mineria_inv_abierto:
                        log("MINERIA_DROP_SIN_VERIFICAR",
                            nota="inventario abierto: no cuento recogido")
                        self._mineria_pendiente = _pends
                    elif any(abs(d["x"] - px) < 14 and abs(d["y"] - py) < 14
                           for d in drops):
                        log("MINERIA_DROP_SIGUE", pos=[round(px),
                            round(py)],
                            nota="clicado y sigue ahí (o cayó otro en "
                                 "el mismo sitio): reintento con "
                                 "desplazamiento")
                        _int_pend = pend[4] if len(pend) > 4 else 0
                        if _int_pend >= len(MINERIA_DROP_OFFSETS):
                            # Verificado: sigue tras agotar offsets.
                            if spot_pend is not None:
                                self._mineria_sitio_pausa[spot_pend] = (
                                    ahora + MINERIA_DROP_PAUSA_SITIO_S)
                                self._mineria_clics_spot[spot_pend] = 0
                                self._mineria_sitios_no_recogidos.add(
                                    spot_pend)
                            self._mineria_no_recogidos += 1
                            self._perfil_sumar(
                                "drops_no_recogidos")
                            _pf = self._perfil_actual()
                            if _pf is not None:
                                _rec = _pf.setdefault(
                                    "recogida", {})
                                _rec["fallidos"] = int(
                                    _rec.get("fallidos", 0)) + 1
                                _rec["inaccesibles"] = int(
                                    _rec.get(
                                        "inaccesibles", 0)) + 1
                            if len(self._mineria_sitios_no_recogidos) >= 2:
                                self._mineria_recogida_pausa_hasta = (
                                    ahora + 300.0)
                                self._mineria_sitios_no_recogidos = set()
                                log("MINERIA_INVENTARIO_LLENO_SOSPECHA",
                                    nota="2 sitios verificados sin "
                                         "recoger: pauso la recogida "
                                         "5 min, sigo minando con Ctrl")
                                self._set_status(
                                    "Parece inventario lleno: dejo de "
                                    "clicar drops 5 min y sigo minando.")
                            log("MINERIA_NO_RECOGIDO",
                                pos=[round(px), round(py)],
                                nota="verificado tras agotar offsets: "
                                     "pausa de sitio y sigo con otros")
                            if not self._mineria_diag_no_recogido:
                                self._mineria_diag_no_recogido = True
                                self._queue_annotated(
                                    frame, "mineria",
                                    "mineria-drop-no-recogido",
                                    {"minerales":
                                     self._mineria_ultimos_drops})
                    else:
                        self._mineria_recogidos += 1
                        self._perfil_sumar("drops_recogidos")
                        if len(pend) > 5 and pend[5]:
                            if len(pend)<=6 or pend[6]!='candidato_estable':
                                self._aprender_apariencia_drop(
                                    pend[5],
                                    px / max(1, frame.shape[1]),
                                    py / max(1, frame.shape[0]),
                                    pend[6] if len(pend)>6 else 'contorno')
                        self._mineria_sitios_no_recogidos = set()
                        self._mineria_recogida_pausa_hasta = 0.0
                        # ore ganado verificado, por tipo; el sitio
                        # vuelve a cero intentos (diag-0331: un drop
                        # nuevo en el mismo sitio heredaba los
                        # intentos del anterior y acababa en pausa)
                        self._asegurar_cd()
                        stats = self._stats_mineria
                        stats["ores_total"] += 1
                        stats["ores_por_tipo"][tipo_pend] = \
                            stats["ores_por_tipo"].get(tipo_pend, 0) + 1
                        if spot_pend is not None:
                            self._mineria_clics_spot[spot_pend] = 0
                            self._mineria_sitio_pausa.pop(spot_pend, None)
                        log("MINERIA_RECOGIDO", pos=[round(px),
                            round(py)], tipo=tipo_pend,
                            recogidos=self._mineria_recogidos,
                            ores_total=stats["ores_total"],
                            nota="el drop desapareció tras el clic; "
                                 "el conteo bueno de ores sale del "
                                 "aviso abajo a la izquierda")
                        self._marcar_aprendizaje(
                            "drop recogido (%s)" % tipo_pend,
                            "Aprendiendo: recogi un mineral %s."
                            % tipo_pend)
            if drops:
                self._mineria_sin_mineral_desde = ahora
                self._mineria_detectados = max(
                    self._mineria_detectados, len(drops))
                candidatos = []
                for d in drops:
                    spot = (round(d["x"] / 18), round(d["y"] / 18))
                    if ahora < self._mineria_sitio_pausa.get(spot, 0):
                        continue
                    _motivo_z = _motivo_zona_prohibida_mineria(
                        d["x"] - 6, d["y"], frame.shape[1],
                        frame.shape[0],
                        inv_abierto=bool(
                            self._mineria_inv_abierto),
                        panel_chat=getattr(
                            self, "_mineria_panel_chat", False))
                    if _motivo_z:
                        if ahora - getattr(
                                self, "_mineria_zona_log_t",
                                0.0) > 60:
                            self._mineria_zona_log_t = ahora
                            log("MINERIA_DROP_ZONA_PROHIBIDA",
                                pos=[round(d["x"]),
                                     round(d["y"])],
                                motivo=_motivo_z,
                                nota="no clico ahi: chat/"
                                     "portal/HUD/panel")
                        continue
                    candidatos.append(
                        (self._mineria_clics_spot.get(spot, 0),
                         d["x"], spot, d))
                if candidatos and ahora < getattr(
                        self, "_mineria_recogida_pausa_hasta", 0.0):
                    # Inventario probablemente lleno (Jose: deja de
                    # poder recoger items): no insistir clicando
                    # drops; seguir minando con Ctrl y reintentar
                    # la recogida cuando venza la pausa.
                    if ahora - getattr(
                            self, "_mineria_recogida_espera_log_t",
                            0.0) >= 60:
                        self._mineria_recogida_espera_log_t = ahora
                        log("MINERIA_RECOGIDA_PAUSA_INVENTARIO",
                            visibles=len(drops),
                            reintenta_en_s=round(
                                self._mineria_recogida_pausa_hasta
                                - ahora),
                            nota="sospecha inventario lleno: sigo "
                                 "minando sin clicar drops")
                elif candidatos and ahora >= getattr(
                        self, "_mineria_recogida_proxima", 0.0):
                    # Recogida cada 10 s intercalada: un clic y a
                    # seguir minando; el horario del Ctrl NO se
                    # reinicia ni se pausa por recoger.
                    # diag-63240a1a Jose: dejaba varios ores
                    # tirados: recogia 1 cada 10 s habiendo 3
                    # visibles. Ahora rafaga: todos los
                    # visibles en la recogida de los 10 s.
                    candidatos.sort(key=lambda c: (c[0], 0 if c[3].get('fuente') in ('contorno','temporal_nuevo','apariencia_aprendida') else 1, -c[3]['y'], c[1]))
                    candidatos = _mineria_rafaga_sin_duplicados(
                        candidatos)
                    self._mineria_recogida_proxima = (
                        ahora + _frecuencia_recogida_s(
                            len(drops),
                            self._mineria_no_recogidos))
                    if not getattr(self,'_mineria_diag_antes',False):
                        self._mineria_diag_antes=True
                        self._queue_annotated(frame,"mineria","mineria-recogida-antes",{"minerales":self._mineria_ultimos_drops,"descartes":getattr(self,'_drops_descartes',[])[:12]})
                    _pendientes = []
                    for intentos, _x, spot, mineral in candidatos[:12]:
                        if intentos == 0:
                            self._mineria_vistos += 1
                        ox, oy = MINERIA_DROP_OFFSETS[
                            min(intentos, len(MINERIA_DROP_OFFSETS) - 1)]
                        cx, cy = mineral["x"] + ox, mineral["y"] + oy
                        self._mineria_clics_spot[spot] = intentos + 1
                        log("MINERIA_MINERAL", tipo=mineral["tipo"],
                            pos=[round(cx), round(cy)],
                            drop=[round(mineral["x"]),
                                  round(mineral["y"])],
                            visibles=len(drops), intento=intentos + 1,
                            confianza=mineral["confianza"],
                            fuente=mineral.get("fuente"),
                            nota="recogida cada %.0f s: clic y sigo "
                                 "con Ctrl a su ritmo, sin pausar la "
                                 "mineria" % MINERIA_RECOGIDA_CADA_S)
                        clic_ok = True
                        if not self._es_prueba():
                            _pos, pantalla = self._click(
                                (cx, cy), espera_mouse=0.12, duracion=0.09)
                            if pantalla is None:
                                clic_ok = False
                                log("MINERIA_RECOGIDA_SIN_CLIC",
                                    pos=[round(cx), round(cy)],
                                    nota="clic de recogida no salio; "
                                         "sigo minando con Ctrl y "
                                         "reintento en la proxima "
                                         "recogida")
                            else:
                                self._mineria_mouse_esperado = pantalla
                        if clic_ok:
                            _pendientes.append((
                                mineral["x"], mineral["y"],
                                mineral.get("tipo", "otro"), spot,
                                intentos + 1,
                                mineral.get("descriptor"), mineral.get('fuente')))
                            self._mineria_clics += 1
                            if getattr(self, "_cal", None):
                                self._cal["clics_mineral"] += 1
                                self._cal.setdefault(
                                    "clics_t", []).append(
                                        self._cal["t_activo"])
                            # No-recogido/inventario-lleno se decide
                            # al verificar el proximo scan, no aqui.
                        # sin return: cae al Ctrl de abajo en este
                        # mismo paso si ya toca
                    if _pendientes:
                        self._mineria_pendiente = _pendientes
                elif candidatos:
                    if ahora - getattr(
                            self, "_mineria_recogida_espera_log_t",
                            0.0) >= MINERIA_RECOGIDA_CADA_S:
                        self._mineria_recogida_espera_log_t = ahora
                        log("MINERIA_RECOGIDA_ESPERA",
                            visibles=len(drops),
                            recogida_en_s=round(
                                self._mineria_recogida_proxima
                                - ahora, 1),
                            nota="drops esperando la recogida de "
                                 "los 10 s; el Ctrl sigue a su "
                                 "ritmo")
                elif drops:
                    log("MINERIA_DROPS_EN_PAUSA", visibles=len(drops),
                        nota="drops visibles pero sus sitios están "
                             "en pausa tras fallar: solo Ctrl por "
                             "ahora")
            else:
                if ahora - self._mineria_ultimo_log_sin > 30:
                    self._mineria_ultimo_log_sin = ahora
                    log("MINERIA_SIN_DROPS",
                        mejor_confianza_plantilla=(
                            self._mineria_mejor_conf),
                        umbral=MINERAL_UMBRAL,
                        nota="sin drops visibles que recoger: "
                             "sigo con Ctrl (no es un fallo)")
                if ahora - self._mineria_sin_mineral_desde > 60 \
                        and self._mineria_detectados == 0 \
                        and not self._mineria_diag_sin_mineral:
                    self._mineria_diag_sin_mineral = True
                    self._queue_annotated(frame, "mineria",
                                          "mineria-sin-mineral",
                                          {"mejor_confianza":
                                           self._mineria_mejor_conf})
                    self._auto_diag("mineria-sin-mineral")
                    log("MINERIA_SIN_MINERAL_DIAG",
                        nota="60 s minando sin detectar minerales: "
                             "captura y diagnóstico para calibrar")
        if ahora >= self._ctrl_proximo:
            self._mineria_sin_foco = (
                os.name == "nt" and not self._ventana_enfocada())
            if self._presionar_ctrl_derecho(ahora):
                if getattr(self, "_cal", None) and self._cal[
                        "fase"] in ("barrido", "localizar"):
                    self._cal["pulsaciones"] += 1
                    self._cal.setdefault(
                        "pulsaciones_t", []).append(
                            self._cal["t_activo"])
                self._ctrl_proximo = ahora + self._ctrl_intervalo
            else:
                self._ctrl_proximo = ahora + 2.0  # sin foco: reintento
        return True


    def _leer_xp(self, frame):
        """XP de minería desde la barra inferior (capturas reales:
        «8885/13763» junto a MINING Lv.18). Glifos cosechados de
        los números HP/MP de la misma barra; faltan 0 y 9, así
        que si el número los trae puede no leer y se dice honesto
        (queda la fracción de barra). Devuelve dict o None."""
        H, W = frame.shape[:2]
        if W != 960:
            norm = cv2.resize(frame, (960, max(2, int(960 * H / W))),
                              interpolation=cv2.INTER_AREA
                              if W > 960 else cv2.INTER_LINEAR)
        else:
            norm = frame
        Hn = norm.shape[0]
        # barra XP: fila inferior de la barra, números centrados
        # ~x240-320/960. Anclada al botón ITEMS: con bandas
        # negras la barra no está al fondo (diag-0b326e).
        cy = self._items_cy(frame)
        cy_n = int(cy * 960 / W) if cy else Hn - 28
        y0 = max(0, cy_n + 13)
        zona = norm[y0:min(Hn, cy_n + 27),
                    int(960 * 0.20):int(960 * 0.42)]
        blanco = (zona.min(axis=2) > 200).astype(np.uint8) * 255
        glifos = self._cargar_glifos("xp")
        hallazgos = []
        for digito, lista in glifos.items():
            for tpl in lista:
                if tpl.shape[0] >= blanco.shape[0] \
                        or tpl.shape[1] >= blanco.shape[1]:
                    continue
                r = cv2.matchTemplate(blanco, tpl,
                                      cv2.TM_CCOEFF_NORMED)
                ys, xs = np.where(r >= 0.82)
                for x, y in zip(xs, ys):
                    hallazgos.append((float(r[y, x]), digito,
                                      int(x), int(y)))
        ruta_slash = os.path.join(BASE, "plantillas",
                                  "digito-xp-slash.png")
        if os.path.exists(ruta_slash):
            tpl = cv2.imread(ruta_slash, cv2.IMREAD_GRAYSCALE)
            if tpl is not None and tpl.shape[0] < blanco.shape[0]:
                r = cv2.matchTemplate(blanco, tpl,
                                      cv2.TM_CCOEFF_NORMED)
                ys, xs = np.where(r >= 0.82)
                for x, y in zip(xs, ys):
                    hallazgos.append((float(r[y, x]), "/",
                                      int(x), int(y)))
        hallazgos.sort(reverse=True)
        elegidos = []
        for h in hallazgos:
            if any(abs(h[2] - e[2]) < 5 and abs(h[3] - e[3]) < 5
                   for e in elegidos):
                continue
            elegidos.append(h)
        elegidos.sort(key=lambda h: h[2])
        # secuencia con espaciado de dígito (~8 px a 960); el '/'
        # compite como token (antes se leía como un 7 falso)
        texto, prev_x = "", None
        for conf, digito, x, y in elegidos:
            if prev_x is not None and x - prev_x > 11 \
                    and "/" not in texto:
                texto += "/"
            texto += digito
            prev_x = x
        # fracción de barra llena (relleno morado/azul claro)
        barra = norm[max(0, cy_n + 14):min(Hn, cy_n + 26),
                     int(960 * 0.175):int(960 * 0.405)]
        frac = None
        if barra.size:
            relleno = ((barra[:, :, 2] > 140)
                       & (barra[:, :, 0] > 90)
                       & (barra[:, :, 1] < 225))
            cols = relleno.mean(axis=0) > 0.2
            if cols.any():
                frac = round(float(np.where(cols)[0].max() + 1)
                             / len(cols), 3)
        m = re.fullmatch(r"(\d{1,7})/(\d{1,7})", texto)
        if not m:
            return {"texto": texto or None, "barra_frac": frac}
        actual, total = int(m.group(1)), int(m.group(2))
        if not (0 <= actual <= total and total >= 100):
            return {"texto": texto, "barra_frac": frac}
        return {"actual": actual, "total": total, "texto": texto,
                "barra_frac": frac}

    # ---------- avisos abajo a la izquierda (+N EXP / +N ORE) ----------
    _AVISO_CARACTERES = "+12368EGLOPRDX"
    def _plantillas_aviso(self):
        cache = getattr(self, "_aviso_tpl", None)
        if cache is None:
            cache = {}
            for ch in self._AVISO_CARACTERES:
                nombre = "aviso-mas" if ch == "+" else "aviso-" + ch
                ruta = os.path.join(BASE, "plantillas",
                                    nombre + ".png")
                img = cv2.imread(ruta, cv2.IMREAD_GRAYSCALE)
                if img is not None:
                    cache[ch] = img > 127
            # caracteres aprendidos por OCR en sesiones pasadas
            for ch, bmp in (self.cfg.get(
                    "aviso_caracteres_aprendidos") or {}).items():
                try:
                    cache[ch] = np.array(bmp, dtype=bool)
                except Exception:
                    pass
            self._aviso_tpl = cache
        return cache

    def _avisos_por_plantilla(self, blanco):
        """Avisos por template-match nativo sobre la zona blanca.
        Devuelve (avisos, lineas_crudas)."""
        tpl = self._plantillas_aviso()
        hallazgos = []
        for ch, t in tpl.items():
            tt = t.astype(np.uint8) * 255
            if tt.shape[0] >= blanco.shape[0] \
                    or tt.shape[1] >= blanco.shape[1]:
                continue
            r = cv2.matchTemplate(blanco, tt,
                                  cv2.TM_CCOEFF_NORMED)
            ys, xs = np.where(r >= 0.85)
            for x, y in zip(xs, ys):
                hallazgos.append((float(r[y, x]), ch,
                                  int(x), int(y)))
        hallazgos.sort(reverse=True)
        elegidos = []
        for h in hallazgos:
            if any(abs(h[2] - e[2]) < 5 and abs(h[3] - e[3]) < 5
                   for e in elegidos):
                continue
            elegidos.append(h)
        lineas = []
        for h in sorted(elegidos, key=lambda h: (h[3], h[2])):
            for linea in lineas:
                if abs(h[3] - linea[0][3]) <= 4:
                    linea.append(h)
                    break
            else:
                lineas.append([h])
        avisos, crudas = [], []
        for linea in lineas:
            linea.sort(key=lambda h: h[2])
            texto = "".join(h[1] for h in linea)
            if len(texto) < 4:
                continue
            crudas.append(texto)
            m = re.fullmatch(r"\+(\d+)EXP", texto)
            if m:
                avisos.append({"tipo": "EXP",
                               "cantidad": int(m.group(1)),
                               "texto": texto})
                continue
            m = re.fullmatch(
                r"\+(\d+)([A-Z]+)(ORE|LOG|LOGS|FIBRES|FIBERS|"
                r"ROLLS|HIVE|LEAVES)", texto)
            if m:
                avisos.append({
                    "tipo": _normalizar_tipo_recurso(
                        m.group(2) + " " + m.group(3)),
                    "cantidad": int(m.group(1)), "texto": texto})
        return avisos, crudas

    def _zona_avisos_rect(self, frame):
        """Única ROI de avisos: lector, evidencia y OCR usan la
        misma. diag-33: la anotación/OCR usaban 0.78H fijo y
        con bandas negras caían bajo el HUD."""
        H, W = frame.shape[:2]
        cy = self._items_cy(frame)
        if cy:
            esc_w = W / 960.0
            bar_top = cy - 32 * esc_w
            y0 = max(0, int(bar_top - 135 * esc_w))
            y1 = max(y0 + 10, int(bar_top - 2))
        else:
            y0, y1 = int(H * 0.78), int(H * 0.905)
        return 0, y0, int(W * 0.17), y1

    def _leer_avisos(self, frame):
        """Lee las lineas '+23 EXP' / '+1 GOLD ORE' de abajo a la
        izquierda por glifos (plantillas de las capturas reales
        de Jose). Devuelve (avisos, lineas_crudas, desconocidos).
        Escala: se normaliza la zona a 960 de ancho."""
        H, W = frame.shape[:2]
        x0, y0, x1, y1 = self._zona_avisos_rect(frame)
        zona = frame[y0:y1, x0:x1]
        if abs(W - 960) > 40:
            esc = 960.0 / W
            zona = cv2.resize(zona, None, fx=esc, fy=esc,
                              interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(zona, cv2.COLOR_RGB2HSV)
        blanco = cv2.inRange(hsv, np.array([0, 0, 200]),
                             np.array([180, 60, 255]))
        # diag-f601: por componentes el aviso salia "+??L???E"
        # (glifos 7x10 vs plantillas 9x7 y el "+1" pegado al
        # icono de chat). Por template-match a tamano nativo
        # lee "+1 GOLD ORE" exacto (conf 1.0). Es la via
        # principal; componentes/OCR quedan de respaldo para
        # caracteres sin plantilla (0/4/7/9 en EXP).
        avisos_tpl, crudas_tpl = self._avisos_por_plantilla(blanco)
        comps = [c for c in _components(blanco)
                 if 5 <= c["w"] <= 9 and 6 <= c["h"] <= 10
                 and c["area"] >= 15 and c["x"] <= 130]
        lineas = []
        for c in sorted(comps, key=lambda c: (c["y"], c["x"])):
            for linea in lineas:
                if abs(c["y"] - linea[0]["y"]) <= 4:
                    linea.append(c)
                    break
            else:
                lineas.append([c])
        tpl = self._plantillas_aviso()
        avisos, crudas, desconocidos = [], [], []
        for linea in lineas:
            linea.sort(key=lambda c: c["x"])
            texto = ""
            for c in linea:
                bmp = blanco[c["y"]:c["y"] + c["h"],
                             c["x"]:c["x"] + c["w"]] > 0
                mejor, mejor_d, segundo_d = "?", 1.0, 1.0
                for ch, t in tpl.items():
                    if t.shape != bmp.shape:
                        t2 = cv2.resize(
                            t.astype(np.uint8),
                            (bmp.shape[1], bmp.shape[0]),
                            interpolation=cv2.INTER_NEAREST) > 0
                    else:
                        t2 = t
                    d = float((t2 != bmp).mean())
                    if d < mejor_d:
                        segundo_d = mejor_d
                        mejor, mejor_d = ch, d
                    elif d < segundo_d:
                        segundo_d = d
                if mejor_d > 0.30 or segundo_d - mejor_d < 0.04:
                    desconocidos.append(
                        {"bitmap": bmp, "linea_y": linea[0]["y"],
                         "pos": len(texto)})
                    texto += "?"
                else:
                    texto += mejor
            crudas.append(texto)
            m = re.fullmatch(r"\+(\d+)EXP", texto)
            if m:
                avisos.append({"tipo": "EXP",
                               "cantidad": int(m.group(1)),
                               "texto": texto})
                continue
            m = re.fullmatch(
                r"\+(\d+)([A-Z]+)(ORE|LOG|LOGS)", texto)
            if m:
                avisos.append({
                    "tipo": _normalizar_tipo_recurso(
                        m.group(2) + " " + m.group(3)),
                    "cantidad": int(m.group(1)), "texto": texto})
        if avisos_tpl:
            tipos_tpl = {a["tipo"] for a in avisos_tpl}
            avisos = avisos_tpl + [a for a in avisos
                                   if a["tipo"] not in tipos_tpl]
            crudas = crudas_tpl + [c for c in crudas
                                   if c not in crudas_tpl]
            # si la plantilla ya leyo el aviso, los "?" del
            # respaldo no disparan OCR ni capturas de fallo.
            # EXCEPCION minar/talar: una linea +N...LOG/ORE con
            # letras sin plantilla (OAK/BIRCH: A/K/B/I/H no
            # estan) debe llegar al OCR para contar el log y
            # aprender esos glifos; antes EXP leido los borraba.
            lineas_recurso = {i for i, c in enumerate(crudas)
                              if "?" in c and any(
                                  suf in c for suf in _RECURSO_SUFIJOS)}
            if lineas_recurso:
                ys = []
                for linea in lineas:
                    ys.append(linea[0]["y"])
                desconocidos = [
                    d for d in desconocidos
                    if any(abs(d["linea_y"] - ys[i]) <= 4
                           for i in lineas_recurso
                           if i < len(ys))]
            else:
                desconocidos = []
        return avisos, crudas, desconocidos

    def _aplicar_avisos(self, avisos, fuente, ahora):
        """Suma solo lo nuevo, con lock anti doble conteo."""
        with _estado_lock:
            return self._aplicar_avisos_locked(avisos, fuente, ahora)

    def _aplicar_avisos_locked(self, avisos, fuente, ahora):
        stats = self._stats_mineria
        actuales = {}
        for a in avisos:
            actuales.setdefault(a["tipo"], []).append(
                a["cantidad"])
        deltas = _delta_avisos(stats.get("avisos_previos") or {},
                               actuales)
        stats["avisos_previos"] = actuales
        stats["_avisos_aplicado_t"] = ahora
        if avisos:
            stats["avisos_leidos"] = stats.get(
                "avisos_leidos", 0) + 1
        for tipo, delta in deltas.items():
            if tipo == "EXP":
                self._perfil_sumar("xp_total", delta)
                self._estrategia_sumar("xp", delta)
                fam_xp = _familia_recurso(getattr(
                    self, "_recurso_actual", None))
                if fam_xp in ("minar", "talar"):
                    pf = stats.setdefault("por_familia", {}) \
                        .setdefault(fam_xp, {"recursos": 0,
                                             "xp": 0,
                                             "por_tipo": {}})
                    pf["xp"] += delta
                stats["xp_avisos_total"] = stats.get(
                    "xp_avisos_total", 0) + delta
                muestras = stats.setdefault(
                    "xp_por_golpe_muestras", [])
                if 0 < delta <= 500:
                    muestras.append(delta)
                    del muestras[:-40]
            else:
                # aviso de recurso: ore o log. Identifica el
                # contexto (lugar+recurso) y suma a su perfil;
                # la tabla de calibracion de otro lugar no se
                # contamina con este.
                self._contexto_actualizar(recurso=tipo,
                                          ahora=ahora)
                self._perfil_sumar("recursos_total", delta)
                perfil = self._perfil_actual()
                if perfil is not None:
                    por_tipo_p = perfil.setdefault(
                        "recursos_por_tipo", {})
                    por_tipo_p[tipo] = \
                        por_tipo_p.get(tipo, 0) + delta
                fam = _familia_recurso(tipo)
                pf = stats.setdefault("por_familia", {}) \
                    .setdefault(fam, {"recursos": 0, "xp": 0,
                                      "por_tipo": {}})
                pf["recursos"] += delta
                pf["por_tipo"][tipo] = pf["por_tipo"].get(
                    tipo, 0) + delta
                self._estrategia_sumar("recursos", delta)
                stats["ores_avisos_total"] = stats.get(
                    "ores_avisos_total", 0) + delta
                por_tipo = stats.setdefault(
                    "ores_avisos_por_tipo", {})
                por_tipo[tipo] = por_tipo.get(tipo, 0) + delta
            stats.setdefault("avisos_recientes", []).append({
                "hora": datetime.datetime.fromtimestamp(
                    ahora).strftime("%H:%M:%S"),
                "tipo": tipo, "sumado": delta, "fuente": fuente,
                "visibles": actuales.get(tipo, [])})
            del stats["avisos_recientes"][:-30]
            log("AVISO_MINERIA", tipo=tipo, sumado=delta,
                fuente=fuente,
                ores_total=stats.get("ores_avisos_total", 0),
                xp_total=stats.get("xp_avisos_total", 0),
                nota="leido del aviso abajo a la izquierda")
            self._marcar_aprendizaje(
                "aviso de mineria leido (%s +%d)" % (tipo, delta),
                "Aprendiendo: lei +%d %s abajo a la izquierda; "
                "llevo %d ores y %d XP desde que empece."
                % (delta, tipo,
                   stats.get("ores_avisos_total", 0),
                   stats.get("xp_avisos_total", 0)))
        return deltas

    def _actualizar_avisos(self, frame, ahora):
        if ahora - getattr(self, "_avisos_ultimo", 0) < 0.4:
            return
        self._avisos_ultimo = ahora
        t0_av = time.perf_counter()
        avisos, crudas, desconocidos = self._leer_avisos(frame)
        self._recop_fase("mineria_avisos", t0_av)
        if crudas or desconocidos:
            self._recop_serie("serie_avisos", {
                "t": round(ahora, 3), "crudas": crudas,
                "avisos": avisos,
                "desconocidos": len(desconocidos)}, 400,
                modulo="mineria")
        # recopilacion de evidencia sin pasos extra para Jose:
        # captura anotada de la zona de avisos la primera vez
        # que se ven y cuando hay un caracter desconocido
        if (avisos and not getattr(
                self, "_avisos_captura_hecha", None)) or (
                desconocidos and ahora - getattr(
                    self, "_avisos_captura_desc_t", 0) > 120):
            self._avisos_captura_hecha = True
            self._avisos_captura_desc_t = ahora
            self._queue_annotated(
                frame, "mineria", "mineria-avisos-abajo-izquierda",
                {"zona_calibracion": list(
                    self._zona_avisos_rect(frame)),
                 "texto_zona": "avisos +EXP/+ORE: "
                               + ", ".join(crudas)})
            log("EVIDENCIA_AVISO", lineas=crudas,
                desconocidos=len(desconocidos),
                nota="captura de la zona de avisos para "
                     "verificar la lectura sin pedir pasos")
        # Aplicar siempre: limpiar previos tambien con
        # desconocidos, o el aviso que vuelve cuenta 0.
        self._aplicar_avisos(avisos, "glifos", ahora)
        if desconocidos:
            self._ocr_avisos_async(frame, crudas, desconocidos,
                                   ahora)

    def _ocr_avisos_async(self, frame, crudas, desconocidos,
                          ahora):
        """Caracter sin plantilla (digito 0/4/5/7/9 u otro ore):
        OCR de Windows en hilo aparte, parsea los avisos y de
        paso etiqueta los glifos desconocidos para la proxima."""
        if getattr(self, "_ocr_avisos_pendiente", None):
            return
        if ahora - getattr(self, "_ocr_avisos_ultimo", 0) < 6:
            return
        self._ocr_avisos_ultimo = ahora
        self._ocr_avisos_pendiente = True
        x0, y0, x1, y1 = self._zona_avisos_rect(frame)
        copia = frame[y0:y1, x0:x1].copy()
        def _hilo():
            try:
                texto = self._ocr_windows(copia, forzar=True)
                avisos = _parsear_avisos_texto(texto or "")
                with _estado_lock:
                    aplicado_despues = (self._stats_mineria.get(
                        "_avisos_aplicado_t", 0) > ahora + 0.01)
                    if avisos and not aplicado_despues:
                        self._aplicar_avisos_locked(
                            avisos, "ocr", time.time())
                        log("AVISOS_OCR", texto=texto,
                            avisos=avisos)
                # etiquetar glifos: lineas OCR con la misma
                # longitud que la linea de glifos con '?'
                lineas_ocr = [re.sub(r"[^A-Z0-9+]", "",
                                     l.upper())
                              for l in (texto or "").splitlines()]
                aprendidos = dict(self.cfg.get(
                    "aviso_caracteres_aprendidos") or {})
                for d in desconocidos:
                    for cruda, ocr in zip(crudas, lineas_ocr):
                        if len(cruda) == len(ocr) \
                                and d["pos"] < len(cruda) \
                                and cruda[d["pos"]] == "?" \
                                and all(a == "?" or a == b for a, b in zip(cruda, ocr)):
                            ch = ocr[d["pos"]]
                            if ch not in aprendidos:
                                aprendidos[ch] = d[
                                    "bitmap"].astype(int).tolist()
                                log("AVISO_CARACTER_APRENDIDO",
                                    caracter=ch,
                                    nota="etiquetado por OCR")
                if aprendidos != (self.cfg.get(
                        "aviso_caracteres_aprendidos") or {}):
                    self.cfg["aviso_caracteres_aprendidos"] = \
                        aprendidos
                    self._aviso_tpl = None
                    self._persistir()
            except Exception:
                log_error("OCR avisos async")
            finally:
                self._ocr_avisos_pendiente = None
        threading.Thread(target=_hilo, daemon=True).start()

    def _actualizar_xp(self, frame, ahora):
        """Lee la XP y acumula la ganada desde F8 (con subida de
        nivel: suma lo que faltaba del nivel anterior). Lecturas
        que bajan sin cambiar el total se descartan como error."""
        self._asegurar_cd()
        stats = self._stats_mineria
        if ahora - stats.get("_xp_ultimo_intento", 0) < 5:
            return
        stats["_xp_ultimo_intento"] = ahora
        t0_xp = time.perf_counter()
        lectura = self._leer_xp(frame)
        self._recop_fase("mineria_xp", t0_xp)
        self._recop_serie("serie_xp", {
            "t": round(ahora, 3),
            "lectura": {k: lectura.get(k) for k in (
                "actual", "total", "barra_frac", "texto")
                if k in lectura},
            "aceptada": bool(lectura.get("actual") is not None),
            "motivo_descarte": (None if lectura.get("actual")
                                is not None else
                                "texto_xp_no_cuadra")}, 200,
            modulo="mineria")
        if lectura.get("barra_frac") is not None:
            stats["xp_barra_frac"] = lectura["barra_frac"]
        if "actual" not in lectura:
            stats["xp_fallos"] += 1
            self._ocr_xp_async(frame, ahora)
            if stats["xp_fallos"] in (1, 10, 50):
                log("XP_MINERIA_SIN_LEER", texto=lectura.get("texto"),
                    barra_frac=lectura.get("barra_frac"),
                    nota="número de XP no legible por glifos "
                         "(puede traer 0/9 aún sin plantilla); "
                         "muestro la barra y dejo evidencia")
                self._queue_annotated(frame, "mineria",
                                      "mineria-xp-sin-leer", {})
            return
        self._aplicar_lectura_xp(lectura)

    def _aplicar_lectura_xp(self, lectura):
        with _estado_lock:
            return self._aplicar_lectura_xp_locked(lectura)

    def _aplicar_lectura_xp_locked(self, lectura):
        stats = self._stats_mineria
        actual, total = lectura["actual"], lectura["total"]
        stats["xp_lecturas"] += 1
        if stats["xp_inicial"] is None:
            stats["xp_inicial"] = actual
            stats["xp_ganada_barra"] = 0
        elif total != stats["xp_total_nivel"] \
                and actual < (stats["xp_actual"] or 0):
            # subió de nivel entre lecturas
            stats["xp_ganada_barra"] = (stats["xp_ganada_barra"] or 0) + max(
                0, (stats["xp_total_nivel"] or total)
                - (stats["xp_actual"] or 0)) + actual
        elif actual >= (stats["xp_actual"] or 0):
            stats["xp_ganada_barra"] = (stats["xp_ganada_barra"] or 0) + (
                actual - (stats["xp_actual"] or actual))
        else:
            stats["xp_fallos"] += 1
            log("XP_MINERIA_DESCARTADA", lectura=lectura,
                anterior=stats["xp_actual"],
                nota="bajó sin cambiar el total: probable error "
                     "de lectura, no la cuento")
            return
        stats["xp_actual"] = actual
        stats["xp_total_nivel"] = total
        stats["xp_ultima_lectura"] = lectura["texto"]
        log("XP_MINERIA", xp=lectura["texto"],
            ganada_desde_inicio=stats["xp_ganada_barra"],
            barra_frac=lectura.get("barra_frac"))

    def _ocr_xp_async(self, frame, ahora):
        """Respaldo OCR para la XP cuando trae dígitos sin
        plantilla (0/9): hilo aparte, parsea el último N/N de la
        barra inferior y lo aplica como lectura."""
        if getattr(self, "_ocr_xp_pendiente", None):
            return
        if ahora - getattr(self, "_ocr_xp_ultimo", 0) < 30:
            return
        self._ocr_xp_ultimo = ahora
        self._ocr_xp_pendiente = True
        H, W = frame.shape[:2]
        cy = self._items_cy(frame)
        y0 = max(0, int(cy - 40 * W / 960.0)) if cy \
            else int(H * 0.86)
        copia = frame[y0:H, :int(W * 0.45)].copy()
        def _hilo():
            try:
                texto = self._ocr_windows(copia, forzar=True)
                pares = [(int(a), int(b)) for a, b in re.findall(
                    r"(\d{1,7})\s*/\s*(\d{1,7})", texto or "")]
                _total_conocido = self._stats_mineria.get(
                    "xp_total_nivel")
                pares = [(a, b) for a, b in pares
                         if 0 <= a <= b and b >= 200
                         and not (a == b and b < 1000)
                         and (_total_conocido in (None, b)
                              or a < b)]
                if pares:
                    actual, total = pares[-1]
                    if True:
                        stats = self._stats_mineria
                        stats["_xp_ultimo_intento"] = 0
                        # aplicar reusando la lógica de ganada
                        lectura = {"actual": actual, "total": total,
                                   "texto": "%d/%d" % (actual, total),
                                   "barra_frac": stats.get(
                                       "xp_barra_frac")}
                        self._aplicar_lectura_xp(lectura)
                        log("XP_MINERIA_OCR", xp=lectura["texto"],
                            nota="leída por OCR de Windows "
                                 "(dígitos sin plantilla)")
            except Exception:
                log_error("OCR XP async")
            finally:
                self._ocr_xp_pendiente = None
        threading.Thread(target=_hilo, daemon=True).start()

    def _auto_diag(self, motivo):
        if self._enviando():
            return
        self._recop_congelar("fallo_" + str(motivo),
                             {"motivo": motivo},
                             min_intervalo_s=20.0)
        return self._auto_diag_real(motivo)

    def _auto_diag_real(self, motivo):
        # Máximo 1 diagnóstico automático por motivo por corrida
        # (diag-0236: 7 zips de la misma corrida, 3 motivos repetidos).
        # El manual del botón no pasa por aquí. Se reinicia con F8.
        motivos = getattr(self, "_diag_motivos_corrida", None)
        if motivos is None:
            motivos = self._diag_motivos_corrida = set()
        if motivo in motivos:
            if motivo not in getattr(self, "_diag_omitido_log", set()):
                self._diag_omitido_log = getattr(
                    self, "_diag_omitido_log", set()) | {motivo}
                log("DIAGNOSTICO_OMITIDO_REPETIDO", motivo=motivo,
                    nota="ya se generó uno de este motivo en esta "
                         "corrida; no genero otro igual")
            return
        if self._diag_episodio:
            return
        motivos.add(motivo)
        self._diag_episodio = True
        log("DIAGNOSTICO_AUTOMATICO", motivo=motivo, estado=self.estado)
        threading.Thread(target=lambda: self.create_diagnostic(motivo, automatico=True),
                         daemon=True).start()

    def _template(self, nombre):
        if not hasattr(self, "_templates"):
            self._templates = {}
        if nombre not in self._templates:
            ruta = os.path.join(BASE, "plantillas", nombre + ".png")
            img = cv2.imread(ruta)
            self._templates[nombre] = (cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
                                       if img is not None else None)
            if img is None:
                log("PLANTILLA_FALTA", nombre=nombre, ruta=ruta)
        return self._templates[nombre]

    def _buscar_plantilla(self, frame, nombre, umbral=0.72, zona_x=(0.35, 1.0),
                          zona_y=(0.0, 1.0)):
        """Template matching multiescala (plantillas a 1920 de ancho).
        Devuelve (cx, cy, confianza, escala) en píxeles de pantalla o None."""
        tpl = self._template(nombre)
        if tpl is None:
            return None
        H, W = frame.shape[:2]
        x0, x1 = int(W * zona_x[0]), int(W * zona_x[1])
        y0, y1 = int(H * zona_y[0]), int(H * zona_y[1])
        zona = cv2.GaussianBlur(frame[y0:y1, x0:x1], (3, 3), 0)
        base = W / 1920.0
        mejor = None
        for f in (0.65, 0.75, 0.85, 0.95, 1.0, 1.1, 1.25, 1.4):
            esc = base * f
            t = cv2.resize(tpl, None, fx=esc, fy=esc, interpolation=cv2.INTER_AREA)
            if t.shape[0] >= zona.shape[0] or t.shape[1] >= zona.shape[1]:
                continue
            r = cv2.matchTemplate(zona, cv2.GaussianBlur(t, (3, 3), 0),
                                  cv2.TM_CCOEFF_NORMED)
            _, mx, _, loc = cv2.minMaxLoc(r)
            if mejor is None or mx > mejor[2]:
                mejor = (x0 + loc[0] + t.shape[1] // 2,
                         y0 + loc[1] + t.shape[0] // 2,
                         float(mx), round(float(f), 2))
        if mejor and mejor[2] >= umbral:
            return mejor
        if mejor:
            # diag-f601: 35 lineas iguales en 36 s tapaban la
            # salida; una por plantilla cada 30 s basta
            ahora_pd = time.time()
            ultimo_pd = getattr(self, "_plantilla_debil_t", {})
            if ahora_pd - ultimo_pd.get(nombre, 0) >= 30:
                ultimo_pd[nombre] = ahora_pd
                self._plantilla_debil_t = ultimo_pd
                log("PLANTILLA_DEBIL", nombre=nombre,
                    confianza=f"{mejor[2]:.2f}", umbral=umbral)
        return None

    def _buscar_items(self, frame):
        """Botón ITEMS de la barra inferior. Diag-0b326e: con la
        ventana partida (960x1040) el juego va con bandas negras
        y la barra queda a ~0.74 de la altura, no abajo: buscar
        solo desde 0.80 la dejaba fuera (conf 0.33 en el negro)
        y el programa se detuvo sin jugar con el botón visible
        (conf 0.93 en (584,769) buscando desde 0.45)."""
        hallado = self._buscar_plantilla(
            frame, "items", umbral=0.72,
            zona_x=(0.25, 0.85), zona_y=(0.45, 1.0))
        H, W = frame.shape[:2]
        if hallado:
            self._items_cache = (W, H, hallado[0], hallado[1],
                                 time.time())
        else:
            self._items_cache = (W, H, None, None, time.time())
        return hallado

    def _items_cy(self, frame):
        """Centro Y del botón ITEMS (ancla de la barra inferior)
        con caché por geometría; None si no se ve. La barra no
        siempre está al fondo (bandas negras al partir pantalla),
        así que XP/avisos se anclan aquí y no a fracciones de H."""
        H, W = frame.shape[:2]
        cache = getattr(self, "_items_cache", None)
        if cache and cache[0] == W and cache[1] == H and \
                time.time() - cache[4] < 30:
            return cache[3]
        hallado = self._buscar_items(frame)
        return hallado[1] if hallado else None

    def _ocr_texto(self, frame_rgb, es_banner=False):
        """OCR para leer el banner completo (el lector de plantillas
        solo conoce los dígitos 0,1,3,9). Vía preferida: OCR de
        Windows integrado (Windows.Media.Ocr vía PowerShell, sin
        instalar nada). Fallback: pytesseract si está, y si no, el
        lector de dígitos por plantillas de siempre."""
        if es_banner:
            texto = self._ocr_windows(frame_rgb)
            if texto:
                return texto
        try:
            import pytesseract
            from PIL import Image
            return pytesseract.image_to_string(Image.fromarray(frame_rgb))
        except Exception:
            if not getattr(self, "_ocr_avisado", False):
                self._ocr_avisado = True
                log("OCR_NO_DISPONIBLE", nota="sin pytesseract; banner por "
                    "OCR de Windows o plantillas/temporizador")
            return None

    def _ocr_windows(self, frame_rgb, forzar=False):
        """Windows.Media.Ocr sobre el recorte del banner ampliado y
        en blanco y negro (texto blanco -> negro sobre blanco).
        Devuelve el texto o None; si no está disponible lo anota en
        log/diagnóstico y no se rompe (siguen las plantillas). Con
        freno: no lanza PowerShell en cada frame."""
        self._asegurar_mineria()
        ahora = time.time()
        estado = self._ocr_windows_estado
        if os.name != "nt":
            if not self._ocr_windows_avisado:
                self._ocr_windows_avisado = True
                estado.update({"disponible": False,
                               "motivo": "no es Windows"})
                log("OCR_WINDOWS_NO_DISPONIBLE", motivo="no es Windows",
                    nota="sigo con plantillas de dígitos")
            return None
        if estado.get("disponible") is False \
                and ahora - self._ocr_windows_ultimo < 60:
            return None  # ya falló: reintentar recién al minuto
        if not forzar and ahora - self._ocr_windows_ultimo < 2.0:
            return estado.get("ultimo_texto")  # caché corta anti-spam
        self._ocr_windows_ultimo = ahora
        try:
            from PIL import Image
            gris = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2GRAY)
            bw = np.where(gris > 170, 0, 255).astype(np.uint8)
            bw = cv2.resize(bw, None, fx=3, fy=3,
                            interpolation=cv2.INTER_CUBIC)
            bw = cv2.copyMakeBorder(bw, 24, 24, 24, 24,
                                    cv2.BORDER_CONSTANT, value=255)
            ruta = os.path.join(DATA_DIR, "ocr-banner.png")
            Image.fromarray(bw).save(ruta)
            # diag-0305: en la PC de Jose el OCR falló con excepción
            # en Wait (motor del idioma del perfil sin paquete OCR,
            # es-419). Ahora: motor en-US primero (el banner está en
            # inglés), bitmap convertido a Bgra8 (formato que el OCR
            # acepta seguro) y error interno detallado en el log.
            script = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
try {
  Add-Type -AssemblyName System.Runtime.WindowsRuntime
  $null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
  $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
  $null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
  $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
  $null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
  $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
  function Await($t, $type) { $m = $asTaskGeneric.MakeGenericMethod($type); $n = $m.Invoke($null, @($t)); $n.GetAwaiter().GetResult() }
  $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:IDLEON_OCR_RUTA)) ([Windows.Storage.StorageFile])
  $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
  $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  if ($bitmap.BitmapPixelFormat -ne [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8) {
    $bitmap = [Windows.Graphics.Imaging.SoftwareBitmap]::Convert($bitmap, [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8)
  }
  $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('en-US'))
  if ($null -eq $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
  if ($null -eq $engine) { Write-Output '__OCR_NO_DISPONIBLE__ sin motor OCR (ni en-US ni idioma del perfil)'; exit 2 }
  $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
  Write-Output $result.Text
} catch {
  $e = $_.Exception
  while ($e.InnerException) { $e = $e.InnerException }
  Write-Output ('__OCR_NO_DISPONIBLE__ ' + $e.GetType().Name + ': ' + $e.Message); exit 3
}
"""
            kw = {}
            if hasattr(subprocess, "CREATE_NO_WINDOW"):
                kw["creationflags"] = subprocess.CREATE_NO_WINDOW
            # diag-0323/0331: con -Command los argumentos extra NO
            # llegan a $args en Windows PowerShell: la ruta iba
            # vacía y el OCR moría con «ruta demasiado corta». La
            # ruta va por variable de entorno, que sí llega.
            entorno = dict(os.environ)
            entorno["IDLEON_OCR_RUTA"] = ruta
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive",
                 "-ExecutionPolicy", "Bypass", "-Command", script],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=8, env=entorno, **kw)
            salida = (proc.stdout or "").strip()
            if not salida and proc.returncode == 0:
                # diag-f601: OCR corrio bien pero el recorte no
                # traia texto legible; eso NO es "no disponible"
                # (antes bloqueaba el OCR 60 s y lo reportaba mal)
                estado.update({"disponible": True,
                               "ultimo_texto": "",
                               "cuando": datetime.datetime.now(
                               ).isoformat(timespec="seconds")})
                return None
            if not salida or salida.startswith("__OCR_NO_DISPONIBLE__"):
                motivo = salida.replace("__OCR_NO_DISPONIBLE__", "").strip() \
                    or f"powershell rc={proc.returncode}"
                estado.update({"disponible": False, "motivo": motivo[:200]})
                if not self._ocr_windows_avisado:
                    self._ocr_windows_avisado = True
                    log("OCR_WINDOWS_NO_DISPONIBLE", motivo=motivo[:200],
                        nota="sigo con plantillas de dígitos y espera corta")
                return None
            estado.update({"disponible": True, "ultimo_texto": salida,
                           "cuando": datetime.datetime.now().isoformat(
                               timespec="seconds")})
            log("OCR_WINDOWS_OK", texto=salida.replace("\n", " | ")[:160])
            return salida
        except Exception as e:
            estado.update({"disponible": False,
                           "motivo": f"{type(e).__name__}: {e}"[:200]})
            if not self._ocr_windows_avisado:
                self._ocr_windows_avisado = True
                log("OCR_WINDOWS_NO_DISPONIBLE", motivo=estado["motivo"],
                    nota="sigo con plantillas de dígitos y espera corta")
            return None


    def _cargar_glifos(self, tipo):
        """Plantillas de dígitos cosechadas de capturas reales
        (plantillas/digito-<tipo>-N.png) + aprendidas guardadas en
        calibracion.json. tipo: banner | xp."""
        self._asegurar_cd()
        atributo = "_glifos_" + tipo
        if getattr(self, atributo, None) is not None:
            return getattr(self, atributo)
        glifos = {}
        for d in "0123456789":
            # Plantilla principal + variantes cosechadas de
            # capturas reales (digito-banner-3b.png: el 3 del
            # banner 437 de diag-5401f7c6 se confundía con 8).
            import glob as _glob
            for ruta in sorted(_glob.glob(os.path.join(
                    BASE, "plantillas",
                    "digito-%s-%s*.png" % (tipo, d)))):
                img = cv2.imread(ruta, cv2.IMREAD_GRAYSCALE)
                if img is not None:
                    glifos.setdefault(d, []).append(img)
        aprendidos = (getattr(self, "cfg", {}) or {}).get(
            "digitos_%s_aprendidos" % tipo) or {}
        # diag-66fc80ca: glifos aprendidos con etiqueta
        # corrida en la calibracion de Jose (un 2 guardado
        # como 8, un 7 como 2): el banner Basketball 425 se
        # detectaba pero los segundos no se leian y el item
        # se presionaba en loop. Todo aprendido se valida
        # contra las plantillas de fabrica solas: si de
        # fabrica clasifica como OTRO digito, la etiqueta
        # esta mal y se descarta (y se limpia la calibracion).
        fabrica = {d: list(v) for d, v in glifos.items()}
        saneados, limpios = [], {}
        for d, lista in aprendidos.items():
            for filas in lista:
                try:
                    bmp = np.array([[255 if c == "1" else 0
                                     for c in fila]
                                    for fila in filas], np.uint8)
                    if not bmp.size:
                        continue
                    de_fabrica, conf_fab = _clasificar_glifo(
                        bmp, fabrica)
                    # diag-33: el 6 real estaba guardado como
                    # 7 y el 7 real como 6 (banner 67 leído
                    # 77). Plantillas 6b/7b de esa captura de
                    # fábrica; además, si el mejor candidato
                    # de fábrica es otro dígito con score
                    # >=0.50, la etiqueta no se conserva.
                    candidatos = _candidatos_glifo(bmp, fabrica)
                    if candidatos and candidatos[0][1] >= 0.50 \
                            and candidatos[0][0] != str(d):
                        de_fabrica, conf_fab = candidatos[0]
                    if de_fabrica is not None and \
                            str(de_fabrica) != str(d):
                        saneados.append({
                            "etiqueta": str(d),
                            "de_fabrica": str(de_fabrica),
                            "confianza": conf_fab})
                        continue
                    glifos.setdefault(str(d), []).append(bmp)
                    limpios.setdefault(str(d), []).append(filas)
                except Exception:
                    pass
        if saneados:
            try:
                self.cfg["digitos_%s_aprendidos" % tipo] = limpios
                if all(hasattr(self, a) for a in
                       ("cooldown_hasta", "intentos", "estado")):
                    self._persistir()
            except Exception:
                pass
            log("DIGITOS_APRENDIDOS_SANEADOS", tipo=tipo,
                descartados=saneados,
                nota="glifos aprendidos con etiqueta corrida "
                     "descartados contra plantillas de fabrica; "
                     "plantillas 2b/5b del banner 425 de "
                     "diag-66fc80ca de fabrica")
        setattr(self, atributo, glifos)
        return glifos

    def _olvidar_digito_aprendido(self, tipo, digito):
        """Borra las plantillas aprendidas de un dígito (etiqueta
        mala): quedan solo las de fábrica y se reaprende."""
        clave = "digitos_%s_aprendidos" % tipo
        guardados = self.cfg.get(clave) or {}
        if str(digito) in guardados:
            del guardados[str(digito)]
            self.cfg[clave] = guardados
            setattr(self, "_glifos_" + tipo, None)
            self._persistir()
            log("DIGITO_OLVIDADO", tipo=tipo, digito=digito)
            return True
        return False

    def _guardar_digito_aprendido(self, tipo, digito, bitmap):
        """Guarda un glifo aprendido (máx 3 por dígito, sin
        duplicados). Seguro: si el glifo ya clasifica como OTRO
        dígito con confianza, no se etiqueta (etiqueta dudosa)."""
        glifos = self._cargar_glifos(tipo)
        otro, conf_otro = _clasificar_glifo(bitmap, glifos)
        if otro is not None and str(otro) != str(digito):
            log("DIGITO_ETIQUETA_RECHAZADA", tipo=tipo,
                digito_pedido=digito, clasifica_como=otro,
                confianza=conf_otro,
                nota="el glifo ya parece otro dígito: no lo etiqueto")
            return False
        g = _glifo_norm(bitmap)
        for tpl in glifos.get(digito, []):
            t = _glifo_norm(tpl)
            inter = float(np.minimum(g, t).sum())
            union = float(np.maximum(g, t).sum())
            if union and inter / union > 0.9:
                return False
        glifos.setdefault(digito, []).append(
            (np.asarray(bitmap) > 0).astype(np.uint8) * 255)
        try:
            clave = "digitos_%s_aprendidos" % tipo
            guardados = self.cfg.setdefault(clave, {})
            lista = guardados.setdefault(digito, [])
            if len(lista) < 3:
                lista.append(["".join("1" if v else "0" for v in fila)
                              for fila in (np.asarray(bitmap) > 0)])
                self._persistir()
        except Exception:
            log_error("guardar dígito aprendido")
        self._lectura_cd["aprendidos"] += 1
        self._marcar_aprendizaje(
            "digito aprendido %s=%s" % (tipo, digito),
            "Aprendiendo: ya se leer el digito %s del "
            "cooldown." % digito)
        log("DIGITO_APRENDIDO", tipo=tipo, digito=digito,
            conocidos=sorted(glifos),
            nota="glifo etiquetado por la cuenta regresiva/OCR y "
                 "guardado para leer más rápido")
        return True

    def _segmentar_banner(self, blanco, rect):
        """Glifos del número y actividad desde el título, por
        segmentación de componentes blancos dentro del banner.
        El banner real (960x573): título centrado (Darts angosto,
        Basketball ancho), línea «You have to wait another NNN» y
        el número es la última palabra de esa línea. Devuelve
        (patron, glifos, actividad) con '?' en dígitos desconocidos."""
        # diag-63240a1a: evidencia stale de lectura anterior
        self._banner_segmentacion = None
        self._banner_confianzas = []
        x, y, w, h = rect
        sub = blanco[max(0, y):y + h, max(0, x):x + w]
        comps = [c for c in _components(sub)
                 if c["area"] >= 6 and c["w"] <= w * 0.2
                 and c["h"] <= h * 0.45]
        if len(comps) < 8:
            return None, [], None
        # líneas de texto por centro vertical
        lineas = []
        for c in sorted(comps, key=lambda c: c["cy"]):
            for linea in lineas:
                if abs(linea[0]["cy"] - c["cy"]) <= max(4, h * 0.12):
                    linea.append(c)
                    break
            else:
                lineas.append([c])
        lineas = [sorted(l, key=lambda c: c["x"]) for l in lineas
                  if len(l) >= 3]
        if len(lineas) < 2:
            return None, [], None
        titulo, espera = lineas[0], lineas[1]
        # actividad por ancho del título (Darts ~13% del banner,
        # Basketball ~23% en las capturas reales)
        ancho_titulo = (max(c["x"] + c["w"] for c in titulo)
                        - min(c["x"] for c in titulo))
        ratio_titulo = ancho_titulo / max(1, w)
        # diag-33: QUEST HELPER solo (sin banner) dio titulo
        # ratio 0.77 y 5 lineas, se leyo como Basketball
        # ilegible 73 veces y bloqueo canastas con 600 s
        # inventados. Banner real: ratio 0.14/0.26, 2-3
        # lineas. Titulo ancho o muchas lineas = panel de
        # misiones, no cooldown: no nombrar actividad.
        # diag-c3b343f6: banner real 720/861 s vetado porque
        # QUEST HELPER se fusiona en la linea del titulo
        # (ratio 0.59-0.61, 3 lineas, frase completa). QUEST
        # solo: 5 lineas. Con 3 lineas y >=5 palabras en la
        # espera es banner fusionado: segmentar el numero
        # con actividad None (la da item/OCR), no vetar.
        _esc_pre = max(0.5, w / 260.0)
        _pal_pre = 1
        for _i in range(1, len(espera)):
            if espera[_i]["x"] - (espera[_i-1]["x"]
                                  + espera[_i-1]["w"]) > 4.5 * _esc_pre:
                _pal_pre += 1
        _fusionado = (len(lineas) == 3 and _pal_pre >= 5)
        if len(lineas) >= 4 or (ratio_titulo > 0.35
                                and not _fusionado):
            self._banner_segmentacion = {
                "actividad_por_titulo": None,
                "ratio_titulo": round(ratio_titulo, 3),
                "ancho_titulo_px": int(ancho_titulo),
                "ancho_banner_px": int(w),
                "rect": [int(x), int(y), int(w), int(h)],
                "lineas": len(lineas),
                "rechazado": "panel_quest_helper_no_banner"}
            return None, [], None
        if ratio_titulo > 0.35:
            actividad = None  # fusionado: no adivinar
        elif ratio_titulo > 0.21:
            actividad = "hoops"
        elif ratio_titulo < 0.15:
            actividad = "darts"
        else:
            # Entre Darts (~13%) y Basketball (~23%): título
            # fusionado con QUEST HELPER, no adivino la actividad.
            actividad = None
        # palabras de la línea de espera por huecos entre letras
        esc = max(0.5, w / 260.0)
        palabras = [[espera[0]]]
        for c in espera[1:]:
            hueco = c["x"] - (palabras[-1][-1]["x"]
                              + palabras[-1][-1]["w"])
            if hueco > 4.5 * esc:
                palabras.append([c])
            else:
                palabras[-1].append(c)
        # diag-63240a1a: banner a medio aparecer (2 lineas,
        # 1-3 palabras) clasificaba letras de «You» como
        # digitos 7?0. Banner completo: 3 lineas y frase
        # «You have to wait another» = 5 palabras + numero
        # en su linea / 6 palabras en la de espera.
        if len(lineas) < 3 or len(palabras) < 5:
            self._banner_segmentacion = {
                "actividad_por_titulo": actividad,
                "ratio_titulo": round(ratio_titulo, 3),
                "rect": [int(x), int(y), int(w), int(h)],
                "lineas": len(lineas),
                "palabras_espera": len(palabras),
                "motivo": "banner_parcial"}
            return None, [], actividad
        numero = palabras[-1]
        if not (1 <= len(numero) <= 4):
            return None, [], actividad
        glifos = self._cargar_glifos("banner")
        patron, bitmaps, confianzas = "", [], []
        candidatos = []
        for c in numero:
            bmp = sub[c["y"]:c["y"] + c["h"], c["x"]:c["x"] + c["w"]]
            bitmaps.append(bmp)
            digito, conf = _clasificar_glifo(bmp, glifos)
            patron += digito or "?"
            confianzas.append(conf)
            candidatos.append({
                "elegido": digito, "confianza": conf,
                "alternativas": _candidatos_glifo(bmp, glifos)[:4],
                "glifo": ["".join("1" if v else "0" for v in fila)
                          for fila in (bmp > 0)]})
        self._banner_confianzas = confianzas
        if len(palabras) == 5 and "?" in patron:
            # diag-63240a1a: ???1 con 5 palabras y rect fusionado
            # (576 px): la ultima palabra eran letras, no el
            # numero. Con 5 palabras solo se acepta si todos los
            # glifos clasifican digito (palabra fusionada antes
            # y numero presente); si no, banner parcial.
            self._banner_segmentacion = {
                "actividad_por_titulo": actividad,
                "ratio_titulo": round(ratio_titulo, 3),
                "rect": [int(x), int(y), int(w), int(h)],
                "lineas": len(lineas),
                "palabras_espera": len(palabras),
                "motivo": "banner_parcial_5_palabras"}
            return None, [], actividad
        # Evidencia de actividad: ¿el título era Darts o
        # Basketball? (diag-63da: lectura 232 vs esperado 735,
        # pudo ser el banner de la otra actividad).
        self._banner_segmentacion = {
            "actividad_por_titulo": actividad,
            "ratio_titulo": round(ratio_titulo, 3),
            "ancho_titulo_px": int(ancho_titulo),
            "ancho_banner_px": int(w),
            "rect": [int(x), int(y), int(w), int(h)],
            "lineas": len(lineas),
            "palabras_espera": len(palabras),
            "candidatos_glifo": candidatos}
        return patron, bitmaps, actividad

    def _aprender_digitos_banner(self):
        """Etiqueta dígitos desconocidos con la secuencia temporal
        de observaciones del banner (la cuenta baja 1/s)."""
        aprendidos = _deducir_digitos_temporal(self._banner_obs)
        for digito, bitmaps in aprendidos.items():
            for bmp in bitmaps:
                self._guardar_digito_aprendido("banner", digito, bmp)

    def _ocr_banner_async(self, zona, t_obs):
        """OCR de Windows en hilo aparte: nunca bloquea el juego ni
        la minería. Al volver, etiqueta dígitos y actualiza la
        ventana; la lectura por glifos ya respondió al instante."""
        if getattr(self, "_ocr_banner_pendiente", None):
            return
        self._ocr_banner_pendiente = t_obs
        copia = zona.copy()
        def _hilo():
            try:
                texto = self._ocr_windows(copia, forzar=True)
                segundos, actividad = _parsear_banner_ocr(texto)
                # diag-33: OCR leyó «QUEST HELPER» 7 veces y
                # nadie lo usó como veto. Sin «wait another»,
                # limpia placeholders no confirmados.
                texto_norm = (texto or "").upper()
                if not segundos and "QUEST HELPER" in texto_norm \
                        and "WAIT ANOTHER" not in texto_norm:
                    self._asegurar_cd()
                    limpiados = []
                    for modo_cd in ("darts", "hoops"):
                        estado_cd = self._cd_estado.get(
                            modo_cd) or {}
                        if modo_cd in self._cd_placeholder or \
                                (estado_cd.get("tipo")
                                 == "cooldown"
                                 and not estado_cd.get(
                                     "confirmado")):
                            self.cooldown_hasta.pop(modo_cd, None)
                            self.cooldown_confirmado.discard(
                                modo_cd)
                            self.cooldown_tiempo_confirmado.discard(
                                modo_cd)
                            self._cd_placeholder.discard(modo_cd)
                            self._cd_estado[modo_cd] = {
                                "tipo": "sin_leer"}
                            self._banner_ilegible_veces[
                                modo_cd] = 0
                            limpiados.append(modo_cd)
                    if limpiados:
                        self._persistir()
                    log("BANNER_OCR_VETO_QUEST",
                        limpiados=limpiados,
                        nota="OCR vio QUEST HELPER sin banner: "
                             "no es cooldown")
                if not segundos and "WAIT ANOTHER" in texto_norm:
                    # Hay banner real pero el numero no se
                    # leyo: ilegible, nunca veto QUEST.
                    modo_cd = self._banner_confirma(
                        actividad, None)
                    log("BANNER_OCR_WAIT_ANOTHER_SIN_NUMERO",
                        actividad=actividad,
                        confirma=modo_cd,
                        nota="wait another sin numero: banner "
                             "ilegible, no veto QUEST HELPER")
                    if modo_cd:
                        self._registrar_banner_cooldown(
                            modo_cd, None)
                if segundos:
                    log("BANNER_OCR", texto=(texto or "").replace(
                        "\n", " | ")[:160], segundos=segundos,
                        actividad=actividad)
                    # observación completa para etiquetar glifos
                    obs = min(self._banner_obs,
                              key=lambda o: abs(o["t"] - t_obs),
                              default=None)
                    patron_obs = (obs or {}).get("patron") or ""
                    cuadra = all(p == "?" or p == c for p, c in
                                 zip(patron_obs, str(segundos)))
                    if obs and abs(obs["t"] - t_obs) < 3 and cuadra \
                            and len(str(segundos)) == len(patron_obs):
                        for c, bmp in zip(str(segundos),
                                          obs["glifos"]):
                            self._guardar_digito_aprendido(
                                "banner", c, bmp)
                    if obs is None or len(str(segundos)) == len(
                            obs.get("patron") or ""):
                        self._banner_obs.append(
                            {"t": t_obs,
                             "patron": str(segundos),
                             "glifos": []})
                    else:
                        log("BANNER_OCR_DESCARTADO",
                            segundos=segundos,
                            patron_glifos=obs.get("patron"),
                            nota="OCR no cuadra con los glifos "
                                 "vistos: no etiqueta ni manda")
                    self._aprender_digitos_banner()
                    restante = segundos - (time.time() - t_obs)
                    if restante > 0 and actividad in (
                            "darts", "hoops"):
                        ok_cons, esperado, dif = \
                            _consistencia_cooldown(
                                self._banner_aceptada.get(
                                    actividad), restante,
                                time.time())
                        if ok_cons:
                            self._banner_aceptada[actividad] = {
                                "t": time.time(),
                                "segundos": restante}
                            self._cd_visto_en_banner(
                                actividad, restante)
                        else:
                            log("BANNER_OCR_INCONSISTENTE",
                                actividad=actividad,
                                segundos=round(restante),
                                esperado=round(esperado)
                                if esperado else None,
                                nota="OCR no cuadra con la "
                                     "cuenta anterior: no lo "
                                     "acepto como tiempo")
            except Exception:
                log_error("OCR banner async")
            finally:
                self._ocr_banner_pendiente = None
        threading.Thread(target=_hilo, daemon=True).start()

    def _registrar_lectura_cd(self, t, patron, segundos,
                              actividad, fuente, confianza,
                              confianzas, aceptada, evidencia=None):
        """Cada lectura de cooldown al diagnostico robusto:
        patron, digitos, confianza por digito, fuente y si se
        acepto o quedo sospechosa. Sin perder evidencia."""
        conocidos = sorted(self._cargar_glifos("banner"))
        if not hasattr(self, "_lecturas_cd"):
            self._lecturas_cd = []
        self._lecturas_cd.append({
            "hora": datetime.datetime.fromtimestamp(t).isoformat(
                timespec="seconds"),
            "t": round(t, 2), "patron": patron,
            "segundos": segundos, "actividad": actividad,
            "fuente": fuente, "confianza_min": confianza,
            "confianzas": confianzas, "aceptada": aceptada,
            "digitos_conocidos": conocidos,
            "digitos_faltantes": [d for d in "0123456789"
                                  if d not in conocidos],
            "evidencia": _recop_sanear(evidencia or {})})
        del self._lecturas_cd[:-200]
        self._recop_registrar("cooldown_lectura", {
            "patron": patron, "segundos": segundos,
            "actividad": actividad, "fuente": fuente,
            "confianza_min": confianza,
            "confianzas": confianzas, "aceptada": aceptada,
            "evidencia": evidencia or {}})

    def _banner_rechazado(self, _zona, **kw):
        # diag-f8732837: 15 rechazos iguales sin crop: no se
        # podia saber si era QUEST o banner fusionado.
        ahora = time.time()
        if ahora - getattr(self, "_banner_rechazo_t", 0) < 10:
            return
        self._banner_rechazo_t = ahora
        log("BANNER_RECHAZADO", **kw)
        try:
            self._recop_frame(_zona, "banner-rechazado", kw)
        except Exception:
            pass

    def _detectar_banner(self, frame):
        t0_fase = time.perf_counter()
        try:
            return self._detectar_banner_real(frame)
        finally:
            self._recop_fase("detectar_banner", t0_fase)

    def _detectar_banner_real(self, frame):
        """Banner azul arriba a la derecha con 'wait another N seconds'.
        Devuelve (segundos|None, actividad|None) o None si no hay banner."""
        H, W = frame.shape[:2]
        # diag-5401f7c6: ventana a mitad de pantalla con bandas
        # negras: el banner «Darts / wait another 437 seconds»
        # quedó a y~268/1040 (26% del alto), no pegado arriba.
        # La zona vieja (28% y frac_azul>=0.18, y<=7.5%) lo
        # rechazaba y el programa reintentó el item 7 veces en
        # loop. Ahora se busca en el 42% superior derecho y manda
        # la geometría del componente azul (ancho, bajo, relleno),
        # no la fracción de toda la zona.
        zona = frame[:int(H * 0.42), int(W * 0.40):]
        hsv = cv2.cvtColor(zona, cv2.COLOR_RGB2HSV)
        azul = cv2.inRange(hsv, np.array([100, 80, 20]), np.array([128, 255, 190]))
        blanco = cv2.inRange(hsv, np.array([0, 0, 215]), np.array([180, 45, 255]))
        frac_azul = float((azul > 0).mean())
        frac_blanco = float((blanco > 0).mean())
        if frac_azul < 0.03 or frac_blanco < 0.003:
            return None
        # Geometría del banner real (captura de Jose, 960x573): rectángulo
        # azul ancho y bajo, completo dentro de la zona. El panel azul
        # QUEST HELPER del mapa de minería también supera los umbrales de
        # color y sus dígitos se leían como «3» segundos: cooldown falso
        # rearmado cada 3 s, cuenta clavada en «espero 2 s». Ese panel es
        # alto y queda recortado por el borde inferior de la zona.
        comps = [c for c in _components(azul) if c["area"] >= 200]
        if not comps:
            return None
        # diag-0323: banner fusionado con QUEST HELPER
        # (comp alto 124 en 960x573 = 0.22H; el tope viejo
        # 0.16H lo rechazaba pese al comentario). Se
        # acepta alto fusionado y se segmenta su franja
        # superior; QUEST solo lo rechaza la segmentacion.
        candidatos = []
        for c in comps:
            relleno_c = c["area"] / max(1.0, c["w"] * c["h"])
            if (c["w"] >= zona.shape[1] * 0.35
                    and c["y"] <= H * 0.36
                    and H * 0.035 <= c["h"] <= H * 0.26
                    and relleno_c >= 0.50):
                candidatos.append(c)
        if not candidatos:
            mayor = max(comps, key=lambda c: c["area"])
            self._banner_rechazado(zona,
                nota="azul sin geometria de banner "
                     "(panel de misiones?)",
                comp=[mayor["x"], mayor["y"],
                      mayor["w"], mayor["h"]],
                zona=[zona.shape[1], zona.shape[0]])
            return None
        candidatos.sort(key=lambda c: -c["area"])
        self._asegurar_cd()
        t0 = time.time()
        import hashlib as _hl
        mayor = rect = huella = patron = actividad = None
        bitmaps = []
        _fallback = None
        for cand in candidatos:
            # Franjas: la normal y, solo si el componente
            # es alto (fusionado), franjas mas bajas para
            # dejar fuera las lineas del QUEST HELPER.
            fracs = [0.12]
            if cand["h"] > H * 0.12:
                fracs += [0.095, 0.075, 0.06]
            for frac in fracs:
                rect_c = (cand["x"], cand["y"], cand["w"],
                          min(cand["h"], int(H * frac)))
                huella_c = _hl.md5(
                    blanco[rect_c[1]:rect_c[1] + rect_c[3],
                           rect_c[0]:rect_c[0] + rect_c[2]]
                    .tobytes()).hexdigest()
                en_cache = self._banner_cache.get(huella_c)
                if en_cache and time.time() - en_cache[2] < 2.0:
                    self._lectura_cd["cache_hits"] += 1
                    return en_cache[0], en_cache[1]
                patron_c, bitmaps_c, actividad_c = (
                    self._segmentar_banner(blanco, rect_c))
                seg_c = getattr(
                    self, "_banner_segmentacion", None)
                if (seg_c or {}).get("rechazado"):
                    continue
                if patron_c or actividad_c:
                    mayor, rect, huella = cand, rect_c, huella_c
                    patron, bitmaps = patron_c, bitmaps_c
                    actividad = actividad_c
                    self._banner_segmentacion = seg_c
                    break
                if _fallback is None:
                    _fallback = (cand, rect_c, huella_c,
                                 patron_c, bitmaps_c,
                                 actividad_c, seg_c)
            if mayor is not None:
                break
        if mayor is None:
            if _fallback is not None and len(candidatos) == 1:
                # Unico componente con geometria de banner
                # pero sin titulo/digitos: ilegible, como
                # antes. Con varios, un QUEST recortado no
                # debe resucitar como banner ilegible.
                (mayor, rect, huella, patron, bitmaps,
                 actividad, _seg_fb) = _fallback
                self._banner_segmentacion = _seg_fb
            else:
                # QUEST HELPER sin banner (diag-33): ni
                # respaldo por plantillas ni OCR deben
                # resucitarlo como cooldown.
                self._banner_rechazado(zona,
                    nota="componentes azules examinados: "
                         "ninguno es banner (QUEST HELPER?)",
                    candidatos=len(candidatos))
                # diag-c3b343f6: nunca None mudo con geometria
                # de banner: OCR async (throttle 20 s) decide;
                # si es QUEST solo, su veto ya limpia.
                if time.time() - getattr(
                        self, "_banner_ocr_rechazo_t", 0) >= 20:
                    self._banner_ocr_rechazo_t = time.time()
                    self._ocr_banner_async(zona, time.time())
                return None
        segundos = None
        if patron and "?" not in patron:
            segundos = int(patron)
        if patron:
            self._banner_obs.append({"t": t0, "patron": patron,
                                     "glifos": bitmaps})
            self._banner_obs = self._banner_obs[-40:]
            if "?" in patron:
                self._aprender_digitos_banner()
                # reintentar tras aprender de la secuencia
                patron2, _b, _a = self._segmentar_banner(
                    blanco, rect)
                if patron2 and "?" not in patron2:
                    patron, segundos = patron2, int(patron2)
        ocr_confirmado = False
        if segundos is None:
            # v48: con patrón segmentado con «?» el respaldo
            # plantillas costó 102-206 ms y dio None en frames
            # reales 1912/1915: saltarlo, OCR async decide.
            segundos = (None if patron and "?" in patron else
                        self._leer_digitos_banner(zona, blanco))
            if segundos is not None and bitmaps \
                    and len(str(segundos)) == len(bitmaps):
                # diag-0341: el respaldo leyó 330 (389 ms) pero el
                # patrón por glifos era «??0» y nadie etiquetó esos
                # glifos: la próxima lectura volvería al respaldo
                # lento. Lo que el respaldo leyó enseña los glifos.
                for c, bmp in zip(str(segundos), bitmaps):
                    self._guardar_digito_aprendido("banner", c, bmp)
                patron = str(segundos)
            if segundos is None or actividad is None:
                # OCR tambien si hay segundos pero el titulo
                # no nombro actividad (banner fusionado).
                self._ocr_banner_async(zona, t0)
        # Verificacion entre lecturas: si no cuadra con la
        # cuenta regresiva de la lectura anterior de ESTA
        # actividad (y no se jugo entre medias), es sospechosa
        # (digito mal leido o banner de la otra): no se acepta
        # hasta que otra lectura la confirme bajando.
        fuente_lectura = ("glifos" if patron and "?" not in patron
                          else "plantillas" if segundos
                          else "sin_leer")
        # Crop de cada lectura + evidencia completa al buffer:
        # glifos, candidatos, título/actividad, geometría.
        crop_nombre = self._recop_frame(
            frame[:int(H * 0.42), int(W * 0.45):],
            "cooldown-lectura",
            {"patron": patron, "segundos": segundos,
             "actividad": actividad})
        evidencia_cd = {
            "crop": crop_nombre,
            "rect_banner": [int(rect[0] + W * 0.40),
                            int(rect[1]), int(rect[2]),
                            int(rect[3])],
            "frac_azul": round(frac_azul, 3),
            "frac_blanco": round(frac_blanco, 4),
            "segmentacion": getattr(
                self, "_banner_segmentacion", None),
            "cuenta_otra_actividad": {
                otra: (round(self._cuenta_anterior_cd(
                    otra, t0)[1])
                    if self._cuenta_anterior_cd(otra, t0)
                    else None)
                for otra in ("darts", "hoops")
                if otra != actividad}}
        confianzas = getattr(self, "_banner_confianzas", []) or []
        confianza = (round(min(confianzas), 3)
                     if confianzas and segundos else None)
        if segundos and actividad in ("darts", "hoops"):
            jugo = ((getattr(self, "_ultima_partida_fin_t", {}) or {}).get(actividad, 0)
                    > ((getattr(self, "_banner_aceptada", {}) or {}).get(actividad) or {}).get("t", 0))
            ok_cons, esperado, dif = _consistencia_cooldown(
                (getattr(self, "_banner_aceptada", {}) or {}).get(actividad), segundos,
                t0, jugo_desde=jugo)
            if not ok_cons:
                pend = (getattr(self, "_banner_pendiente", {}) or {}).get(actividad)
                ok_pend, _e, _d = _consistencia_cooldown(
                    pend, segundos, t0)
                if pend and ok_pend and t0 - pend["t"] <= 30:
                    log("BANNER_LECTURA_CONFIRMADA",
                        actividad=actividad, segundos=segundos,
                        nota="segunda lectura consistente con la "
                             "sospechosa: ahora si se acepta")
                    self._banner_pendiente.pop(actividad, None)
                else:
                    if not hasattr(self, "_banner_pendiente"):
                        self._banner_pendiente = {}
                    self._banner_pendiente[actividad] = {
                        "t": t0, "segundos": segundos}
                    log("BANNER_LECTURA_SOSPECHOSA",
                        actividad=actividad, segundos=segundos,
                        esperado=round(esperado) if esperado
                        else None, diferencia=round(dif),
                        patron=patron, confianzas=confianzas,
                        nota="no cuadra con la cuenta regresiva "
                             "anterior: no la acepto hasta que "
                             "otra lectura la confirme; recorte "
                             "del banner al diagnostico")
                    self._captura_fallo(
                        "cooldown-lectura-sospechosa-" + actividad,
                        actividad,
                        motivo="lectura %s s no cuadra con lo "
                               "esperado %s s" % (
                                   segundos,
                                   round(esperado) if esperado
                                   else "?"))
                    evidencia_cd["esperado"] = (
                        round(esperado) if esperado else None)
                    evidencia_cd["diferencia"] = round(dif)
                    otra_act = ("hoops" if actividad == "darts"
                                else "darts")
                    cuenta_otra = self._cuenta_anterior_cd(
                        otra_act, t0)
                    evidencia_cd["pudo_ser_otra_actividad"] = bool(
                        cuenta_otra and abs(
                            cuenta_otra[1] - segundos) <= 10)
                    self._registrar_lectura_cd(
                        t0, patron, segundos, actividad,
                        fuente_lectura, confianza, confianzas,
                        aceptada=False, evidencia=evidencia_cd)
                    # Cuenta anterior firme: mantenerla y
                    # re-leer en 20 s sin salir de cooldown/
                    # minería; jamás placeholder que reintente.
                    # diag-00fcca33: banner fijo 888 de canastas
                    # que el juego no actualiza en pantalla; es
                    # el mismo banner aceptado, no ilegible de
                    # la otra actividad. Marcar estancado para
                    # que el caller no escale a 600 s.
                    _acept = (getattr(self, "_banner_aceptada", {})
                              or {}).get(actividad) or {}
                    if _acept.get("segundos") == segundos:
                        self._banner_estancado = (actividad, t0)
                    self._mantener_cuenta_y_releer(
                        actividad,
                        "lectura sospechosa %s vs esperado %s"
                        % (segundos,
                           round(esperado) if esperado else "?"),
                        t0, evidencia=evidencia_cd)
                    return None, actividad
            if not hasattr(self, "_banner_aceptada"):
                self._banner_aceptada = {}
            self._banner_aceptada[actividad] = {
                "t": t0, "segundos": segundos}
            self._lectura_cd["ultima_" + actividad] = {
                "t": t0, "segundos": segundos, "patron": patron,
                "confianza": confianza, "fuente": fuente_lectura}
        self._registrar_lectura_cd(
            t0, patron, segundos, actividad, fuente_lectura,
            confianza, confianzas, aceptada=bool(segundos),
            evidencia=evidencia_cd)
        ms = (time.time() - t0) * 1000
        self._lectura_cd["tiempos_ms"].append(round(ms, 1))
        self._lectura_cd["tiempos_ms"] = \
            self._lectura_cd["tiempos_ms"][-100:]
        if segundos:
            self._lectura_cd["exitos"] += 1
            if patron and "?" not in patron:
                leidos = set(str(d) for d in (
                    self.cfg.get("digitos_banner_leidos") or []))
                nuevos = set(patron) - leidos
                if nuevos:
                    self.cfg["digitos_banner_leidos"] = sorted(leidos | set(patron))
                    self._persistir()
            self._cd_visto_en_banner(actividad, segundos, ahora=t0)
        else:
            self._lectura_cd["fallos"] += 1
        log("BANNER_LECTURA", patron=patron, segundos=segundos,
            actividad=actividad, ms=round(ms, 1),
            nota="glifos primero; OCR solo si faltan dígitos")
        if segundos is not None and segundos < 10 and not ocr_confirmado \
                and not (patron and "?" not in patron and actividad):
            # Dígitos sueltos de otro panel se leen como 3 s. Un cooldown
            # real de <10 s se resuelve solo intentando la actividad.
            # La geometría de banner real ya pasó: es un banner de
            # cooldown cuyos dígitos no se leyeron completos (diag-0236:
            # se leyó «01», probablemente parte de un número mayor, y
            # al descartarlo el aviso venció sin detectar nada).
            # Ilegible = espera corta y reintento, no aviso-no-detectado.
            log("BANNER_DIGITOS_ILEGIBLES", segundos_leidos=segundos,
                nota="banner real con dígitos no leídos completos: "
                     "cooldown ilegible, espera corta")
            segundos = None
        log("BANNER_COOLDOWN", segundos=segundos, actividad=actividad,
            frac_azul=f"{frac_azul:.2f}")
        if len(self._banner_cache) > 60:
            self._banner_cache.clear()
        self._banner_cache[huella] = (segundos, actividad, time.time())
        return segundos, actividad

    def _leer_digitos_banner(self, zona, blanco):
        """Lee dígitos con plantillas de capturas reales de Jose:
        '300' (dígitos 3, 0) y '19' del banner «wait another 19
        seconds» (dígitos 1, 9), sobre la máscara blanca del banner.
        Solo acepta una corrida contigua de dígitos conocidos a la
        misma altura; si hay un dígito desconocido en medio, devuelve
        None (no adivina: espera corta y reintento)."""
        glifos = {}
        for nombre_tpl, digitos_tpl in (("banner300", "300"),
                                        ("banner19", "19")):
            tpl = self._template(nombre_tpl)
            if tpl is None:
                continue
            thsv = cv2.cvtColor(tpl, cv2.COLOR_RGB2HSV)
            tmask = cv2.inRange(thsv, np.array([0, 0, 215]),
                                np.array([180, 45, 255]))
            tcomps = sorted([c for c in _components(tmask)
                             if c["area"] >= 40], key=lambda c: c["x"])
            for digito, c in zip(digitos_tpl, tcomps):
                glifos.setdefault(
                    digito,
                    tmask[c["y"]:c["y"] + c["h"], c["x"]:c["x"] + c["w"]])
        if not glifos:
            return None
        # escala esperada: plantillas a 1920 de ancho, zona es 45% del ancho
        base = (zona.shape[1] / 0.45) / 1920.0
        hallazgos = []
        for digito, g in glifos.items():
            for f in (0.85, 0.95, 1.0, 1.05, 1.15):
                esc = base * f
                t = cv2.resize(g, None, fx=esc, fy=esc, interpolation=cv2.INTER_AREA)
                if t.shape[0] >= blanco.shape[0] or t.shape[1] >= blanco.shape[1]:
                    continue
                r = cv2.matchTemplate(blanco, t, cv2.TM_CCOEFF_NORMED)
                ys, xs = np.where(r >= 0.58)
                for x, y in zip(xs, ys):
                    hallazgos.append((float(r[y, x]), digito, int(x), int(y),
                                      t.shape[1], t.shape[0]))
        # supresión de no-máximos: quedarse con el mejor por posición
        hallazgos.sort(reverse=True)
        elegidos = []
        for h in hallazgos:
            if any(abs(h[2] - e[2]) < e[4] * 0.7 and abs(h[3] - e[3]) < e[5] * 0.7
                   for e in elegidos):
                continue
            elegidos.append(h)
        elegidos.sort(key=lambda h: h[2])
        # Todas las corridas contiguas a la misma altura con espaciado
        # de dígito; gana la de mayor confianza media. El glifo «1» se
        # parece a letras del texto («ll» se leía «11»): la corrida
        # verdadera (19: conf 0.79/0.94; 300: 0.96/0.91/0.91) supera a
        # las falsas (media <=0.74). Sin corrida convincente: None.
        mejor, mejor_puntaje = [], 0.0
        for i in range(len(elegidos)):
            corrida = [elegidos[i]]
            for h in elegidos[i + 1:]:
                if (abs(h[3] - corrida[-1][3]) <= 4
                        and 0.6 * h[4] <= h[2] - corrida[-1][2]
                        <= 2.2 * h[4]):
                    corrida.append(h)
                elif h[2] - corrida[-1][2] > 2.2 * h[4]:
                    break
            if len(corrida) < 2:
                continue
            media = sum(h[0] for h in corrida) / len(corrida)
            if media < 0.78 or min(h[0] for h in corrida) < 0.68:
                continue
            puntaje = media + 0.02 * (len(corrida) - 2)
            if puntaje > mejor_puntaje:
                mejor, mejor_puntaje = corrida, puntaje
        if len(mejor) >= 2:
            digitos = "".join(h[1] for h in mejor)
            log("BANNER_DIGITOS_PLANTILLA", digitos=digitos,
                confianzas=[round(h[0], 2) for h in mejor])
            return int(digitos)
        return None

    def _clasificar(self, frame_half, full):
        """Qué minijuego se ve en la ventana (frame reducido, coordenadas
        locales). Geometría estricta anti-falso-positivo: plataforma a la
        izquierda y no gigante, aro a la derecha; tablero rojo alto a la
        derecha con dardo visible. El movimiento temporal lo exige
        _aprender. Devuelve (modo, det)."""
        W, H = full
        plat = detect_platform(frame_half, None, (0, 0), 0.5, full)
        rim = detect_rim(frame_half, None, (0, 0), 0.5, full)
        red = detect_red(frame_half, None, (0, 0), 0.5, full)
        tablero = detect_tablero_dardos(frame_half, (0, 0), 0.5, full)
        if plat is not None and rim is not None:
            if (plat["cx"] <= W * 0.52 and rim["cx"] >= W * 0.42
                    and rim["cx"] - plat["cx"] >= W * 0.12
                    and plat["w"] <= W * 0.32 and plat["y"] >= H * 0.10
                    and rim["w"] <= W * 0.16 and rim["h"] <= H * 0.25):
                return "hoops", {"platform": plat, "rim": rim,
                                 "game_over": detect_game_over(
                                     frame_half, (0, 0), 0.5, full)}
            # Geometría hoops rechazada NO tapa dardos: con el
            # aro abierto a extremos, un blanco falso en la
            # pantalla de dardos devolvía None sin mirar el
            # tablero (prueba_diag769d). Se sigue al tablero.
        if tablero is not None:
            # Pantalla de dardos (inicial o en juego): la pila de
            # segmentos al borde derecho es inconfundible. El personaje
            # va a la izquierda en pantalla completa pero AL CENTRO en
            # ventana chica (captura real 960x573): probar varias
            # posiciones de mano. Sin dardo/oscilación todavía puede
            # ser la pantalla inicial («Hit the board to start»): eso
            # lo decide _aprender observando si el dardo se mueve.
            arm = self._detectar_dardo(frame_half, full)
            texto = detect_texto_inicio(frame_half, (0, 0), 0.5, full)
            go = detect_game_over(frame_half, (0, 0), 0.5, full)
            return "darts", {"red": tablero["red"], "arm": arm,
                             "tablero": tablero, "texto_inicio": texto,
                             "game_over": go,
                             "pantalla_inicial_probable":
                                 texto is not None and not go}
        if red is not None and red["cx"] >= W * 0.70 \
                and H * 0.15 <= red["cy"] <= H * 0.85 and red["h"] >= H * 0.03:
            arm = self._detectar_dardo(frame_half, full)
            if arm is not None:
                return "darts", {"red": red, "arm": arm,
                                 "game_over": detect_game_over(
                                     frame_half, (0, 0), 0.5, full)}
            return None, {"platform": plat, "rim": rim, "red": red,
                          "rechazo_geometria": "darts_sin_dardo"}
        return None, {"platform": plat, "rim": rim, "red": red}

    def _detectar_dardo(self, frame_half, full):
        """Dardo/dardo probando la mano aprendida y las geometrías
        conocidas: izquierda (pantalla completa) y centro (ventana
        chica, personaje en x~0.42W según captura real)."""
        W, H = full
        pistas = []
        mano = self.cfg.get("darts_hand")
        if mano and 0 <= mano[0] < W and 0 <= mano[1] < H:
            pistas.append(mano)
        # En partida el personaje está más a la izquierda que en la
        # pantalla inicial (diag-unico: mano ~x0.38W,y0.58H; con las
        # pistas viejas el dardo se detectó 19/487 frames y nunca
        # disparó en partida).
        pistas += [[W * fx, H * fy] for fx, fy in
                   ((0.38, 0.58), (0.42, 0.5), (0.35, 0.58),
                    (0.22, 0.5), (0.5, 0.5))]
        for pista in pistas:
            arm = detect_dart_angle(frame_half, pista, (0, 0), 0.5, full)
            if arm is not None:
                return arm
        return None

    def _preparar_inicio_dardos(self, det, origen):
        """Pantalla inicial de dardos («Hit the board to start»): el
        clic es un LANZAMIENTO, no un botón, y puede ser en cualquier
        parte de la ventana (Jose): lo que importa es el momento
        según el ángulo del dardo. Se entra a jugando en modo inicio,
        donde _step_darts dispara en un punto seguro cuando el ángulo
        detectado llega al objetivo aprendido; cada lanzamiento se
        observa en vuelo y el objetivo se ajusta según dónde cruza
        el dardo el tablero. Se verifica que el texto desaparece."""
        tablero = det.get("tablero") or {}
        self.actividad = "darts"
        # pantalla inicial = partida nueva: la leyenda vuelve
        # a +1/+5 y las vidas a 3 hasta que la barra diga
        # otra cosa (no resetear al re-detectar una partida
        # en curso con Bust/+1 Life ya activos)
        self._asegurar_viento()
        # Hilo OCR de la partida anterior no debe aplicar
        # Bust/viento viejo tras el reset: generacion nueva
        # y viento desconocido hasta leer la barra.
        self._viento_gen = getattr(self, "_viento_gen", 0) + 1
        self._viento_banner_prev = False
        self._viento_cian_prev = None
        self._viento_ultimo_ocr = 0.0
        self._viento_ultimo_chequeo = 0.0
        self._viento_leido_t = None
        self._viento_dir_x = None
        self._viento_angulo_deg = None
        self.cfg["wind_mph"] = None
        self.cfg["wind_dir"] = None
        self._darts_bust_activo = None
        self._darts_life_activo = None
        self._darts_vidas_est = 3
        self._darts_rojos_partida = 0
        self._score_ultimo = None
        self._game_over_sospecha = None
        self.cfg["darts_bust_activo"] = None
        self.cfg["darts_life_activo"] = None
        self.cfg["darts_vidas_est"] = 3
        ya_en_inicio = bool(getattr(self, "_inicio_dardos", False)
                            and getattr(self, "_inicio_lanzamientos", 0))
        if not ya_en_inicio:
            self._partida_iniciar(
                "darts", "pantalla inicial", forzar_nueva=True)
        self._inicio_dardos = True
        self._inicio_bbox = tablero.get("bbox") or getattr(self, "_inicio_bbox", None)
        if not ya_en_inicio:
            self._inicio_lanzamientos = 0
            self._inicio_intentos = []
            self._inicio_sin_disparo = 0
        self._angulo_min_obs = None
        self._inicio_ultimo_lanzamiento = 0.0
        self._sin_clic_desde = time.time()
        self._sin_clic_stats = None
        self._sin_clic_avisos = 0
        if det.get("red"):
            self.cfg["darts_red"] = [float(det["red"]["cx"]), float(det["red"]["cy"])]
        if det.get("arm"):
            self.cfg["darts_hand"] = [float(det["arm"][1][0]), float(det["arm"][1][1])]
        self._persistir()
        log("PANTALLA_INICIAL_DARDOS", origen=origen,
            tablero_bbox=self._inicio_bbox,
            texto_inicio=det.get("texto_inicio"),
            angulo_objetivo=self._angulo_objetivo_dardos(),
            nota="texto «Hit the board» presente: clic en punto seguro "
                 "cuando el dardo llegue al ángulo objetivo, observo "
                 "el vuelo y ajusto; verifico que el texto desaparezca")
        self._marcar_avance("pantalla inicial de dardos reconocida", 7)
        self._learn = {"modo": None, "buenos": 0, "muestras": []}
        self._jugando_desde = time.time()
        self._last_complete = time.time()
        self._set_estado("jugando", "pantalla inicial: apunto al tablero")
        self._set_status("Pantalla inicial de dardos: espero el ángulo "
                         "para pegarle al tablero y empezar…")
        return True

    # compatibilidad con pruebas anteriores
    _clic_tablero = _preparar_inicio_dardos

    def _firma_det(self, modo, det):
        try:
            if modo == "hoops":
                p, r = det["platform"], det["rim"]
                return (modo, round(p["cx"] / 30), round(p["cy"] / 30),
                        round(r["cx"] / 30), round(r["cy"] / 30))
            r = det["red"]
            return (modo, round(r["cx"] / 30), round(r["cy"] / 30))
        except Exception:
            return (modo,)

    def _es_rechazado(self, modo, det):
        r = self._rechazado
        return bool(r and time.time() < r["hasta"]
                    and r["firma"] == self._firma_det(modo, det))

    def _rechazar_estatico(self, modo, det, detalle):
        self._rechazado = {"firma": self._firma_det(modo, det),
                           "hasta": time.time() + 25}
        log("FALSO_POSITIVO_RECHAZADO", actividad=modo, detalle=detalle,
            nota="detección estática, no es minijuego: paso al inventario")
        self._learn = {"modo": None, "buenos": 0, "muestras": []}
        self._set_status("Eso no era un minijuego (estaba quieto). "
                        "Busco el balón/dardos en el inventario…")

    def _aprender(self, modo, det, full=(1920, 1080)):
        """Acumula muestras CON movimiento temporal coherente: la
        plataforma de canastas oscila en vertical y el dardo de dardos
        cambia de ángulo. Estático varios segundos = falso positivo
        rechazado (devuelve "rechazado") y se pasa al inventario."""
        if det.get("game_over"):
            # Partida terminada (dardos diag-769d / canastas): no es
            # falso positivo estatico ni pantalla inicial (el texto
            # de inicio tambien dispara con las dos filas del fin).
            return "game_over"
        if modo == "darts" and det.get("texto_inicio"):
            # El dardo oscila también en pantalla inicial: eso NO es
            # partida empezada. Mientras el texto esté, no se aprende
            # ni se pasa a jugando normal.
            return "pantalla_inicial"
        if self._es_rechazado(modo, det):
            return "rechazado"
        L = self._learn
        ahora = time.time()
        if L["modo"] != modo:
            L.update(modo=modo, buenos=0, muestras=[], desde=ahora)
            log("APRENDIENDO", actividad=modo)
        L.setdefault("desde", ahora)
        L["buenos"] += 1
        if L["buenos"] == 1:
            self._marcar_avance(f"minijuego detectado, aprendiendo ({modo})", 7)
        L["muestras"].append((ahora, det))
        L["muestras"] = L["muestras"][-60:]
        self.actividad = modo
        if modo != self._modo_actual():
            self.root.after(0, self.mode.set, modo)
        span = ahora - L["desde"]
        if modo == "hoops":
            # Movimiento vertical de plataforma Y lateral del
            # aro: en nivel alto el aro se mueve de lado y la
            # plataforma puede estar en su punto de giro.
            ys = [d["platform"]["y"] for _, d in L["muestras"]]
            movimiento = max(ys) - min(ys)
            rxs = [d["rim"]["cx"] for _, d in L["muestras"]
                   if d.get("rim")]
            rys = [d["rim"]["cy"] for _, d in L["muestras"]
                   if d.get("rim")]
            if rxs:
                movimiento = max(movimiento,
                                 max(rxs) - min(rxs),
                                 max(rys) - min(rys))
            _ch_ap = 573.0 * min(full[0] / 960.0,
                                 full[1] / 573.0)
            umbral = max(10.0, _ch_ap * 0.018)
        else:
            angs = [d["arm"][0] for _, d in L["muestras"] if d.get("arm")]
            movimiento = (max(angs) - min(angs)) if len(angs) >= 3 else 0.0
            umbral = 0.08  # ~4.6 grados de oscilación del dardo
        # Sin texto de inicio NO es pantalla inicial aunque el
        # dardo no se detecte (diag-unico: en partida viva, sin
        # dardo detectado, esto devolvía pantalla_inicial y el
        # programa cicló aprendiendo->jugando->perdida sin disparar).
        # La pantalla inicial se reconoce por su texto (arriba).
        if span >= 3.5 and movimiento < umbral / 2:
            # diag-f8732837: partida viva en curso (rojo
            # visible, dardo fuera de pista tras reubicarse
            # la plataforma) no es falso positivo estatico:
            # volver a jugando y buscar el dardo amplio.
            _pa = (getattr(self, "_partidas", {}) or {}).get(modo) or {}
            if _pa.get("en_curso") and det.get("red"):
                log("PARTIDA_VIVA_SIN_DARDO", actividad=modo,
                    span_s=round(span, 1),
                    nota="rojo visible y partida en curso: "
                         "no rechazo, retomo jugando")
                self._learn = {"modo": None, "buenos": 0,
                               "muestras": []}
                self._last_complete = time.time()
                self._jugando_desde = time.time()
                self._set_estado("jugando",
                                 "partida viva: busco el dardo")
                return True
            self._rechazar_estatico(
                modo, det,
                f"sin movimiento en {span:.1f}s (mov={movimiento:.3f} "
                f"umbral={umbral:.3f})")
            return "rechazado"
        # Aprendizaje rápido: 6 muestras y 1 s con el mismo umbral
        # de movimiento real (la geometría estricta ya descarta el
        # falso positivo; esperar 2 s solo retrasa el primer tiro).
        if L["buenos"] < 6 or span < 1.0 or movimiento < umbral:
            return False
        log("MOVIMIENTO_CONFIRMADO", actividad=modo, span_s=round(span, 1),
            movimiento=round(float(movimiento), 3), umbral=round(float(umbral), 3))
        m = [d for _, d in L["muestras"][-10:]]
        apr = self.cfg.setdefault("aprendido", {})
        if modo == "hoops":
            xs = [d["platform"]["cx"] for d in m]
            ys = [d["platform"]["y"] for d in m]
            self.cfg["hoops_platform"] = [float(np.median(xs)), float(np.median(ys))]
            self.cfg["hoops_rim"] = [float(np.median([d["rim"]["cx"] for d in m])),
                                     float(np.median([d["rim"]["cy"] for d in m]))]
            apr["hoops"] = {"plataforma_x": self.cfg["hoops_platform"][0],
                            "plataforma_y_min": min(ys), "plataforma_y_max": max(ys),
                            "aro": self.cfg["hoops_rim"],
                            "cuando": datetime.datetime.now().isoformat(timespec="seconds")}
        else:
            self.cfg["darts_red"] = [float(np.median([d["red"]["cx"] for d in m])),
                                     float(np.median([d["red"]["cy"] for d in m]))]
            manos = [d["arm"][1] for d in m if d.get("arm")]
            if manos:
                self.cfg["darts_hand"] = [float(np.median([p[0] for p in manos])),
                                          float(np.median([p[1] for p in manos]))]
            apr["darts"] = {"rojo": self.cfg["darts_red"],
                            "mano": self.cfg.get("darts_hand"),
                            "cuando": datetime.datetime.now().isoformat(timespec="seconds")}
        self._persistir()
        log("APRENDIDO", actividad=modo, datos=apr.get(modo))
        self._diag_episodio = False
        self._inicio_dardos = False
        self._sin_clic_desde = time.time()
        self._sin_clic_stats = None
        self._sin_clic_avisos = 0
        self._last_complete = time.time()
        self._jugando_desde = time.time()
        self._hist_jugando = []
        self._set_estado("jugando", "confianza alcanzada, a jugar")
        return True

    def _registrar_aviso_no_detectado(self):
        """diag-4bf55d26: presion larga al item de dardos 4 veces
        sin aviso ni banner ni entrada (posible cooldown sin
        banner visible) y el loop mato la corrida justo al
        cambiar a canastas, sin darle su intento. Tras 2 avisos
        no vistos seguidos en la misma actividad se cambia a la
        otra marcada y se suprime el detector de loop unas
        entradas para que el intento nuevo se complete
        (presion larga + espera de aviso). Devuelve la actividad
        nueva o None si toca reintentar la misma."""
        fallos = getattr(self, "_aviso_fallos_seguidos", None)
        if fallos is None:
            fallos = self._aviso_fallos_seguidos = {}
        act = self.actividad
        fallos[act] = fallos.get(act, 0) + 1
        otras = [m for m in self._actividades_permitidas()
                 if m != act]
        # diag-f8732837: canastas recien terminada, cd probable
        # sin leer: 3 presiones. Con _terminada_sin_cd, 1 basta.
        umbral = 1 if getattr(self, "_terminada_sin_cd",
                              {}).get(act) else 2
        if fallos[act] < umbral:
            return None
        fallos[act] = 0
        # diag-66fc80ca: aunque sea la unica marcada (o la
        # otra tambien este bloqueada), tras 2 sin aviso se
        # bloquea igual y se mina/espera: reintentar el mismo
        # item en loop fue lo que mato la corrida.
        veces_bloqueo = getattr(
            self, "_aviso_bloqueos_veces", None)
        if veces_bloqueo is None:
            veces_bloqueo = self._aviso_bloqueos_veces = {}
        veces_bloqueo[act] = veces_bloqueo.get(act, 0) + 1
        # Sin banner leido no inventar 480 s: a los 120 se
        # re-verifica presionando y el banner real (720/861
        # en diag-c3b343f6) manda si se lee.
        bloqueo_s = 120.0
        # diag-5401f7c6: cambiar self.actividad no bastaba; al
        # volver a buscando_item, _actividad_disponible elegía
        # otra vez dardos (canastas recién terminada) y loo peo
        # 7 presiones. La actividad sin aviso queda bloqueada
        # 120 s: se prueba la otra o se mina, no se reintenta.
        if not hasattr(self, "_aviso_bloqueo_hasta"):
            self._aviso_bloqueo_hasta = {}
        self._aviso_bloqueo_hasta[act] = time.time() + bloqueo_s
        # diag-f8732837: la ventana decia «listo» con la
        # actividad bloqueada sin banner leido.
        if not hasattr(self, "_cd_estado"):
            self._cd_estado = {}
        self._cd_estado[act] = {
            "tipo": "cooldown",
            "hasta": self._aviso_bloqueo_hasta[act],
            "confirmado": False}
        self._retry_wait = 2.0  # la otra se prueba ya, sin
        # heredar la espera creciente del item que no abrio
        self._loop_suprimir_hasta = len(
            getattr(self, "_loop_hist", [])) + 8
        self._loop_suprimir_hasta_t = time.time() + 90
        if not otras:
            log("AVISO_BLOQUEO_SIN_OTRA", actividad=act,
                bloqueo_s=int(bloqueo_s),
                nota="2 avisos no vistos y es la unica marcada: "
                     "bloqueada, mino/espero sin reintentar en loop")
            return None
        self.actividad = otras[0]
        log("AVISO_CAMBIO_ACTIVIDAD", de=act, a=otras[0],
            bloqueo_s=int(bloqueo_s),
            nota="2 avisos no vistos seguidos: no reintento el "
                 "mismo item hasta el loop, pruebo la otra "
                 "actividad marcada")
        return otras[0]

    def _actividad_disponible(self, ahora=None):
        """Actividad a intentar ahora, o None si ambas están en cooldown
        CONFIRMADO en esta sesión. Un cooldown persistido/conservador
        sin confirmar no bloquea: esa actividad se intenta de verdad y
        solo si el juego la rechaza con banner se registra el suyo.
        Preferencia: libre > sin confirmar > tiempo no confirmado ya
        re-verificable; a igualdad, la prioridad de Jose:
        canastas, dardos, minería (2026-12-17)."""
        ahora = time.time() if ahora is None else ahora
        self._limpiar_cooldowns_vencidos(ahora)
        permitidas = self._actividades_permitidas()
        if not permitidas:
            return None
        orden = [m for m in ("hoops", "darts") if m in permitidas]
        def rango(modo):
            # diag-f8732837: modulo con 3 min completos en
            # desarrollo cede al que falte (o a mineria); la
            # prioridad absoluta lo seguia eligiendo y la
            # rama juegos-completos->minar era inalcanzable.
            if self._modulo_recop_completo(modo):
                return 3
            if self._aviso_bloqueada(modo, ahora):
                return 3  # sin aviso x2: no reintentar (diag-5401)
            if getattr(self, "_terminada_sin_cd", {}).get(modo):
                # Recien terminada: su cooldown existe pero no se
                # leyo. La otra marcada libre va primero; si es la
                # unica opcion se intenta igual para leer el banner
                # (o minar si la otra tambien esta en cooldown).
                return 2
            if not self._cd_bloquea(modo, ahora):
                # libre del todo antes que con cooldown sin confirmar
                return 0 if self.cooldown_hasta.get(modo, 0) <= ahora else 1
            if self._cd_reverificable(modo, ahora):
                return 2
            return 3  # confirmado vigente: bloqueada
        candidatos = [m for m in orden if rango(m) < 3]
        if not candidatos:
            return None
        # Prioridad ABSOLUTA de Jose: canastas > dardos >
        # minería. Ni el rango de cooldown sin confirmar ni
        # la recopilación incompleta de otro módulo invierten
        # el orden: canastas disponible (no bloqueada) va
        # siempre antes que dardos, y minería solo cuando
        # ningún minijuego marcado está disponible.
        # diag-63240a1a: ordenar solo por prioridad re-elegia
        # canastas recien terminada (rango 2) sobre dardos libre
        # (rango 0): presionaba el balon en cooldown, banner
        # sin leer, bloqueo inventado y loop. Rango primero;
        # prioridad canastas>dardos dentro del mismo rango.
        candidatos.sort(key=lambda m: (rango(m), orden.index(m)))
        return candidatos[0]

    def _abrir_inventario(self, frame, modo):
        """Inventario cerrado: busca el botón ITEMS en la barra inferior y
        le da clic para abrirlo. Devuelve True si clicó (o lo haría en modo
        prueba); False si no localizó el botón con confianza (no adivina)."""
        hallado = self._buscar_items(frame)
        if not hallado:
            log("BOTON_ITEMS_NO_ENCONTRADO", actividad=modo,
                intentos=self._items_intentos)
            return False
        cx, cy, conf, esc = hallado
        if cx < frame.shape[1] * 0.20:
            log("BOTON_ITEMS_ZONA_CHAT", pos=[cx, cy],
                nota="match de ITEMS en la zona del icono de "
                     "chat: no clico")
            return False
        apr = self.cfg.setdefault("aprendido", {})
        apr["boton_items"] = {"pos": [cx, cy], "confianza": round(conf, 3)}
        self._persistir()
        log("BOTON_ITEMS_ENCONTRADO", pos=[cx, cy], confianza=f"{conf:.2f}",
            escala=esc, intento=self._items_intentos + 1)
        if self._es_prueba():
            log("CLIC_ITEMS_PRUEBA", pos=[cx, cy],
                nota="modo prueba: no clico")
            self._set_status("Modo prueba: aquí daría clic en ITEMS para "
                            "abrir el inventario.")
            self._next_try = time.time() + 5
            return True
        if self._registrar_loop("accion", "clic_items", (cx, cy)):
            return False  # loop: corrida detenida, no clico
        _pos, pantalla = self._click((cx, cy), espera_mouse=0.12)
        if pantalla is None:
            return False
        self._items_intentos += 1
        self._items_espera_hasta = time.time() + 2.5
        self._next_try = time.time() + 1.0
        log("CLIC_ITEMS", pos=[cx, cy], intento=self._items_intentos,
            nota="espero a que abra el inventario y verifico items")
        self._marcar_avance("clic en ITEMS para abrir inventario", 2)
        self._set_status("Abrí el inventario con ITEMS, verifico el balón/dardos…")
        return True

    def _recoger_ores_antes_minijuego(self, frame, modo):
        """Jose 2026-12-18: recoger ores antes de iniciar cada
        minijuego, solo si Minar esta activado. Una vez por
        entrada; inventario abierto = no clicar a ciegas."""
        if getattr(self, "_ores_previos_hecho", False):
            return False
        if not self._hacer().get("minar"):
            self._ores_previos_hecho = True
            return False
        # Inventario abierto (tipico dardos -> canastas): los
        # drops quedan tapados. Antes se omitia y el flujo
        # entraba directo al siguiente minijuego sin recoger.
        # Ahora: cerrar con ITEMS, esperar, recoger con vista
        # libre y recien entonces entrar. Si ya se reviso con
        # vista libre en esta entrada, no cerrar (evita el
        # bucle cerrar/abrir cuando el flujo abre inventario).
        _inv_abierto = False
        for _n in ("balon", "dardos"):
            try:
                if self._buscar_plantilla(frame, _n):
                    _inv_abierto = True
                    break
            except Exception:
                pass
        if _inv_abierto:
            if getattr(self, "_ores_previos_revisado", False):
                self._ores_previos_hecho = True
                return False
            if time.time() < getattr(
                    self, "_ores_previos_inv_espera_hasta", 0):
                return True  # pendiente: aun no entrar
            intentos = getattr(
                self, "_ores_previos_inv_intentos", 0)
            if intentos >= 2:
                log("ORES_PREVIOS_OMITIDO", actividad=modo,
                    nota="no pude cerrar el inventario en 2 "
                         "intentos: entro sin recoger")
                self._ores_previos_hecho = True
                return False
            self._ores_previos_inv_intentos = intentos + 1
            items = None
            try:
                items = self._buscar_items(frame)
            except Exception:
                items = None
            if not items:
                log("ORES_PREVIOS_CERRAR_INVENTARIO",
                    actividad=modo, intento=intentos + 1,
                    nota="inventario abierto y no localice "
                         "ITEMS para cerrarlo")
                self._ores_previos_inv_espera_hasta = (
                    time.time() + 1.0)
                return True
            cx, cy = items[0], items[1]
            log("ORES_PREVIOS_CERRAR_INVENTARIO",
                actividad=modo, pos=[cx, cy],
                intento=intentos + 1,
                nota="cierro inventario con ITEMS para "
                     "recoger ores antes del minijuego")
            if not self._es_prueba():
                _pos, pantalla = self._click(
                    (cx, cy), espera_mouse=0.12)
                if pantalla is not None:
                    self._mineria_mouse_esperado = pantalla
            self._ores_previos_inv_espera_hasta = (
                time.time() + 1.5)
            self._set_status(
                "Cierro el inventario para recoger los ores "
                "antes de %s…" % (
                    "canastas" if modo == "hoops"
                    else "dardos"))
            return True  # pendiente: aun no entrar
        self._ores_previos_revisado = True
        self._asegurar_mineria()
        drops = []
        try:
            drops = self._detectar_minerales(frame) or []
        except Exception:
            drops = []
        H, W = frame.shape[:2]
        validos = []
        for d in drops:
            if _motivo_zona_prohibida_mineria(
                    d["x"] - 6, d["y"], W, H,
                    inv_abierto=False,
                    panel_chat=getattr(
                        self, "_mineria_panel_chat", False)):
                continue
            validos.append(d)
        if not validos:
            log("ORES_PREVIOS_SIN_DROPS", actividad=modo,
                nota="sin ores visibles antes del minijuego")
            return False
        self._ores_previos_hecho = True
        clics = 0
        _previos = []
        for d in validos:
            if any(abs(d["x"] - o["x"]) < 10
                   and abs(d["y"] - o["y"]) < 10
                   for o in _previos):
                continue
            _previos.append(d)
        for d in _previos[:8]:
            if self._es_prueba():
                clics += 1
                continue
            _pos, pantalla = self._click(
                (d["x"], d["y"]), espera_mouse=0.12,
                duracion=0.09)
            if pantalla is not None:
                clics += 1
                self._mineria_mouse_esperado = pantalla
            time.sleep(0.25)
        log("ORES_PREVIOS_RECOGIDOS", actividad=modo,
            visibles=len(validos), clics=clics,
            nota="ores recogidos antes de iniciar el "
                 "minijuego (Minar activado)")
        self._set_status(
            "Recogí los ores visibles antes de iniciar %s."
            % ("canastas" if modo == "hoops" else "dardos"))
        return clics > 0

    def _presion_larga_item(self, modo, pos, frame):
        """Mantiene presionado el item 2 s (variación leve) y espera el aviso."""
        self._pre_press = frame.copy()
        self._asegurar_cd()
        self._ultimo_intento_actividad = modo
        self._ultimo_intento_t = time.time() + 2.0
        # Banner ya visible antes de presionar: es de la actividad
        # anterior y no puede confirmar esta (diag-0218).
        banner_previo = self._detectar_banner(frame)
        self._banner_base = ({"segundos": banner_previo[0],
                              "actividad": banner_previo[1],
                              "t": time.time()} if banner_previo else None)
        if banner_previo:
            log("BANNER_BASE", actividad=modo, segundos=banner_previo[0],
                actividad_banner=banner_previo[1],
                nota="banner ya visible antes de presionar: no confirma "
                     "esta actividad si sigue igual")
        self._dialogo_clics = 0
        self._dialogo_clic_t = 0.0
        if self._es_prueba():
            log("PRESION_LARGA_PRUEBA", actividad=modo, pos=pos,
                nota="modo prueba: no presiono")
            self._set_status(f"Modo prueba: aquí presionaría el item de {modo} 2 s.")
            self._next_try = time.time() + 5
            return
        if self._registrar_loop("accion", f"presion_larga:{modo}", pos):
            return  # loop: corrida detenida, no presiono
        if getattr(self, "_admin_bloqueo_clics", False):
            self._clic_bloqueado("juego elevado: no presiono el item")
            self._next_try = time.time() + 5
            return
        if getattr(self, "_ventana_hwnd", None) and os.name == "nt" \
                and not self._activar_ventana_juego():
            self._clic_bloqueado("sin foco para la presión larga")
            self._next_try = time.time() + 2
            return
        if self._clic_en_icono_chat(
                pos, (frame.shape[1], frame.shape[0])):
            self._clic_bloqueado(
                "item sobre el icono de chat del juego")
            self._next_try = time.time() + 2
            return
        pantalla = self._a_pantalla(pos[0], pos[1])
        rect_prog = getattr(self, "_rect_programa", None)
        if rect_prog and rect_prog[0] <= pantalla[0] < rect_prog[0] + rect_prog[2] \
                and rect_prog[1] <= pantalla[1] < rect_prog[1] + rect_prog[3]:
            self._clic_bloqueado("item bajo la ventana del programa")
            self._next_try = time.time() + 2
            return
        # Jose 2026-12-17: si la presion larga no abre, la
        # pantalla queda igual con el inventario abierto (la
        # presion no registro). Reintento variando punto dentro
        # del item y duracion mas larga, no el mismo clic.
        intento_press = getattr(self, "_aviso_fallos_seguidos",
                                {}).get(modo, 0)
        offsets = [(0, 0), (-6, 4), (6, -4), (0, 8)]
        ox, oy = offsets[min(intento_press, len(offsets) - 1)]
        pantalla = (pantalla[0] + ox, pantalla[1] + oy)
        # La presión larga no pasa por _click: mismo guard de
        # icono de chat sobre el punto final con offset.
        _Hf_p, _Wf_p = frame.shape[:2]
        _zona_press = _zona_icono_chat(
            pos[0] + ox, pos[1] + oy, _Wf_p, _Hf_p)
        if _zona_press:
            log("CLIC_ICONO_CHAT_BLOQUEADO", zona=_zona_press,
                pos=[round(float(pos[0] + ox)),
                     round(float(pos[1] + oy))],
                nota="presión larga caía en el icono/panel de "
                     "chat: no presiono ahí")
            self._next_try = time.time() + 2
            return
        duracion_press = 2.0 + 0.6 * min(intento_press, 2)
        from pynput.mouse import Button, Controller
        mouse = Controller()
        mouse.position = pantalla
        time.sleep(0.15)
        log("PRESION_LARGA_INICIO", actividad=modo, pos=[int(pos[0]), int(pos[1])],
            pos_pantalla=list(mouse.position),
            intento=intento_press + 1,
            duracion_s=round(duracion_press, 1),
            nota="reintento varia punto/duracion si la pantalla "
                 "quedo igual con inventario abierto"
                 if intento_press else None)
        mouse.press(Button.left)
        self._mouse_down = True
        self._mouse_esperado = mouse.position
        self._set_estado("presion_larga", f"presionando item {modo}")
        self._press_until = time.time() + duracion_press \
            + (hash(str(pos)) % 30) / 100.0

    def _buscar_boton_dialogo(self, frame):
        """Opción afirmativa del aviso tras la presión larga. Primero el
        diálogo sí/no real («You know it!» verde / «Nahhh...» rojo,
        texto, no botón lleno); luego, conservador, OCR con texto
        afirmativo o un botón verde claro. Devuelve (x, y, razon) o None."""
        dialogo = detect_dialogo_si_no(frame)
        if dialogo:
            return dialogo["x"], dialogo["y"], "dialogo_si_no_verde"
        H, W = frame.shape[:2]
        centro = frame[int(H * 0.15):int(H * 0.9), int(W * 0.15):int(W * 0.9)]
        texto = self._ocr_texto(centro)
        if texto:
            log("DIALOGO_OCR", texto=texto.replace("\n", " | ")[:200])
        hsv = cv2.cvtColor(frame, cv2.COLOR_RGB2HSV)
        verde = cv2.inRange(hsv, np.array([35, 90, 60]), np.array([85, 255, 255]))
        cands = [c for c in _components(verde)
                 if 70 <= c["w"] <= W * 0.35 and 28 <= c["h"] <= H * 0.16
                 and c["area"] >= 1500
                 and W * 0.15 < c["cx"] < W * 0.9 and H * 0.2 < c["cy"] < H * 0.92
                 and not _zona_icono_chat(c["cx"], c["cy"], W, H)]
        if texto and any(p in texto.lower() for p in
                         ("play", "yes", "ok", "jugar", "sí", "si ")):
            if cands:
                c = max(cands, key=lambda c: c["area"])
                return c["cx"], c["cy"], "ocr_afirmativo+boton_verde"
        # Sin texto afirmativo leído, un único botón verde NO
        # basta: puede ser PLAY GAME, el chat o inventario.
        # El diálogo sí/no real ya lo cubre detect_dialogo_si_no.
        if cands:
            log("DIALOGO_AMBIGUO", botones=len(cands))
        return None

    def _atender_dialogo(self, frame, dialogo):
        """Diálogo sí/no visible: tiene prioridad sobre cooldown.
        Clica el centro de la opción verde, espera a verificar la
        entrada y reintenta con límite si sigue visible. True si el
        bucle debe seguir (no buscar item ni esperar cooldown)."""
        self._asegurar_cd()
        ahora = time.time()
        x, y = dialogo["x"], dialogo["y"]
        if self._dialogo_clics and ahora - self._dialogo_clic_t < 2.0:
            return True  # clic reciente: dar tiempo a que entre
        if self._dialogo_clics >= 3:
            log("AVISO_NO_ENTRO", actividad=self.actividad,
                clics=self._dialogo_clics, pos=[int(x), int(y)],
                dialogo=dialogo,
                nota="clic en la opción verde y el diálogo sigue: "
                     "diagnóstico para Natalia")
            self._queue_annotated(frame, self.actividad or "hoops",
                                  "aviso-no-entro", {})
            self._auto_diag("aviso-no-entro")
            self._set_status("El aviso sigue en pantalla tras clicar la "
                             "opción verde. Diagnóstico actualizado en "
                             "diagnostico-natalia.zip para Natalia; "
                             "sigo intentando.")
            self._dialogo_clics = 0
            self._next_try = ahora + self._retry_wait
            self._retry_wait = min(30.0, self._retry_wait * 2)
            self._set_estado("buscando_item", "diálogo no entró, reintento")
            return True
        apr = self.cfg.setdefault("aprendido", {})
        apr["dialogo_boton"] = {"pos": [x, y],
                                "razon": "dialogo_si_no_verde",
                                "actividad": self.actividad}
        self._persistir()
        self._dialogo_clics += 1
        self._dialogo_clic_t = ahora
        log("AVISO_BOTON", pos=[int(x), int(y)],
            razon="dialogo_si_no_verde", actividad=self.actividad,
            clic=self._dialogo_clics, dialogo=dialogo)
        self._marcar_avance("aviso de jugar encontrado", 6)
        if not self._es_prueba():
            if self._registrar_loop("accion", "clic_aviso", (x, y)):
                return True  # loop: corrida detenida
            self._click((x, y))
        self._learn = {"modo": None, "buenos": 0, "muestras": []}
        if self.estado != "aviso":
            self._set_estado("aviso", "diálogo aceptado, verifico entrada")
        self._set_status("Vi el aviso y clicqué la opción verde; "
                         "verifico que entre al minijuego.")
        return True



    def _correr_sonda(self):
        """Sonda solo lectura; una a la vez y con intervalo mínimo."""
        ahora_s = time.time()
        if getattr(self, "_sonda_corriendo", False):
            log("SONDA_OMITIDA", nota="ya hay una sonda corriendo")
            return
        if ahora_s - getattr(self, "_sonda_ultima_t", 0) < 120:
            log("SONDA_OMITIDA", nota="sonda reciente (<120 s)")
            return
        self._sonda_corriendo = True
        self._sonda_ultima_t = ahora_s
        try:
            self._sonda = sonda_datos_juego()
            ruta = os.path.join(DATA_DIR, "sonda-juego.json")
            _escribir_json_atomico(ruta, self._sonda, indent=1)
            inst = self._sonda.get("instalacion") or {}
            log("SONDA_JUEGO", procesos=len(self._sonda["procesos_juego"]),
                detalle=[(p["nombre"], p["pid"], p["ruta"])
                         for p in self._sonda["procesos_juego"]],
                ventanas=self._sonda["ventanas"].get("ventanas"),
                foco=self._sonda["ventanas"].get("foco_titulo"),
                es_admin=self._sonda["ventanas"].get("es_admin"),
                tecnologia=inst.get("tecnologia_probable"),
                carpeta_instalacion=inst.get("carpeta"),
                archivos_instalacion=[a["nombre"] for a in inst.get("archivos", [])][:60],
                resources=[a["nombre"] for a in inst.get("resources", [])][:60],
                hay_app_asar=inst.get("hay_app_asar"),
                asar_total_archivos=(inst.get("app_asar") or {}).get("total_archivos"),
                asar_nivel_superior=(inst.get("app_asar") or {}).get("nivel_superior"),
                asar_rutas_clave=[a["ruta"] for a in
                                  (inst.get("app_asar") or {}).get("rutas_clave", [])][:30],
                asar_error=(inst.get("app_asar") or {}).get("error"),
                asar_busqueda_conteos=((inst.get("app_asar") or {})
                                       .get("busqueda_minijuegos") or {}).get("conteos"),
                asar_busqueda_limite=((inst.get("app_asar") or {})
                                      .get("busqueda_minijuegos") or {}).get("limite_alcanzado"),
                carpetas_datos=[c["carpeta"] for c in self._sonda["carpetas_datos"]],
                puertos=self._sonda["puertos"],
                claves_local_storage=(self._sonda.get(
                    "claves_local_storage") or {}).get("claves_candidatas"),
                claves_plausibles=(self._sonda.get(
                    "claves_local_storage") or {}).get("claves_plausibles"),
                opciones_depuracion=sorted({
                    op for pr in self._sonda.get("procesos_juego") or []
                    for op in pr.get("opciones_depuracion") or []}),
                identificadores_cercanos=[
                    d.get("nombre") for d in
                    (((inst.get("app_asar") or {}).get(
                        "busqueda_minijuegos") or {}).get(
                            "identificadores_cercanos") or [])][:25],
                cambios_desde_ultima_sonda=self._sonda.get(
                    "cambios_desde_ultima_sonda"),
                cdp_lectura=self._sonda.get("cdp_lectura"),
                siguiente_paso_datos=(self._sonda.get("vias_datos") or {}
                                      ).get("siguiente_paso"),
                vias_datos=self._sonda.get("vias_datos"), archivo=ruta)
            adm = self._sonda.get("admin") or {}
            log("ADMIN_ESTADO", programa_admin=adm.get("programa_admin"),
                juego_elevado=adm.get("juego_elevado"),
                decision=adm.get("decision"),
                partes_con_error=adm.get("partes_con_error"),
                nota="nunca pido administrador; la sonda de solo "
                     "lectura no lo necesita")
            self._revisar_admin()
        except Exception:
            log_error("sonda de datos del juego")
        finally:
            self._sonda_corriendo = False

    def _cdp_revisar_si_aparece(self):
        """Puerto CDP 9222 nuevo (Jose relanzo el juego a mano con
        depuracion, permiso 2026-12-17) -> sonda completa una vez.
        Solo lectura; si ya estaba en la sonda, no se repite."""
        try:
            conocidos = ((getattr(self, "_sonda", None) or {})
                         .get("puertos") or {}).get(
                             "cdp_verificados") or []
            if 9222 in conocidos:
                return False
            if not _verificar_cdp(9222):
                return False
            log("CDP_PUERTO_NUEVO", puerto=9222,
                nota="depuracion remota verificada: corro la "
                     "sonda de solo lectura para leer datos "
                     "directos; el juego no se toca")
            self._correr_sonda()
            return True
        except Exception:
            log_error("revision CDP periodica")
            return False

    def _revisar_admin(self, clics_no_llegan=False):
        """NUNCA pide administrador (Jose 2026-12-17: que no salga
        la ventana de Windows). Si el juego corre elevado, los
        clics no llegan o la sonda se bloquea por permisos, sigue
        sin elevar y el motivo queda en Errores y en el
        diagnostico (admin.bloqueos_por_permisos)."""
        adm = (self._sonda.get("admin") or {}) if self._sonda else {}
        es_admin = adm.get("programa_admin", _es_admin())
        juego_elevado = adm.get("juego_elevado")
        errores = " ".join(str(e.get("error", ""))
                            for e in adm.get("partes_con_error") or [])
        sonda_bloqueada = any(k in errores.lower() for k in (
            "error 5", "acceso denegado", "access is denied",
            "access denied", "permission denied", "permiso denegado"))
        decision = _decision_admin(
            es_admin, juego_elevado,
            clics_no_llegan=clics_no_llegan,
            sonda_bloqueada=sonda_bloqueada)
        bloqueos = decision.get("bloqueos_por_permisos") or []
        # Degradación clara: juego elevado y programa no -> no
        # clicar en loop (Windows bloquea); nunca pedir UAC.
        self._admin_bloqueo_clics = bool(
            juego_elevado and not es_admin)
        if self._admin_bloqueo_clics:
            log("ADMIN_DEGRADADO_SIN_CLICS",
                nota="juego elevado, programa no: no clico en loop "
                     "ni pido administrador; abre el juego normal")
        self._admin_info = dict(adm)
        self._admin_info["nunca_pedir_admin"] = True
        self._admin_info["decision"] = decision
        self._admin_info["bloqueos_por_permisos"] = bloqueos
        log("ADMIN_DECISION", **decision, programa_admin=es_admin,
            juego_elevado=juego_elevado,
            clics_no_llegan=clics_no_llegan,
            sonda_bloqueada=sonda_bloqueada,
            nota="nunca pido administrador; sigo sin elevar")
        motivos = {
            "juego_elevado": "el juego corre como administrador y "
                             "Windows puede bloquear mis clics/teclas",
            "clics_no_llegan": "los clics no estan llegando al juego",
            "sonda_bloqueada": "una parte de la lectura de datos del "
                               "juego se bloqueo por permisos",
        }
        avisados = getattr(self, "_admin_bloqueos_avisados", None)
        if avisados is None:
            avisados = self._admin_bloqueos_avisados = set()
        for bloqueo in bloqueos:
            if bloqueo in avisados:
                continue
            avisados.add(bloqueo)
            log("ADMIN_PERMISOS_BLOQUEADO", motivo=bloqueo,
                detalle=motivos.get(bloqueo, bloqueo),
                programa_admin=es_admin,
                juego_elevado=juego_elevado,
                nota="sigo sin administrador, no pido la ventana "
                     "de Windows; si el juego corre como "
                     "administrador, cerrarlo y abrirlo normal "
                     "quita el bloqueo")
            if bloqueo in ("juego_elevado", "clics_no_llegan"):
                self._set_status(
                    "Ojo: %s. Sigo sin pedir administrador; si "
                    "abres el juego normal (sin administrador) "
                    "los clics llegan seguro."
                    % motivos.get(bloqueo, bloqueo))
        return False

    def _detectar_estado_completo(self, frame, half, full):
        """Foto completa del estado antes de actuar; se anota si cambia."""
        modo_visto, det = self._clasificar(half, full)
        banner = self._detectar_banner(frame)
        balon = self._buscar_plantilla(frame, "balon")
        dardos = self._buscar_plantilla(frame, "dardos")
        items_btn = self._buscar_items(frame)
        vent = self._sonda.get("ventanas", {}) if self._sonda else {}
        ventanas = vent.get("ventanas") or []
        estado = {
            "ventana_juego": list(self._ventana) if self._ventana else None,
            "recorte_ventana": bool(self._ventana),
            "juego_abierto": bool(ventanas or self._ventana or modo_visto or balon or dardos or items_btn),
            "ventana_enfocada": (any(v.get("enfocada") for v in ventanas)
                                 if ventanas else None),
            "inventario_abierto": bool(balon or dardos),
            "boton_items_visible": bool(items_btn),
            "minijuego": modo_visto,
            "pantalla_inicial_probable": bool(
                det.get("pantalla_inicial_probable")),
            "cooldown_banner": ({"segundos": banner[0], "actividad": banner[1]}
                                if banner else None),
            "aviso_jugar_probable": bool(detect_dialogo_si_no(frame)),
        }
        estado["desconocido"] = not (
            estado["juego_abierto"] or banner or items_btn
            or modo_visto or balon or dardos)
        if estado["desconocido"]:
            estado["nota_desconocido"] = ("no se ve ventana/items/"
                                          "banner/minijuego: no "
                                          "asumo que estoy jugando")
        if estado != self._estado_completo:
            log("ESTADO_COMPLETO", **estado)
            self._estado_completo = estado
        if not getattr(self, "_origen_detectado", False) \
                and getattr(self, "running", False):
            self._origen_detectado = True
            if modo_visto:
                self._origen_arranque = (
                    "juego ya iniciado (%s en partida) — se "
                    "continuó desde ahí, sin reiniciar"
                    % NOMBRES_ACTIVIDAD.get(modo_visto, modo_visto))
                self._partida_iniciar(
                    modo_visto, "juego ya iniciado al dar F8")
            elif balon or dardos:
                self._origen_arranque = "inventario abierto"
            elif banner:
                self._origen_arranque = "cooldown visible en banner"
            elif items_btn:
                self._origen_arranque = "mapa (botón ITEMS visible)"
            else:
                self._origen_arranque = ("desconocido: no se ve el "
                                        "juego al arrancar")
            log("ORIGEN_ARRANQUE", origen=self._origen_arranque)
        self._ultimo_estado_completo = time.time()
        return estado

    def _angulo_objetivo_dardos(self):
        """Ángulo detectado (grados) al que disparar: el de esta
        sesión si ya se ajustó, el aprendido guardado, o el inicial
        de la evidencia diag-0227."""
        sesion = getattr(self, "_objetivo_sesion", {}).get("darts")
        if sesion is not None:
            return max(-64.0, min(-8.0, float(sesion)))
        v = self.cfg.get("darts_angulo_objetivo")
        return (max(-64.0, min(-8.0, float(v)))
                if v is not None
                else DARTS_ANGULO_OBJETIVO_INICIAL)

    @staticmethod
    def _hoops_distancia_cercana(distancia_norm, fila_dist):
        """diag-63240a1a: la pred_dy de acierto depende de la
        distancia al aro (corr -0.59, pendiente -1.14 px de
        pred por px de distancia, dist 421-610): mezclar
        distancias daba rango -250..+186 y el objetivo
        saltaba -19 -> -168 -> -32 -> -119 en minutos.
        Con distancia conocida solo cuentan aciertos a
        +-70 px (escala 960) de ella."""
        if distancia_norm is None:
            return True
        if fila_dist is None:
            return False
        try:
            return abs(float(fila_dist)
                       - float(distancia_norm)) <= 70.0
        except Exception:
            return False

    def _hoops_aciertos_rango(self, distancia_norm=None):
        """Rango de pred_dy (escala 960) de aciertos
        CONFIRMADOS a distancia parecida a la actual.
        Antes usaba filas del modelo con |error|<=25 como
        aciertos: un corto con error sintético -18 o un
        paso chico entraban al rango y topaban el objetivo
        donde no encesta."""
        preds = []
        for h in self.cfg.get("hoops_modelo_hist") or []:
            try:
                if h.get("resultado") not in (None, "acierto"):
                    continue
                if h.get("resultado") is None and abs(
                        _hoops_fila_norm(h)[2]) > 15:
                    # Fila vieja sin resultado: solo error
                    # casi cero era acierto; el corto con
                    # cota -18 queda fuera.
                    continue
                if h.get("confirmacion") is not None and \
                        h["confirmacion"] not in _CONFIRMACIONES:
                    continue
                fila_dist = h.get("distancia_x_aro_predicha")
                if fila_dist is None:
                    fila_dist = h.get("distancia_x_aro")
                esc_h = float(h.get("escala_juego") or 1.0)
                if fila_dist is not None:
                    fila_dist = float(fila_dist) / esc_h
                if not self._hoops_distancia_cercana(
                        distancia_norm, fila_dist):
                    continue
                pred = _hoops_fila_norm(h)[0]
                preds.append(pred)
            except Exception:
                pass
        for v in self.cfg.get("hoops_aciertos_pred") or []:
            try:
                if isinstance(v, dict):
                    # filas viejas sin distancia_norm: su
                    # distancia_x_aro era a escala ~1 (960)
                    fila_dist = v.get("distancia_norm")
                    if fila_dist is None:
                        fila_dist = v.get("distancia_x_aro")
                    if not self._hoops_distancia_cercana(
                            distancia_norm, fila_dist):
                        continue
                    preds.append(float(v["pred_norm"]))
                elif distancia_norm is None:
                    preds.append(float(v))
            except Exception:
                pass
        if distancia_norm is not None and len(preds) < 3:
            # Sin aciertos cercanos no hay rango honesto:
            # mejor None que un rango de otra distancia.
            return None
        if not preds:
            return None
        preds.sort()
        # diag-33: rango histórico -260..+117 por filas viejas
        # sin confirmar; rango robusto recortando extremos.
        recorte = int(len(preds) * 0.10) if len(preds) >= 10 else 0
        utiles = preds[recorte:len(preds) - recorte] \
            if recorte else preds
        return {"min": round(utiles[0], 1),
                "max": round(utiles[-1], 1),
                "mediana": round(preds[len(preds) // 2], 1),
                "n": len(preds), "n_utiles": len(utiles)}

    def _objetivo_hoops(self, distancia_norm=None):
        """Objetivo en px de escala 960 (normalizado): el
        mismo objetivo sirve a cualquier resolución. Con
        distancia al aro conocida, los aciertos recientes y
        el rango se filtran a esa distancia (diag-63240a1a:
        sin filtrar el objetivo saltaba >100 px entre tiros
        porque cada acierto era a otra distancia)."""
        sesion = getattr(self, "_objetivo_sesion", {}).get("hoops")
        objetivo = (float(sesion) if sesion is not None else
                    float(self.cfg.get("hoops_target_dy", 0) or 0))
        recientes = []
        for v in (self.cfg.get("hoops_aciertos_pred")
                  or [])[-12:]:
            try:
                if isinstance(v, dict):
                    fila_dist = v.get("distancia_norm")
                    if fila_dist is None:
                        fila_dist = v.get("distancia_x_aro")
                    if not self._hoops_distancia_cercana(
                            distancia_norm, fila_dist):
                        continue
                    recientes.append(float(v["pred_norm"]))
                elif distancia_norm is None:
                    recientes.append(float(v))
            except Exception:
                pass
        recientes = recientes[-3:]
        if recientes:
            recientes.sort()
            mediana_rec = recientes[len(recientes) // 2]
            if abs(objetivo - mediana_rec) > 25.0:
                return float(mediana_rec)
        rango = self._hoops_aciertos_rango(distancia_norm)
        if rango and not (rango["min"] - 25 <= objetivo
                          <= rango["max"] + 25):
            return float(rango["mediana"])
        return objetivo

    def _registrar_historial(self, modo, control, error):
        hist = self.cfg.setdefault("aprendizaje_hist",
                                   {"darts": [], "hoops": []})
        lista = hist.setdefault(modo, [])
        lista.append([round(float(control), 2), round(float(error), 1)])
        del lista[:-12]
        return lista[:-1]  # historial previo a este tiro

    def _darts_modelo(self):
        hist = self.cfg.get("darts_modelo_hist") or []
        clave = (len(hist), round(self._angulo_objetivo_dardos(), 2),
                 hist[-1].get("error_norm") if hist else None,
                 hist[-1].get("viento_mph") if hist else None,
                 hist[-1].get("mano_y") if hist else None)
        cache = getattr(self, "_darts_modelo_cache", None)
        if cache and cache[0] == clave:
            return cache[1], cache[2]
        beta = _darts_modelo_ajustar(hist, self._angulo_objetivo_dardos())
        residuos = []
        hist_aprendible = []
        for h in hist:
            if not _darts_fila_aprendible(h):
                continue
            hist_aprendible.append(h)
            try:
                mano_h = ([h["mano_x"], h["mano_y"]]
                          if h.get("mano_x") is not None
                          and h.get("mano_y") is not None
                          else None)
                residuos.append(float(h["error_norm"]) -
                                _darts_modelo_predecir(
                                    beta, h["pred_deg"], h["omega"],
                                    h["lat_ms"],
                                    dist_px=h.get("dist_px")
                                    or 514.0,
                                    viento_mph=h.get("viento_mph"),
                                    viento_dir=h.get("viento_dir"),
                                    mano=mano_h,
                                    rojo_cy=h.get("rojo_cy"),
                                    mano_vy=h.get(
                                        "mano_vy_px_s"),
                                    mano_rel_y=h.get(
                                        "mano_rel_y")))
            except Exception:
                pass
        # diag-63240a1a: confianza decia «60 tiros» con 13
        # filas sin confirmar que no enseñan (47 reales).
        conf = _modelo_confianza(hist_aprendible, residuos)
        if len(hist_aprendible) >= 10 and not (
                1.5 <= beta[1] <= 8.0):
            # diag-c3b343f6: pendiente colapsada 0.09 por un
            # outlier; no adoptar beta insana.
            log("MODELO_DARDOS_RECHAZADO", beta=[round(v,2) for v in beta],
                nota="pendiente fuera de [1.5,8]: uso prior")
            obj = self._angulo_objetivo_dardos()
            beta = [-3.5 * (obj + 45.0), 3.5, 0.0, 0.0, 0.0,
                    2.9, 0.0, 20.0, 0.0]
            conf = dict(conf, nivel="baja")
        self._darts_modelo_cache = (clave, beta, conf)
        return beta, conf

    def _hoops_modelo(self):
        hist = self.cfg.get("hoops_modelo_hist") or []
        clave = (len(hist), round(self._objetivo_hoops(), 2),
                 hist[-1].get("error_x") if hist else None)
        cache = getattr(self, "_hoops_modelo_cache", None)
        if cache and cache[0] == clave:
            return cache[1], cache[2]
        beta = _hoops_modelo_ajustar(hist, self._objetivo_hoops())
        hist_ok = [h for h in hist if isinstance(h, dict)
                   and h.get("error_fuente") not in
                   ("sintetico", "rebote_cota", "no_fiable")
                   # diag-33: confianza «alta» con 27 filas
                   # viejas sin resultado/confirmación.
                   and (h.get("confirmacion") in _CONFIRMACIONES
                        or h.get("resultado") in
                        ("acierto", "corto", "largo"))
                   and not _hoops_resultado_imposible(
                       _hoops_fila_norm(h)[2])]
        residuos = []
        for h in hist_ok:
            try:
                pred, vel, err, dist, _esc, aro_vx = \
                    _hoops_fila_norm(h)
                residuos.append(err - _hoops_modelo_predecir(
                    beta, pred, vel, distancia_x_aro=dist,
                    aro_vx_px_s=aro_vx))
            except Exception:
                pass
        # direcciones_vistas de canastas = signo de velocidad
        hist_dir = [{"omega": (50 if _hoops_fila_norm(h)[1] > 20 else
                               -50 if _hoops_fila_norm(h)[1] < -20 else 0)}
                    for h in hist_ok]
        conf = _modelo_confianza(hist_dir, residuos)
        if len(hist_ok) >= 10 and not (-2.0 <= beta[1] <= -0.3):
            # diag-c3b343f6: pendiente ~0 (lazo cerrado) y
            # confianza alta falsa. Prior + confianza baja.
            log("MODELO_CANASTAS_RECHAZADO",
                beta=[round(v,2) for v in beta],
                nota="pendiente fuera de [-2,-0.3]: uso prior")
            beta = [float(self._objetivo_hoops()), -1.0, 0.0,
                    0.0, 0.0, -60.0]
            conf = dict(conf, nivel="baja")
        self._hoops_modelo_cache = (clave, beta, conf)
        return beta, conf

    def _texto_modelo_dardos(self):
        _, conf = self._darts_modelo()
        tip = ("±%.0fpx" % conf["error_tipico_px"]
               if conf["error_tipico_px"] is not None else "sin medir")
        return ("Modelo dardos (ángulo+dirección+velocidad+latencia"
                "+viento+mano/distancia): "
                "objetivo base %.0f° · confianza %s "
                "(%d tiros guardados, residuo histórico %s)"
                % (self._angulo_objetivo_dardos(), conf["nivel"],
                   conf["tiros"], tip))

    def _texto_modelo_hoops(self):
        _, conf = self._hoops_modelo()
        tip = ("±%.0fpx" % conf["error_tipico_px"]
               if conf["error_tipico_px"] is not None else "sin medir")
        return ("Modelo canastas (diferencia+velocidad+latencia"
                "+aro lateral): "
                "objetivo base %.0f · confianza %s "
                "(%d tiros guardados, residuo histórico %s)"
                % (self._objetivo_hoops(), conf["nivel"],
                   conf["tiros"], tip))

    def _latencia_press_ms(self, det):
        """Latencia frame->presión medida en este clic:
        frame_a_clic + lo que el clic tardó sobre el hold
        nominal (65 ms). diag-1e716141: 137-156 ms reales
        contra 105 asumidos en cada fila del modelo."""
        ts = (det or {}).get("clic_timestamps") or {}
        try:
            frame_a_clic = float(ts["frame_a_clic_ms"])
            real = float(ts["latencia_real_ms"])
        except Exception:
            return None
        return max(70.0, min(320.0,
                              frame_a_clic + max(0.0, real - 65.0)))

    def _latencia_total_ms(self):
        """Latencia para predecir el próximo disparo: EMA de
        la medida en clics reales; sin medida, cfg + 70."""
        medida = getattr(self, "_latencia_press_ema", None)
        if medida:
            return max(70.0, min(320.0, float(medida)))
        return max(70.0, min(320.0,
                              float(self.cfg.get(
                                  "latency_ms") or 35) + 70.0))

    def _registrar_modelo_dardos(self, det, error_y, dist_px,
                                 extra=None):
        """Cada tiro observado ensena al modelo completo y queda
        prediccion vs impacto real en log/diagnostico."""
        if det.get("pred_angulo_deg") is None or not dist_px:
            return
        hist = self.cfg.setdefault("darts_modelo_hist", [])
        mano = det.get("mano") or [None, None]
        # Recalcular el ángulo al presionar con la latencia
        # REAL de este clic: la fila enseña el tiro que hubo,
        # no el que se creyó al decidir.
        lat_press = self._latencia_press_ms(det)
        omega = float(det.get("omega_deg_s") or 0)
        pred_deg = float(det["pred_angulo_deg"])
        if lat_press is not None and det.get("angulo_deg") is not None:
            pred_deg = float(det["angulo_deg"]) \
                + omega * lat_press / 1000.0
            ema = getattr(self, "_latencia_press_ema", None)
            self._latencia_press_ema = (
                lat_press if ema is None
                else 0.6 * ema + 0.4 * lat_press)
        fila = {
            "pred_deg": round(pred_deg, 2),
            "pred_deg_decision": round(
                float(det["pred_angulo_deg"]), 2),
            "omega": round(float(det.get("omega_deg_s") or 0), 1),
            "lat_ms": round(float(lat_press
                                  or det.get("latencia_total_ms")
                                  or 160), 1),
            "error_norm": round(float(error_y) * 514.0 / float(dist_px), 1),
            "error_y": round(float(error_y), 1),
            "prediccion_error_px": det.get("prediccion_error_px"),
            "direccion": det.get("direccion"),
            # features barra/plataforma (video 2026-12-17)
            "viento_mph": det.get("viento_mph"),
            "viento_dir": det.get("viento_dir"),
            "viento_dir_x": det.get("viento_dir_x"),
            "mano_x": mano[0], "mano_y": mano[1],
            "rojo_cx": det.get("rojo_cx"),
            "rojo_cy": det.get("rojo_cy"),
            "mano_rel_y": (round(_darts_mano_rel_y(
                mano[1], det.get("rojo_cy")), 1)
                if mano[1] is not None else None),
            "mano_vy_px_s": det.get("mano_vy_px_s"),
            "dist_px": round(float(dist_px), 1)}
        if extra:
            for clave in ("segmento", "resultado", "bust_activo",
                          "life_activo", "suma_vida",
                          "descuenta_vida", "vidas_antes",
                          "vidas_despues", "confirmacion",
                          "error_fuente"):
                if extra.get(clave) is not None:
                    fila[clave] = extra[clave]
        hist.append(fila)
        del hist[:-60]
        beta, conf = self._darts_modelo()
        log("MODELO_DARDOS", tiros=len(hist),
            prediccion_error_px=det.get("prediccion_error_px"),
            error_real_px=round(float(error_y), 1),
            residuo_px=(round(float(error_y) -
                              float(det["prediccion_error_px"]), 1)
                        if det.get("prediccion_error_px") is not None
                        else None),
            direccion=det.get("direccion"),
            viento_mph=det.get("viento_mph"),
            viento_dir=det.get("viento_dir"),
            mano=det.get("mano"), dist_px=round(float(dist_px), 1),
            segmento=(extra or {}).get("segmento"),
            resultado=(extra or {}).get("resultado"),
            omega_deg_s=det.get("omega_deg_s"),
            latencia_total_ms=det.get("latencia_total_ms"),
            beta=[round(v, 3) for v in beta], confianza=conf,
            nota="angulo+direccion+velocidad+latencia+viento+"
                 "mano/distancia predicen el impacto; el "
                 "modelo se reajusta con cada tiro")
        self._persistir()

    def _registrar_modelo_hoops(self, detalle, error_x):
        """Solo errores MEDIDOS de resultados confirmados
        (quien llama ya filtró con _aprendizaje_permitido).
        Guardado normalizado a escala 960 + latencia real."""
        if detalle.get("prediccion") is None:
            return
        escala = float(detalle.get("escala_juego") or 1.0)
        if _hoops_resultado_imposible(
                float(error_x) / escala):
            log("MODELO_CANASTAS_RECHAZADO",
                error_x=round(float(error_x), 1),
                nota="error imposible: no entra al modelo")
            return
        lat_press = self._latencia_press_ms(detalle)
        pred = float(detalle["prediccion"])
        vel = float(detalle.get("velocidad_px_s") or 0)
        if lat_press is not None \
                and detalle.get("diferencia") is not None:
            pred = float(detalle["diferencia"]) \
                + vel * lat_press / 1000.0
            ema = getattr(self, "_latencia_press_ema", None)
            self._latencia_press_ema = (
                lat_press if ema is None
                else 0.6 * ema + 0.4 * lat_press)
        hist = self.cfg.setdefault("hoops_modelo_hist", [])
        hist.append({
            "pred_dy": round(pred, 1),
            "pred_dy_norm": round(pred / escala, 1),
            "vel": round(vel, 1),
            "vel_norm": round(vel / escala, 1),
            "error_x": round(float(error_x), 1),
            "error_norm": round(float(error_x) / escala, 1),
            "escala_juego": round(escala, 3),
            "lat_ms": (round(lat_press, 1)
                       if lat_press else None),
            "distancia_x_aro": detalle.get("distancia_x_aro"),
            "distancia_x_aro_predicha": detalle.get(
                "distancia_x_aro_predicha"),
            "aro_cx": detalle.get("aro_cx"),
            "aro_vx_px_s": detalle.get("aro_vx_px_s"),
            "aro_vx_norm": (round(float(
                detalle["aro_vx_px_s"]) / escala, 1)
                if detalle.get("aro_vx_px_s") is not None
                else None),
            "aro_vy_px_s": detalle.get("aro_vy_px_s"),
            "plataforma_cy": detalle.get("plataforma_cy"),
            "aro_cy": detalle.get("aro_cy"),
            "resultado": detalle.get("resultado"),
            "confirmacion": detalle.get("confirmacion"),
            "error_fuente": detalle.get("error_fuente"),
            "prediccion_error_px": detalle.get(
                "prediccion_error_px")})
        del hist[:-60]
        beta, conf = self._hoops_modelo()
        log("MODELO_CANASTAS", tiros=len(hist),
            prediccion_error_px=detalle.get("prediccion_error_px"),
            error_real_px=round(float(error_x), 1),
            velocidad_px_s=detalle.get("velocidad_px_s"),
            escala_juego=round(escala, 3),
            beta=[round(v, 3) for v in beta], confianza=conf,
            nota="dy+velocidad+distancia normalizados por "
                 "escala; solo resultados confirmados")
        self._persistir()

    def _ajustar_angulo_objetivo(self, error_y, dist_px, contexto,
                                 angulo_disparo=None,
                                 objetivo_efectivo=None,
                                 registrar_historial=True):
        """Corrección rápida del ángulo objetivo (diag-0311).

        La vieja usaba el modelo geométrico atan(error/distancia)
        ~9 px/grado y desde el objetivo: con error +188 px mandó el
        objetivo a -31.75°, inalcanzable en partida, y el programa
        se quedó 45 s sin disparar. La sensibilidad real medida es
        ~39 px/grado a 514 px de distancia (a -26° cruzó 103 px
        arriba del rojo; a -18.7°, 188 px abajo). Ahora: salto
        proporcional desde el ángulo REAL del disparo, pendiente
        empírica por secante con el tiro anterior y amortiguación
        si el error cambió de signo. El objetivo solo se guarda en
        calibracion.json con evidencia de cercanía (|error|<=90 px
        o acierto); si no, vive en la sesión y el historial sí se
        guarda para estimar la pendiente la próxima vez."""
        if not dist_px:
            return None
        antes = self._angulo_objetivo_dardos()
        if abs(float(error_y)) > 320.0 * float(dist_px) / 514.0:
            log("APRENDIZAJE_ANGULO_RECHAZADO_IMPOSIBLE",
                error_y=round(float(error_y), 1),
                nota="error imposible: objetivo intacto")
            return antes
        control = (float(angulo_disparo) if angulo_disparo is not None
                   else antes)
        escala = float(dist_px) / 514.0
        hist_previo = (self._registrar_historial(
            "darts", control, float(error_y) / escala)
            if registrar_historial else
            list((self.cfg.get("aprendizaje_hist") or {})
                 .get("darts") or []))
        # Pendiente del modelo si ya aprendió signo/magnitud;
        # forzar +12 corregía al revés con la evidencia real.
        try:
            beta_m, _c = self._darts_modelo()
            pendiente_modelo = beta_m[1] * escala
        except Exception:
            pendiente_modelo = 0.0
        pendiente_defecto = (pendiente_modelo
                             if abs(pendiente_modelo) >= 0.8
                             else 6.0 * escala)
        despues, pendiente, amort = _correccion_rapida(
            control, float(error_y), hist_previo,
            pendiente_defecto=pendiente_defecto,
            pendiente_min=-30.0 * escala,
            pendiente_max=30.0 * escala,
            ganancia=0.9, secante_min=0.8 * escala,
            delta_max=7.0 if abs(float(error_y)) > 120 * escala else 10.0)
        # Conservar el desfase disparo/objetivo solo si se disparó
        # al objetivo real; si el efectivo estaba topado a lo
        # alcanzable, ese desfase contaminaría el objetivo guardado.
        if objetivo_efectivo is None or abs(float(objetivo_efectivo) - antes) <= 0.15:
            despues = despues + (antes - control)
        # diag-33: el desfase antes-control se sumaba DESPUES
        # del delta_max y el objetivo salto -8 -> -39 en 3
        # tiros de segmento. Tope al movimiento final.
        despues = antes + max(-3.0, min(3.0, despues - antes))  # diag-f8732837: secante ruidosa oscilaba +-7
        despues = max(-64.0, min(-8.0, despues))  # rango alcanzable del dardo
        if not hasattr(self, "_objetivo_sesion"):
            self._objetivo_sesion = {}
        self._objetivo_sesion["darts"] = round(despues, 2)
        guardado = abs(float(error_y)) <= 90.0 * escala
        # v48: doble aprendizaje — con modelo sano (n>=15) la
        # rápida mueve sesión, no el objetivo cfg (ancla prior).
        try:
            if (_c or {}).get("tiros", 0) >= 15:
                guardado = False
        except Exception:
            pass
        if guardado:
            self.cfg["darts_angulo_objetivo"] = round(despues, 2)
        self._persistir()
        log("APRENDIZAJE_ANGULO_DARDOS", contexto=contexto,
            error_y=round(float(error_y), 1), dist_px=round(float(dist_px)),
            angulo_disparo=round(control, 2),
            angulo_objetivo_antes=round(antes, 2),
            angulo_objetivo_despues=round(despues, 2),
            pendiente_px_grado=round(pendiente, 1),
            amortiguado=amort, guardado_en_cfg=guardado,
            nota="salto proporcional desde el ángulo real del disparo")
        return despues

    def _ajustar_objetivo_hoops(self, error_x, detalle, contexto,
                                registrar_historial=True):
        """Salto proporcional del objetivo de canastas.

        Antes: paso de 4-15 px por tiro según una distancia gruesa;
        desde un objetivo contaminado hacían falta muchos tiros.
        Ahora manda el error cuantitativo firmado respecto al centro
        del aro y la dy REAL del disparo (predicción al clicar):
        pendiente empírica ~-2 px de error por px de dy (a dy~25 el
        balón rebota corto; a dy~0 entra, diag-0223/0305), secante
        con el tiro anterior y amortiguación si cambió de signo.
        Solo se guarda en cfg con cercanía (|error|<=60 px) o
        acierto; el historial siempre se guarda."""
        escala = float((detalle or {}).get("escala_juego")
                       or 1.0)
        error_norm = float(error_x) / escala
        # Objetivo/rango a la distancia de ESTE tiro, no
        # mezclando aciertos a otra distancia (diag-63240a1a)
        _dist_det = (detalle or {}).get("distancia_x_aro")
        distancia_norm = (float(_dist_det) / escala
                          if _dist_det is not None else None)
        if _hoops_resultado_imposible(error_norm):
            log("APRENDIZAJE_HOOPS_RECHAZADO_IMPOSIBLE",
                error_x=round(float(error_x), 1), contexto=contexto,
                nota="error imposible: objetivo e historial "
                     "quedan como estaban")
            return self._objetivo_hoops(distancia_norm)
        # diag-00fcca33: aciertos confirmados por Score con
        # error medido -81/+70 px (aro teletransportado): el
        # acierto cuenta, pero ese error no enseña (un balon
        # que entra no pasa a 70 px del centro).
        if (detalle or {}).get("resultado") == "acierto" \
                and abs(error_norm) > 45.0:
            log("APRENDIZAJE_HOOPS_ACIERTO_SIN_ERROR_FIABLE",
                error_x=round(float(error_x), 1),
                contexto=contexto,
                nota="acierto confirmado, error no fiable: "
                     "objetivo sin mover por este tiro")
            return self._objetivo_hoops(distancia_norm)
        antes = self._objetivo_hoops(distancia_norm)
        control = detalle.get("control_norm",
                              detalle.get("control_disparo"))
        control = (float(control) / (escala if detalle.get(
            "control_norm") is None else 1.0)
            if control is not None else antes)
        hist_previo = (self._registrar_historial(
            "hoops", control, error_norm)
            if registrar_historial else
            list((self.cfg.get("aprendizaje_hist") or {})
                 .get("hoops") or []))
        # Con pocos tiros el objetivo se mueve poco: un salto
        # grande con 1-2 observaciones fue lo que lo dejó en
        # -56, lejos del rango de aciertos -121..-88.
        n_hist = len(hist_previo)
        # diag-fedee: saltos de 40-50/tiro (-103->-8->-47->-98)
        # perseguían ruido; paso corto y que el modelo aprenda.
        delta_max = 8.0 if n_hist < 4 else 10.0  # diag-f8732837
        try:
            beta_h, _c = self._hoops_modelo()
            pendiente_modelo = beta_h[1]
            if _c.get("nivel") == "alta":
                # Modelo sano manda; el rapido no pelea.
                return antes
        except Exception:
            pendiente_modelo = 0.0
        despues, pendiente, amort = _correccion_rapida(
            control, error_norm, hist_previo,
            pendiente_defecto=(pendiente_modelo
                               if abs(pendiente_modelo) >= 0.4
                               else -1.0),
            pendiente_min=-6.0, pendiente_max=6.0,
            ganancia=0.9, secante_min=0.3,
            delta_max=delta_max)
        # La predicción al clicar difiere del objetivo dentro de la
        # tolerancia; conservar la mitad de ese desfase.
        despues = despues + 0.5 * (antes - control)
        rango = self._hoops_aciertos_rango(distancia_norm)
        if rango:
            despues = max(rango["min"] - 20.0,
                          min(rango["max"] + 20.0, despues))
        elif distancia_norm is not None:
            # Sin aciertos a esta distancia el objetivo real
            # puede salir de [-140,40] (diag-63240a1a: pred de
            # acierto -250 a dist 561, +186 a dist 428): tope
            # ancho de la evidencia, no el de otra distancia.
            despues = max(-260.0, min(200.0, despues))
        else:
            # La dif real de acierto llega a -121: el tope viejo
            # [-30,30] hacía imposible el objetivo correcto.
            despues = max(-140.0, min(40.0, despues))
        # Tope salto final +-15/tiro (mediana/rango al
        # cambiar de distancia saltaba >100 en c3b343f6).
        despues = antes + max(-15.0, min(15.0, despues - antes))
        if not hasattr(self, "_objetivo_sesion"):
            self._objetivo_sesion = {}
        self._objetivo_sesion["hoops"] = round(despues, 1)
        guardado = abs(error_norm) <= 60.0 or contexto == "acierto"
        if guardado:
            self.cfg["hoops_target_dy"] = round(despues, 1)
        self._persistir()
        log("APRENDIZAJE_HOOPS_RAPIDO", contexto=contexto,
            error_x=round(float(error_x), 1),
            control_disparo=round(control, 1),
            objetivo_antes=round(antes, 1),
            objetivo_despues=round(despues, 1),
            pendiente=round(pendiente, 2), amortiguado=amort,
            guardado_en_cfg=guardado,
            nota="salto proporcional al error contra el centro del aro")
        return despues

    # ---------- barra superior dardos: viento/Bust/Life ----------
    def _asegurar_viento(self):
        cfg = getattr(self, "cfg", None) or {}
        for clave, defecto in (
                ("_viento_ultimo_ocr", 0.0),
                ("_viento_ultimo_chequeo", 0.0),
                ("_viento_pendiente", None),
                ("_viento_hilo", None),
                ("_viento_banner_prev", False),
                ("_viento_cian_prev", None),
                ("_viento_leido_t", None),
                ("_viento_dir_x", None),
                ("_viento_angulo_deg", None),
                ("_darts_bust_activo",
                 cfg.get("darts_bust_activo")),
                ("_darts_life_activo",
                 cfg.get("darts_life_activo")),
                ("_darts_vidas_est",
                 cfg.get("darts_vidas_est", 3)),
                ("_viento_gen", 0),
                ("_darts_rojos_partida", 0)):
            if not hasattr(self, clave):
                setattr(self, clave, defecto)

    def _viento_estado(self):
        self._asegurar_viento()
        cfg = self.cfg
        return {"viento_mph": cfg.get("wind_mph"),  # None=sin leer, no 0 inventado (f8732837)
                "viento_dir": cfg.get("wind_dir", 0),
                "viento_dir_x": self._viento_dir_x,
                "viento_angulo_deg": self._viento_angulo_deg,
                "viento_leido_t": self._viento_leido_t,
                "bust_activo": self._darts_bust_activo,
                "life_activo": self._darts_life_activo,
                "vidas_est": self._darts_vidas_est}

    def _aplicar_barra_dardos(self, parse, flecha=None,
                              fuente="ocr", frame=None):
        """Aplica una lectura OCR+flecha a cfg/estado. mph sin
        flecha legible -> viento_dir None (sin leer, no se
        inventa ni se aplica en la fórmula); leyenda solo se
        afirma al verla (Bust/+1 Life), nunca se apaga por
        ausencia en un OCR flojo."""
        self._asegurar_viento()
        cfg = self.cfg
        antes = (cfg.get("wind_mph"), cfg.get("wind_dir"),
                 self._darts_bust_activo,
                 self._darts_life_activo)
        mph = parse.get("viento_mph")
        if mph is not None:
            cfg["wind_mph"] = mph
            if not mph:
                cfg["wind_dir"] = 0
                self._viento_dir_x = 0
                self._viento_angulo_deg = None
            elif flecha and flecha.get("viento_dir") is not None:
                cfg["wind_dir"] = flecha["viento_dir"]
                self._viento_dir_x = flecha.get("viento_dir_x")
                self._viento_angulo_deg = flecha.get(
                    "viento_angulo_deg")
            else:
                cfg["wind_dir"] = None
                self._viento_dir_x = None
                self._viento_angulo_deg = None
            self._viento_leido_t = round(time.time(), 3)
        if parse.get("bust_activo"):
            self._darts_bust_activo = True
        if parse.get("life_activo"):
            self._darts_life_activo = True
        cfg["darts_bust_activo"] = self._darts_bust_activo
        cfg["darts_life_activo"] = self._darts_life_activo
        cfg["darts_vidas_est"] = self._darts_vidas_est
        estado = self._viento_estado()
        cambio = antes != (cfg.get("wind_mph"),
                           cfg.get("wind_dir"),
                           self._darts_bust_activo,
                           self._darts_life_activo)
        self._recop_registrar("viento_dardos", {
            "fuente": fuente, "cambio": cambio,
            "parse": parse, "flecha": flecha, **estado})
        if cambio:
            log("VIENTO_DARDOS", fuente=fuente,
                banner_viento=parse.get("banner_viento"),
                banner_bust=parse.get("banner_bust"),
                texto=(parse.get("texto") or "")[:120],
                nota="viento/leyenda leídos de la barra "
                     "superior; dir None = dirección sin leer",
                **estado)
            if frame is not None:
                # frame ya es el recorte de la barra superior
                self._recop_frame(frame, "darts-barra-viento",
                                  estado)
            self._persistir()
        return estado

    def _viento_refrescar(self, frame, forzar=False):
        """Refresco sin bajar fps: chequeo barato (flecha
        cian + banner gris + corazones) como mucho cada
        0,4 s sobre el frame amplio ya capturado, y OCR de
        Windows en hilo aparte cada ~4 s, o enseguida si
        aparece el banner gris o cambia la flecha cian
        (viento cambiado). Devuelve el hilo OCR o None."""
        if frame is None or not hasattr(frame, "shape"):
            return None
        self._asegurar_viento()
        ahora = time.time()
        if not forzar and ahora - self._viento_ultimo_chequeo < 0.4:
            return None
        self._viento_ultimo_chequeo = ahora
        try:
            flecha = _direccion_flecha_viento(frame)
            _sv, _sinfo = _segmentar_score(frame)
            hud_y = _sinfo.get("fila_y")
            if hud_y is not None:
                # _segmentar_score normaliza a 960 de ancho;
                # frame amplio va a mitad: sin escalar, el
                # recorte OCR caia fuera del HUD («uteOn»).
                hud_y = hud_y * frame.shape[1] / 960.0
            banner = _banner_gris_dardos(frame, hud_y=hud_y)
            vidas = _contar_vidas_dardos(frame)
        except Exception:
            return None
        if vidas is not None:
            self._darts_vidas_est = vidas
            self.cfg["darts_vidas_est"] = vidas
        cian = flecha is not None
        disparar = bool(
            forzar
            or (banner["presente"]
                and not self._viento_banner_prev)
            or (self._viento_cian_prev is not None
                and cian != self._viento_cian_prev)
            or ahora - self._viento_ultimo_ocr >= 4.0)
        self._viento_banner_prev = banner["presente"]
        self._viento_cian_prev = cian
        if not disparar or self._viento_pendiente:
            return None
        if ahora - self._viento_ultimo_ocr < 1.2 and not forzar:
            return None
        self._viento_ultimo_ocr = ahora
        _gen_viento = getattr(self, "_viento_gen", 0)
        _token_viento = (_gen_viento, ahora)
        self._viento_pendiente = _token_viento
        H, W = frame.shape[:2]
        # Recorte anclado al HUD: con bandas, el 30% superior
        # era bosque y el OCR no leía el viento (diag-1e716141).
        esc_w = _escala_juego(W)
        if hud_y is None:
            # diag-63240a1a: sin fila Score el recorte OCR era
            # titulo/ventana («uteOn»). Anclar a la geometria
            # del contenido 960x573 centrado (HUD dardos).
            hud_y = (max(0.0, (H - 573.0 * esc_w) / 2.0)
                     + 75 * esc_w)
        y_top = int(max(0, (hud_y - 70 * esc_w)
                        if hud_y is not None else 0))
        y_bot = int(min(H, (hud_y + 110 * esc_w)
                        if hud_y is not None else H * 0.30))
        # Recorte ancho: leyenda +1/Bust a la izquierda,
        # Wind al centro y banner de texto que se sale del
        # 0.80W viejo quedaban cortados para el OCR.
        copia = frame[y_top:y_bot,
                      int(W * 0.02):int(W * 0.92)].copy()
        barra = frame[y_top:y_bot, :int(W * 0.85)].copy()
        def _hilo():
            try:
                texto = self._ocr_windows(copia, forzar=True)
                parse = _parsear_barra_dardos_ocr(texto)
                if parse["viento_mph"] is None \
                        and not parse["bust_activo"] \
                        and not parse["life_activo"]:
                    # sin leer: queda registrado con la
                    # flecha vista, cfg no se toca
                    self._recop_registrar(
                        "viento_dardos_sin_leer", {
                            "texto": (texto or "")[:160],
                            "flecha": flecha,
                            "banner_gris": banner})
                    log("VIENTO_DARDOS_SIN_LEER",
                        texto=(texto or "")[:120],
                        flecha=flecha,
                        nota="OCR no leyó mph/leyenda; "
                             "no invento viento")
                elif _gen_viento != getattr(
                        self, "_viento_gen", 0):
                    log("VIENTO_OCR_DESCARTADO_PARTIDA_VIEJA",
                        nota="OCR de la partida anterior: no "
                             "aplico Bust/viento tras reset")
                else:
                    self._aplicar_barra_dardos(
                        parse, flecha, fuente="ocr_barra",
                        frame=barra)
            except Exception:
                log_error("OCR viento dardos")
            finally:
                if self._viento_pendiente == _token_viento:
                    self._viento_pendiente = None
        hilo = threading.Thread(target=_hilo, daemon=True)
        self._viento_hilo = hilo
        try:
            hilo.start()
        except Exception:
            if self._viento_pendiente == _token_viento:
                self._viento_pendiente = None
            log_error("arrancar OCR viento dardos")
            return None
        return hilo

    def _score_leer(self, frame, cuando=""):
        """Score del juego por glifos (síncrono, barato); si el
        dígito no tiene plantilla, OCR de Windows en hilo aparte
        lo lee y etiqueta el glifo para la próxima. Devuelve
        valor|None y deja evidencia en la recopilación."""
        valor, info = _segmentar_score(
            frame, self.cfg.get("score_digitos_aprendidos"))
        if valor is not None:
            self._score_ultimo = {"valor": valor,
                                  "t": time.time(),
                                  "cuando": cuando,
                                  "fuente": "glifos"}
            return valor
        if info.get("glifos"):
            self._recop_registrar("score_sin_leer", {
                "cuando": cuando, "motivo": info.get("motivo"),
                "candidatos": info.get("candidatos")})
            self._score_ocr_async(frame, info, cuando)
        return None

    def _score_ocr_async(self, frame, info, cuando):
        if getattr(self, "_score_ocr_pendiente", None):
            return
        if time.time() - getattr(self, "_score_ocr_ultimo", 0) < 10:
            return
        self._score_ocr_ultimo = time.time()
        _token_score = self._score_ocr_ultimo
        self._score_ocr_pendiente = _token_score
        H, W = frame.shape[:2]
        esc_w = _escala_juego(W)
        fila_y = (info or {}).get("fila_y")
        y_top = int(max(0, fila_y - 55 * esc_w)) \
            if fila_y is not None else 0
        y_bot = int(min(H, fila_y + 45 * esc_w)) \
            if fila_y is not None else int(H * 0.24)
        copia = frame[y_top:y_bot, :int(W * 0.30)].copy()
        glifos = info.get("glifos") or []
        def _hilo():
            try:
                texto = self._ocr_windows(copia, forzar=True)
                m = re.search(r"[Ss]core\D*(\d{1,3})", texto or "")
                if m:
                    valor = int(m.group(1))
                    _ult = getattr(self, "_score_ultimo", None)
                    if not (_ult and _ult.get("t", 0)
                            > _token_score):
                        self._score_ultimo = {
                            "valor": valor, "t": time.time(),
                            "cuando": cuando, "fuente": "ocr"}
                    log("SCORE_OCR", score=valor, cuando=cuando,
                        texto=(texto or "").replace(
                            "\n", " | ")[:120])
                    # etiquetar glifos dígito a dígito
                    if len(str(valor)) == len(glifos):
                        aprendidos = dict(self.cfg.get(
                            "score_digitos_aprendidos") or {})
                        for ch, bmp in zip(str(valor), glifos):
                            if ch not in _SCORE_GLIFOS:
                                lista = aprendidos.setdefault(ch, [])
                                if bmp not in lista and len(lista) < 3:
                                    lista.append(bmp)
                        self.cfg["score_digitos_aprendidos"] = \
                            aprendidos
                        self._persistir()
                else:
                    self._recop_registrar("score_ocr_sin_leer", {
                        "cuando": cuando,
                        "texto": (texto or "")[:160]})
            except Exception:
                log_error("OCR score async")
            finally:
                if self._score_ocr_pendiente == _token_score:
                    self._score_ocr_pendiente = None
        _hilo_score = threading.Thread(
            target=_hilo, daemon=True)
        try:
            _hilo_score.start()
        except Exception:
            if self._score_ocr_pendiente == _token_score:
                self._score_ocr_pendiente = None
            log_error("arrancar OCR score")

    def _resultado_auto(self, modo, resultado, detalle=None):
        # Jose 2026-12-17: capturas de CADA tiro (antes y clic
        # ya se guardaron al clicar; aqui el resultado, acierte
        # o falle) dentro del diagnostico, nunca sueltas por
        # WhatsApp, para ver que esta haciendo mal.
        _d0 = detalle or {}
        det_cap = {"motivo_captura":
                   "tiro %s: resultado=%s predicho=%s real=%s "
                   "residuo=%s" % (
                       modo, resultado,
                       _d0.get("prediccion_error_px"),
                       _d0.get("error_y", _d0.get("error_x")),
                       _d0.get("residuo_px")),
                   "error_real_px": _d0.get(
                       "error_y", _d0.get("error_x")),
                   "prediccion_error_px": _d0.get(
                       "prediccion_error_px")}
        self._captura_fallo(
            "tiro-resultado-" + str(resultado), modo, det_cap)
        detalle0 = dict(detalle or {})
        # COMPUERTA (Jose: «que sepa aprender cuando falla y
        # cuando no»): solo resultados CONFIRMADOS cuentan
        # acierto/fallo y mueven objetivo/modelo/historial.
        # no_observable, ambiguos y errores sintéticos no.
        escala_res = float(detalle0.get("escala_juego") or 1.0)
        if modo == "hoops" and resultado != "no_observable" \
                and detalle0.get("error_x") is not None \
                and _hoops_resultado_imposible(
                    float(detalle0["error_x"]) / escala_res):
            log("RESULTADO_CANASTAS_RECHAZADO_IMPOSIBLE",
                resultado_crudo=resultado,
                error_x=round(float(detalle0["error_x"]), 1),
                observaciones=detalle0.get("observaciones"),
                nota="error imposible: pasa a no_observable, "
                     "sin aprender ni contar fallo")
            self._recop_registrar(
                "hoops_resultado_imposible",
                {"resultado_crudo": resultado,
                 "error_x": detalle0.get("error_x"),
                 "observaciones": detalle0.get(
                     "observaciones")})
            detalle0["resultado_crudo_rechazado"] = resultado
            detalle0["confirmacion"] = None
            resultado = "no_observable"
        confirmado, error_medido, motivo_gate = \
            _aprendizaje_permitido(resultado, detalle0)
        if resultado not in (None, "no_observable") \
                and not confirmado:
            log("RESULTADO_SIN_CONFIRMAR_NO_APRENDE",
                actividad=modo, resultado_crudo=resultado,
                motivo=motivo_gate,
                nota="ambiguo/sin confirmar: no cuenta "
                     "acierto/fallo ni mueve objetivo/modelo")
            detalle0["resultado_crudo_sin_confirmar"] = resultado
            resultado = "no_observable"
        detalle0["confirmado"] = confirmado
        detalle0["error_medido"] = error_medido
        detalle = detalle0
        # Cerrar el tiro en la tabla con el resultado FINAL.
        for tiro in reversed(getattr(self, "_tiros_diag", [])):
            if tiro.get("actividad") == modo and \
                    tiro.get("resultado") is None:
                tiro["resultado"] = resultado
                tiro["error_resultado"] = detalle0.get(
                    "error_y", detalle0.get("error_x"))
                if (tiro.get("prediccion_error_px") is not None
                        and tiro["error_resultado"] is not None):
                    tiro["residuo_px"] = round(
                        float(tiro["error_resultado"]) -
                        float(tiro["prediccion_error_px"]), 1)
                tiro["hora_resultado"] = \
                    datetime.datetime.now().isoformat(
                        timespec="seconds")
                break
        self._recop_registrar("tiro_resultado", {
            "actividad": modo, "resultado": resultado,
            "detalle": detalle0})
        self._recop_congelar("tiro_" + str(modo), {
            "resultado": resultado,
            "error": detalle0.get(
                "error_y", detalle0.get("error_x")),
            "score_antes": detalle0.get("score_antes"),
            "score_despues": detalle0.get("score_despues")})
        self._recop_contar(modo, "tiros")
        if confirmado:
            self._recop_contar(modo, "confirmados")
            self._recop_progreso_guardar(forzar=True)
            self._marcar_aprendizaje(
                "resultado confirmado %s (%s)" % (resultado, modo),
                "Aprendiendo: vi el resultado confirmado del "
                "tiro (%s) y ajusto el siguiente." % resultado)
            self._marcar_avance(
                f"resultado confirmado: {resultado} ({modo})",
                forzar=True)
        detalle = detalle or {}
        pa = self._partida_iniciar(modo, "partida en curso")
        error_txt = detalle.get("error_y", detalle.get("error_x"))
        if resultado == "acierto":
            pa["aciertos"] += 1
            pa["ultimo_tiro"] = "acertó" + (
                " (error %+d px)" % round(float(error_txt))
                if error_txt is not None else "")
        elif resultado == "no_observable":
            pa["no_observables"] += 1
            pa["ultimo_tiro"] = "no se vio el resultado"
        else:
            pa["fallos"] += 1
            pa["ultimo_tiro"] = "%s%s" % (
                resultado.replace("_", " "),
                " (%+d px)" % round(float(error_txt))
                if error_txt is not None else "")
        if modo == "darts" and resultado == "bust_miss":
            pa["bust_miss"] = pa.get("bust_miss", 0) + 1
        if modo == "darts" and detalle.get("suma_vida"):
            pa["vidas_extra"] = pa.get("vidas_extra", 0) + 1
        if detalle.get("vidas_despues") is not None:
            pa["vidas_est"] = detalle["vidas_despues"]
        self._feedback_counts[resultado] = self._feedback_counts.get(resultado, 0) + 1
        reg = self.intentos.setdefault(modo, {"clics": 0, "aciertos": 0, "fallos": 0})
        if resultado == "acierto":
            reg["aciertos"] += 1; reg["fallos"] = 0
            self.sin_confirmar[modo] = 0
            if modo == "darts" and detalle.get("error_y") is not None \
                    and error_medido:
                self._ajustar_angulo_objetivo(
                    float(detalle["error_y"]),
                    detalle.get("dist_px"), "acierto",
                    angulo_disparo=detalle.get("angulo_deg"),
                    objetivo_efectivo=detalle.get("angulo_objetivo_efectivo"))
            if modo == "hoops":
                # Acierto confirmado: su pred (normalizada)
                # entra al rango de aciertos aunque el error
                # de trayectoria no sea medible.
                pred_acierto = detalle.get(
                    "prediccion", detalle.get("control_disparo"))
                if pred_acierto is not None:
                    lista = self.cfg.setdefault(
                        "hoops_aciertos_pred", [])
                    lista.append({
                        "pred_norm": round(
                            float(pred_acierto) / escala_res, 1),
                        "distancia_x_aro": detalle.get(
                            "distancia_x_aro"),
                        # normalizada: el objetivo/rango se
                        # filtra por distancia (diag-63240a1a)
                        "distancia_norm": (
                            round(float(detalle[
                                "distancia_x_aro"]) / escala_res, 1)
                            if detalle.get(
                                "distancia_x_aro") is not None
                            else None),
                        "confirmacion": detalle.get(
                            "confirmacion")})
                    del lista[:-30]
            # Error que contradice el acierto confirmado
            # (p. ej. -96 encestando): cuenta el acierto, la
            # magnitud NO enseña.
            error_coherente = bool(
                error_medido
                and detalle.get("error_x") is not None
                and abs(float(detalle["error_x"]))
                <= 48.0 * escala_res)
            if modo == "hoops" and error_coherente:
                self._registrar_modelo_hoops(
                    detalle, float(detalle["error_x"]))
            if modo == "hoops" and error_coherente \
                    and abs(float(detalle.get("velocidad_disparo")
                                  or 0)) <= 140 * escala_res:
                self._ajustar_objetivo_hoops(
                    float(detalle["error_x"]), detalle, "acierto")
            self._persistir()
            log("RESULTADO_AUTO", actividad=modo, resultado=resultado,
                intentos=reg,
                **{k: v for k, v in detalle.items()
                   if k not in ("resultado", "actividad",
                                "intentos")})
            self._set_status("🎯 Acerté. Sigo solo.")
            return
        if resultado == "no_observable":
            self.sin_confirmar[modo] = self.sin_confirmar.get(modo, 0) + 1
            self._persistir()
            log("RESULTADO_NO_OBSERVABLE", actividad=modo,
                sin_confirmar=self.sin_confirmar[modo], **detalle)
            self._auto_diag("resultado-no-observable")
            if self.sin_confirmar[modo] >= 2:
                # No gasto el tercer fallo a ciegas: pausa breve con
                # diagnóstico para Natalia y luego re-detecto y sigo.
                self._espera_hasta = time.time() + 25
                self._set_estado("esperando",
                                 "2 tiros sin resultado observable, diagnóstico generado")
                self._set_status("No pude ver cómo pegaron 2 tiros. Generé el "
                                "diagnóstico para Natalia; en unos segundos "
                                "reviso el estado y sigo.")
            return
        # fallo con dirección conocida: ajustar solo, paso proporcional
        reg["fallos"] += 1
        self.sin_confirmar[modo] = 0
        if modo == "darts":
            # Fallo confirmado (segmento/Score/vidas/cruce
            # fiable). Sin error medido no se inventa +-60:
            # cuenta el fallo, el objetivo no se mueve.
            nuevo = self._angulo_objetivo_dardos()
            if error_medido and detalle.get("error_y") is not None:
                nuevo = self._ajustar_angulo_objetivo(
                    float(detalle["error_y"]),
                    detalle.get("dist_px"), resultado,
                    angulo_disparo=detalle.get("angulo_deg"),
                    objetivo_efectivo=detalle.get(
                        "angulo_objetivo_efectivo"))
            log("APRENDIZAJE_AUTO", actividad=modo, resultado=resultado,
                clave="darts_angulo_objetivo", despues=nuevo,
                fallos_seguidos=reg["fallos"],
                **{k: v for k, v in detalle.items()
                   if k not in ("resultado", "actividad",
                                "clave", "despues",
                                "fallos_seguidos")})
        else:
            error_x = detalle.get("error_x")
            antes = self._objetivo_hoops()
            despues = antes
            if error_medido and error_x is not None:
                self._registrar_modelo_hoops(
                    detalle, float(error_x))
            # diag-0341: un tiro con la plataforma muy rápida no
            # enseña dy (quedó corto por la velocidad, no por el
            # objetivo) y contaminaba el aprendizaje hasta el tope.
            if error_x is None:
                log("APRENDIZAJE_HOOPS_SIN_ERROR",
                    resultado=resultado,
                    nota="fallo confirmado sin error medido: "
                         "cuenta, objetivo intacto")
            elif abs(float(detalle.get("velocidad_disparo")
                           or 0)) > 140 * escala_res:
                log("APRENDIZAJE_HOOPS_OMITIDO",
                    velocidad_disparo=detalle.get("velocidad_disparo"),
                    error_x=round(float(error_x), 1),
                    nota="plataforma muy rápida al disparar: "
                         "no ajusto el objetivo con este tiro")
            else:
                # Rebote (cota sintética): paso de dirección
                # sin registrar historial/secante con la
                # magnitud inventada.
                despues = self._ajustar_objetivo_hoops(
                    float(error_x), detalle, resultado,
                    registrar_historial=error_medido)
            log("APRENDIZAJE_AUTO", actividad=modo, resultado=resultado,
                clave="hoops_target_dy", antes=round(antes, 1),
                despues=round(despues, 1),
                paso=round(despues - antes, 1),
                fallos_seguidos=reg["fallos"],
                **{k: v for k, v in detalle.items()
                   if k not in ("resultado", "actividad",
                                "clave", "antes", "despues",
                                "paso", "fallos_seguidos")})
        self._set_status(f"Fallé ({resultado}); me ajusté solo y sigo.")
        reg["fallos_total"] = reg.get("fallos_total", 0) + 1
        if reg["fallos"] >= 3:
            # 3 fallos = la partida termina (Game over) o el banner
            # dirá el cooldown real. Inventar 600 s con la partida
            # aún visible dejaba canastas bloqueada sin evidencia.
            log("TRES_FALLOS_SIN_COOLDOWN_INVENTADO", actividad=modo,
                fallos=reg["fallos"], fallos_total=reg["fallos_total"],
                nota="espero Game over/banner real, no entro a "
                     "cooldown conservador con la partida viva")
            self._espera_hasta = time.time() + 8
            self._set_estado("esperando",
                             "3 fallos: espero fin de partida/banner real")

    def _resolver_tiro_dardos(self, tiro, frame):
        """Cierra la observación de un lanzamiento de dardos (inicio o
        jugando): estima dónde cruzó el tablero, ajusta el ángulo
        objetivo y lo deja en el log. Sin dardo visible = el clic no
        disparó: se reactiva la ventana y se reintenta, sin contar
        fallo ni gastar intentos a ciegas."""
        det = tiro["det"]; obs = tiro["observaciones"]
        self._tiro_pendiente = None
        inicio = bool(tiro.get("inicio"))
        x_tab = det.get("rojo_cx"); y_rojo = det.get("rojo_cy")
        mano = det.get("mano") or [0, 0]
        dist = max((x_tab or 0) - mano[0], 1.0)
        y_cruce, cruce_fiable, cruce_info = (
            y_en_tablero_detalle(obs, x_tab) if x_tab
            else (None, False, {}))
        if (y_cruce is not None and y_rojo is not None
                and abs(y_cruce - y_rojo) > 450 * max(
                    dist / 514.0, 0.5)):
            # Cruce imposible (fuera de la pantalla): observación
            # contaminada, no se aprende de ella (diag-4fd8).
            log("CRUCE_DARDOS_RECHAZADO", y_cruce=round(y_cruce, 1),
                y_rojo=y_rojo, observaciones=obs,
                nota="error imposible: no ajusto el objetivo")
            y_cruce = None
            cruce_fiable = False
        if y_cruce is None and frame is not None and x_tab:
            # diag-61170143: sin trayectoria pero con dardo
            # clavado nuevo junto al tablero: ese es el
            # impacto. La punta queda ~18 px (escala 960)
            # bajo la cola; el segmento se lee en el tablero.
            sj_c = max(float(x_tab) / 928.0, 0.3)
            cola = _cola_nueva_dardos(
                tiro.get("colas_previas"),
                _colas_clavadas_dardos(frame, x_tab), sj_c)
            if cola is not None:
                y_cruce = cola[1] + 18.0 * sj_c
                cruce_fiable = True
                cruce_info = dict(cruce_info or {},
                                  cola_clavada=list(cola),
                                  fuente="cola_clavada")
                log("RESULTADO_COLA_CLAVADA", cola=list(cola),
                    y_impacto=round(y_cruce, 1),
                    nota="dardo clavado nuevo: impacto "
                         "confirmado sin trayectoria")
        if y_cruce is None or y_rojo is None:
            if inicio:
                self._inicio_sin_disparo = \
                    getattr(self, "_inicio_sin_disparo", 0) + 1
                log("INICIO_SIN_DISPARO",
                    sin_disparo=self._inicio_sin_disparo,
                    angulo_deg=det.get("angulo_deg"),
                    observaciones=obs,
                    nota="clic sin dardo visible en vuelo: activo la "
                         "ventana del juego y reintento el lanzamiento")
                self._activar_ventana_juego()
                if self._inicio_intentos:
                    self._inicio_intentos[-1]["resultado"] = "sin_disparo"
                if self._inicio_sin_disparo >= 3:
                    self._queue_annotated(frame, "darts",
                                          "inicio-sin-disparo", det)
                    self._auto_diag("inicio-dardos-sin-disparo")
                    # 3 clics sin disparo pese a activar la ventana:
                    # puede ser el juego elevado bloqueando clics.
                    # No se pide admin: se anota y se sigue.
                    self._revisar_admin(clics_no_llegan=True)
            else:
                # diag-33 tiro 6: sin trayectoria, pero Score
                # 24->25 ya leído. Rescate por Score como en
                # canastas; error no medido, no mueve modelo.
                score_antes_r = tiro.get("score_antes")
                score_despues_r = tiro.get("score_despues")
                if frame is not None:
                    leido_r = self._score_leer(
                        frame, "resultado_darts_sin_cruce")
                    if leido_r is not None:
                        score_despues_r = max(
                            leido_r, score_despues_r or 0)
                vidas_antes_r = det.get(
                    "vidas_est",
                    getattr(self, "_darts_vidas_est", None))
                vidas_despues_r = (
                    _contar_vidas_dardos(frame)
                    if frame is not None else None)
                score_subio_r = (
                    score_antes_r is not None
                    and score_despues_r is not None
                    and score_despues_r > score_antes_r)
                vidas_bajo_r = (
                    vidas_antes_r is not None
                    and vidas_despues_r is not None
                    and vidas_despues_r < vidas_antes_r)
                if score_subio_r and vidas_bajo_r:
                    self._resultado_auto(
                        "darts", "ambiguo",
                        {"observaciones": obs,
                         "cruce_info": cruce_info,
                         "confirmacion": None,
                         "motivo": "contradiccion sin cruce: "
                                   "Score subio y vidas "
                                   "bajaron",
                         "score_antes": score_antes_r,
                         "score_despues": score_despues_r,
                         "vidas_antes": vidas_antes_r,
                         "vidas_despues": vidas_despues_r,
                         "error_y": None})
                elif vidas_bajo_r and not score_subio_r:
                    # Sin trayectoria pero corazones abajo:
                    # fallo confirmado por vidas, direccion
                    # desconocida (no se inventa arriba/abajo
                    # ni magnitud para el modelo).
                    self._darts_vidas_est = vidas_despues_r
                    self.cfg["darts_vidas_est"] = vidas_despues_r
                    log("FALLO_DARDOS_POR_VIDAS_SIN_CRUCE",
                        vidas_antes=vidas_antes_r,
                        vidas_despues=vidas_despues_r,
                        nota="sin trayectoria, vidas bajaron: "
                             "fallo confirmado sin direccion")
                    self._resultado_auto(
                        "darts", "fallo",
                        {"observaciones": obs,
                         "cruce_info": cruce_info,
                         "confirmacion": "vidas",
                         "confirmado_por_vidas": True,
                         "descuenta_vida": True,
                         "score_antes": score_antes_r,
                         "score_despues": score_despues_r,
                         "vidas_antes": vidas_antes_r,
                         "vidas_despues": vidas_despues_r,
                         "error_y": None})
                elif score_subio_r:
                    log("ACIERTO_DARDOS_POR_SCORE",
                        score_antes=score_antes_r,
                        score_despues=score_despues_r,
                        nota="Score subio sin cruce medido: "
                             "acierto confirmado, sin aprender "
                             "magnitud")
                    self._resultado_auto(
                        "darts", "acierto",
                        {"observaciones": obs,
                         "cruce_info": cruce_info,
                         "confirmacion": "score",
                         "confirmado_por_score": True,
                         "score_antes": score_antes_r,
                         "score_despues": score_despues_r,
                         "vidas_antes": vidas_antes_r,
                         "vidas_despues": vidas_despues_r,
                         "error_y": None})
                else:
                    self._queue_annotated(
                        frame, "darts",
                        "resultado-no-observable", det)
                    self._resultado_auto(
                        "darts", "no_observable",
                        {"observaciones": obs,
                         "cruce_info": cruce_info,
                         "score_antes": score_antes_r,
                         "score_despues": score_despues_r})
            return True
        error_y = y_cruce - y_rojo
        score_antes = tiro.get("score_antes")
        score_despues = tiro.get("score_despues")
        if score_despues is None and frame is not None:
            score_despues = self._score_leer(frame, "resultado_darts")
        # segmento donde cruzó + corazones: Bust cuenta miss
        # y +1 Life suma vida (video 2026-12-17). La barra se
        # refresca de paso (banner nuevo tras el tiro).
        self._asegurar_viento()
        if frame is not None and not inicio:
            self._viento_refrescar(frame)
        segmento = (_segmento_dardos_en(frame, x_tab, y_cruce)
                    if cruce_fiable else None)
        if frame is not None and not inicio and _bust_visual(
                frame, y_rojo, dist):
            if not self._darts_bust_activo:
                log("BUST_VISUAL", segmento=segmento,
                    nota="leyenda Bust leida de la pantalla: "
                         "el gris cuenta error, no acierto")
            self._darts_bust_activo = True
            self.cfg["darts_bust_activo"] = True
        vidas_antes = det.get("vidas_est",
                              self._darts_vidas_est)
        vidas_vistas = _contar_vidas_dardos(frame)
        bbox = getattr(self, "_inicio_bbox", None)
        en_tablero = bool(segmento is not None
                          or (bbox and bbox[1] <= y_cruce <= bbox[3]))
        tol_res = max(12.0, float(self.cfg.get("darts_tol", 14)))
        if inicio:
            resultado, extra_res = None, {"segmento": segmento}
            vidas_despues = vidas_vistas
        else:
            resultado, extra_res = _clasificar_resultado_dardos(
                segmento, self._darts_bust_activo,
                self._darts_life_activo, score_antes,
                score_despues, vidas_antes, vidas_vistas,
                error_y, tol_res)
            if resultado is None and cruce_fiable:
                bbox_tab = getattr(self, "_inicio_bbox", None)
                dentro = bool(bbox_tab and bbox_tab[1]
                              <= y_cruce <= bbox_tab[3])
                if not dentro:
                    resultado = ("fallo_arriba" if error_y < 0
                                 else "fallo_abajo")
                    extra_res = {"descuenta_vida": True,
                                 "confirmacion": "cruce_fiable"}
            if resultado is None:
                resultado = "no_observable"
                extra_res = {}
            elif cruce_fiable:
                extra_res.setdefault("error_fuente",
                                     "cruce_tablero")
            if cruce_info.get("fuente") == "cola_clavada":
                extra_res["confirmacion"] = "cola_clavada"
                extra_res["error_fuente"] = "cola_clavada"
            # Jose 2026-12-17: +1 Life = 3 aciertos al rojo.
            if segmento == "rojo" and resultado == "acierto":
                self._darts_rojos_partida = getattr(
                    self, "_darts_rojos_partida", 0) + 1
                extra_res["rojos_partida"] = \
                    self._darts_rojos_partida
                if self._darts_rojos_partida % 3 == 0:
                    extra_res["suma_vida"] = True
                    extra_res["motivo"] = (
                        "3 aciertos al rojo: +1 Life")
                    log("MAS_UNA_VIDA_ROJOS",
                        rojos=self._darts_rojos_partida,
                        nota="+1 Life por 3 aciertos al rojo")
            if vidas_vistas is not None:
                vidas_despues = vidas_vistas
            elif extra_res.get("suma_vida"):
                vidas_despues = min(5, (vidas_antes or 3) + 1)
            elif extra_res.get("descuenta_vida"):
                vidas_despues = max(0, (vidas_antes or 3) - 1)
            else:
                vidas_despues = vidas_antes
            self._darts_vidas_est = vidas_despues
            self.cfg["darts_vidas_est"] = vidas_despues
        extra_res.update(resultado=resultado,
                         vidas_antes=vidas_antes,
                         vidas_despues=vidas_despues)
        confirmado_res = (
            extra_res.get("confirmacion") in _CONFIRMACIONES
            if not inicio else cruce_fiable)
        if confirmado_res and cruce_fiable:
            self._registrar_modelo_dardos(det, error_y, dist,
                                          extra=extra_res)
        detalle = {"error_y": round(error_y, 1), "dist_px": round(dist),
                   "prediccion_error_px": det.get("prediccion_error_px"),
                   "residuo_px": (round(error_y - float(
                       det["prediccion_error_px"]), 1)
                       if det.get("prediccion_error_px") is not None
                       else None),
                   "direccion": det.get("direccion"),
                   "omega_deg_s": det.get("omega_deg_s"),
                   "latencia_total_ms": det.get("latencia_total_ms"),
                   "modelo_confianza": det.get("modelo_confianza"),
                   "y_cruce_tablero": round(y_cruce, 1),
                   "en_tablero": en_tablero,
                   "angulo_deg": det.get("angulo_deg"),
                   "angulo_objetivo_efectivo": det.get("angulo_objetivo"),
                   "segmento": segmento,
                   "bust_activo": self._darts_bust_activo,
                   "life_activo": self._darts_life_activo,
                   "suma_vida": extra_res.get("suma_vida"),
                   "descuenta_vida": extra_res.get(
                       "descuenta_vida"),
                   "vidas_antes": vidas_antes,
                   "vidas_despues": vidas_despues,
                   "viento_mph": det.get("viento_mph"),
                   "viento_dir": det.get("viento_dir"),
                   "mano": det.get("mano"),
                   "confirmacion": extra_res.get("confirmacion"),
                   "error_fuente": extra_res.get("error_fuente"),
                   "cruce_fiable": cruce_fiable,
                   "cruce_info": cruce_info,
                   "observaciones": obs}
        if inicio:
            nuevo = (self._ajustar_angulo_objetivo(
                error_y, dist, "inicio",
                angulo_disparo=det.get("angulo_deg"),
                objetivo_efectivo=det.get("angulo_objetivo"))
                if cruce_fiable
                else self._angulo_objetivo_dardos())
            if self._inicio_intentos:
                self._inicio_intentos[-1].update(
                    {"resultado": "en_tablero" if en_tablero else "fuera",
                     "y_cruce_tablero": round(y_cruce, 1),
                     "error_y": round(error_y, 1),
                     "angulo_objetivo_despues": nuevo})
            self._captura_fallo(
                "tiro-resultado-inicio-"
                + ("en-tablero" if en_tablero else "fuera"),
                "darts",
                {"motivo_captura":
                 "inicio dardos: primer acierto arranca la "
                 "partida; en_tablero=%s error_y=%+.0f "
                 "angulo=%s objetivo_despues=%s"
                 % (en_tablero, error_y,
                    det.get("angulo_deg"), nuevo)},
                frame=frame)
            log("INICIO_OBSERVADO", lanzamiento=self._inicio_lanzamientos,
                angulo_objetivo_despues=nuevo, **detalle,
                nota="dardo observado en vuelo; ajusto el ángulo del "
                     "siguiente lanzamiento según dónde cruzó")
            self._marcar_avance("lanzamiento de inicio observado",
                                forzar=True)
            return True
        detalle["score_antes"] = score_antes
        detalle["score_despues"] = score_despues
        if extra_res.get("score_subio"):
            detalle["confirmado_por_score"] = True
        if extra_res.get("bust_deducido"):
            self._darts_bust_activo = True
            self.cfg["darts_bust_activo"] = True
        if resultado == "bust_miss":
            log("BUST_MISS_DARDOS", segmento=segmento,
                score_antes=score_antes,
                score_despues=score_despues,
                vidas_antes=vidas_antes,
                vidas_despues=vidas_despues,
                nota="cayó en el segmento Bust: cuenta como "
                     "miss y descuenta vida estimada")
        self._resultado_auto("darts", resultado, detalle)
        return True

    def _resolver_tiro_hoops(self, tiro, resultado, dist, frame):
        """Cierra un tiro de canastas: el Score del juego manda
        si subió (acierto aunque el balón no se viera, diag-63da
        06:09:54 Score 3->4 con no_observable); la trayectoria
        aporta el error solo si es usable (|error|<=150)."""
        det = tiro["det"]
        obs = tiro["observaciones"]
        score_antes = tiro.get("score_antes")
        score_despues = tiro.get("score_despues")
        if frame is not None:
            leido = self._score_leer(frame, "resultado")
            if leido is not None and leido >= (score_antes or 0):
                score_despues = max(leido, score_despues or 0)
        clasif = (_clasificar_tiro_hoops_detalle(obs, det["aro"])
                  if det.get("aro") else {})
        error_x, error_fuente = (
            _error_cuantitativo_hoops_detalle(obs, det["aro"])
            if det.get("aro") else (None, None))
        if resultado is None:
            resultado = "no_observable"
        detalle = {"observaciones": obs,
                   "error_x": error_x,
                   "error_fuente": error_fuente,
                   "confirmacion": clasif.get("confirmacion"),
                   "resultado": resultado,
                   "escala_juego": det.get("escala_juego"),
                   "diferencia": det.get("diferencia"),
                   "clic_timestamps": det.get(
                       "clic_timestamps"),
                   "velocidad_disparo": det.get("velocidad_px_s"),
                   "velocidad_px_s": det.get("velocidad_px_s"),
                   "prediccion": det.get("prediccion"),
                   "prediccion_error_px": det.get(
                       "prediccion_error_px"),
                   "modelo_confianza": det.get("modelo_confianza"),
                   "control_disparo": det.get("prediccion"),
                   "distancia_x_aro": det.get("distancia_x_aro"),
                   "distancia_x_aro_predicha": det.get(
                       "distancia_x_aro_predicha"),
                   "aro_cx": det.get("aro_cx"),
                   "aro_vx_px_s": det.get("aro_vx_px_s"),
                   "aro_vy_px_s": det.get("aro_vy_px_s"),
                   "plataforma_cy": det.get("plataforma_cy"),
                   "aro_cy": det.get("aro_cy"),
                   "score_antes": score_antes,
                   "score_despues": score_despues,
                   "vidas_antes": det.get("vidas_leidas"),
                   "vidas_despues": _contar_vidas(frame)
                   if frame is not None else None}
        if (detalle["vidas_antes"] is not None
                and detalle["vidas_despues"] is not None):
            detalle["vidas_bajo"] = (
                detalle["vidas_despues"]
                < detalle["vidas_antes"])
            detalle["vidas_subio"] = (
                detalle["vidas_despues"]
                > detalle["vidas_antes"])
            detalle["confirmado_por_vidas"] = bool(
                detalle["vidas_bajo"] or detalle["vidas_subio"])
            if detalle["vidas_bajo"] and resultado == \
                    "no_observable":
                resultado = "corto" if (error_x or 0) < 0 \
                    else "largo"
                detalle["resultado"] = resultado
                detalle["confirmacion"] = "vidas_bajaron"
            if detalle["vidas_subio"] and resultado != "acierto":
                resultado = "acierto"
                detalle["resultado"] = resultado
                detalle["confirmacion"] = "vidas_subieron"
        if dist:
            detalle["distancia_aro_px"] = dist
        if tiro.get("aro_teletransporte_confirmado") and \
                resultado != "acierto":
            log("ACIERTO_POR_ARO_TELETRANSPORTADO",
                actividad="hoops", aro_nuevo=tiro.get(
                    "aro_teletransporte"),
                nota="el aro reapareció en otro sitio tras el "
                     "tiro: encestó aunque el Score tardara")
            detalle["confirmado_por_aro"] = True
            detalle["confirmacion"] = "aro_teletransportado"
            resultado = "acierto"
            detalle["resultado"] = resultado
        if (score_antes is not None and score_despues is not None
                and score_despues > score_antes
                and resultado != "acierto"):
            log("ACIERTO_POR_SCORE",
                actividad="hoops", resultado_trayectoria=resultado,
                score_antes=score_antes,
                score_despues=score_despues, error_x=error_x,
                nota="el Score del juego subió: sí encestó "
                     "aunque el balón no se viera; acierto "
                     "confirmado por Score")
            detalle["confirmado_por_score"] = True
            detalle["confirmacion"] = "score"
            resultado = "acierto"
            detalle["resultado"] = resultado
        if (resultado == "acierto"
                and score_antes is not None
                and score_despues is not None
                and score_despues <= score_antes
                and detalle.get("confirmacion")
                == "trayectoria_desaparicion"):
            log("ACIERTO_DESAPARICION_CONTRADICHO_SCORE",
                score_antes=score_antes,
                score_despues=score_despues,
                nota="desaparición sin Score: no_observable")
            resultado = "no_observable"
            detalle["confirmacion"] = None
            detalle["resultado"] = resultado
        self._tiro_pendiente = None
        self._resultado_auto("hoops", resultado, detalle)
        return True

    def _observar_tiro(self, sct, mon, full):
        """Tras un clic, mira el resultado unos segundos. True si lo resolvió."""
        tiro = self._tiro_pendiente
        if not tiro:
            return False
        ahora = time.time()
        modo = tiro["modo"]; det = tiro["det"]
        # Dardos: mirar desde temprano y seguido para seguir el vuelo
        # (a ~0,6 s ya va a mitad de camino, diag-0227).
        # diag-0331: en partida el dardo ya iba en x=868 a los
        # 0.25 s y se resolvía con 1 punto = no observable.
        # diag-0341: canastas observaba cada 0.15 s y el balón se
        # perdía al fundirse con el aro; misma cadencia fina que
        # dardos para no perder el tramo decisivo.
        espera = 0.10
        cadencia = 0.07
        if ahora - tiro["t"] < espera:
            return False
        if ahora - tiro.get("ultima_mirada", 0) < cadencia:
            return False
        tiro["ultima_mirada"] = ahora
        t0_fase = time.perf_counter()
        img = np.array(sct.grab(self._region(mon)))[:, :, :3][:, :, ::-1]
        frame = np.ascontiguousarray(img)
        self._last_full = frame
        self._recop_fase("observar_captura", t0_fase)
        # Score antes/después + secuencia de frames del vuelo
        # en el buffer (congelada al resolver el tiro).
        score = self._score_leer(frame, "vuelo_" + modo)
        if score is not None:
            if tiro.get("score_antes") is None and (
                    ahora - tiro["t"] <= 0.35):
                # Solo temprano es "antes": una primera
                # lectura tardia ya puede ser el despues
                # (glifo 8 ilegible antes, legible despues)
                # y tapaba la subida del Score.
                tiro["score_antes"] = score
            # diag-fedee: Score 5 se leyó 0 (glifo sin plantilla)
            # y pisó el bueno. Dentro del tiro el Score no baja.
            if score >= (tiro.get("score_antes") or 0):
                tiro["score_despues"] = max(
                    score, tiro.get("score_despues") or 0)
        self._recop_frame(frame, modo + "-vuelo", {
            "t_rel_s": round(ahora - tiro["t"], 3),
            "score": score,
            "observaciones": len(tiro["observaciones"])})
        self._recop_registrar("vuelo_mirada", {
            "actividad": modo,
            "t_rel_s": round(ahora - tiro["t"], 3),
            "score_antes": tiro.get("score_antes"),
            "score_despues": tiro.get("score_despues"),
            "observaciones": list(tiro["observaciones"])})
        if modo == "darts":
            obs = tiro["observaciones"]
            # Candidato consistente con la trayectoria y que
            # no sea un dardo clavado de antes del clic
            # (diag-1e716141: el clavado ganaba por área).
            clavados = tiro.get("clavados_previos") or []
            cands = [c for c in detect_dart_vuelo_candidatos(frame)
                     if not any(abs(c["cx"] - q[0]) <= 7
                                and abs(c["cy"] - q[1]) <= 7
                                for q in clavados)]
            vuelo = None
            if cands:
                if len(obs) >= 2:
                    dt_o = max(obs[-1]["t"] - obs[-2]["t"], 0.03)
                    vx = (obs[-1]["x"] - obs[-2]["x"]) / dt_o
                    vy = (obs[-1]["y"] - obs[-2]["y"]) / dt_o
                    dt_n = max(ahora - tiro["t"]
                               - obs[-1]["t"], 0.0)
                    pred = (obs[-1]["x"] + vx * dt_n,
                            obs[-1]["y"] + vy * dt_n)
                    vuelo = min(cands, key=lambda c:
                                (c["cx"] - pred[0]) ** 2
                                + (c["cy"] - pred[1]) ** 2)
                    if (abs(vuelo["cx"] - pred[0]) > 190
                            or vuelo["cx"] < obs[-1]["x"] - 25):
                        vuelo = None
                elif obs:
                    vuelo = min(cands, key=lambda c:
                                abs(c["cx"] - obs[-1]["x"])
                                + abs(c["cy"] - obs[-1]["y"]))
                    if vuelo["cx"] < obs[-1]["x"] - 25:
                        vuelo = None
                else:
                    en_vuelo = [c for c in cands
                                if det.get("rojo_cx") is None
                                or c["cx"] < det["rojo_cx"] - 55]
                    vuelo = (max(en_vuelo, key=lambda c: c["area"])
                             if en_vuelo else None)
            if vuelo and det.get("rojo_cx") is not None:
                cx, cy = vuelo["cx"], vuelo["cy"]
                repetido = obs and abs(obs[-1]["x"] - cx) <= 3 \
                    and abs(obs[-1]["y"] - cy) <= 3
                if not repetido:
                    obs.append({"t": round(ahora - tiro["t"], 2),
                                "x": round(cx), "y": round(cy)})
                avance_x = (obs[-1]["x"] - obs[0]["x"]) if len(obs) >= 2 else 0
                sj_obs = _escala_juego(full[0])
                if obs and ((len(obs) >= 3
                             and avance_x >= 60 * sj_obs
                             and obs[-1]["x"] >= det["rojo_cx"]
                             - 90 * sj_obs)
                            or (len(obs) >= 3
                                and ahora - tiro["t"] > 1.7)):
                    return self._resolver_tiro_dardos(tiro, frame)
        else:
            obs_h = tiro["observaciones"]
            clavados_h = tiro.get("clavados_previos") or []
            cands_h = [c for c in detect_ball_candidatos(frame)
                       if not any(abs(c["cx"] - q[0]) <= 7
                                  and abs(c["cy"] - q[1]) <= 7
                                  for q in clavados_h)
                       or (obs_h and abs(c["cx"]
                                         - obs_h[-1]["balon"][0])
                           <= 90)]
            balon = None
            if cands_h:
                if len(obs_h) >= 2:
                    dt_o = max(obs_h[-1]["t"] - obs_h[-2]["t"],
                               0.03)
                    vx = (obs_h[-1]["balon"][0]
                          - obs_h[-2]["balon"][0]) / dt_o
                    vy = (obs_h[-1]["balon"][1]
                          - obs_h[-2]["balon"][1]) / dt_o
                    dt_n = max(ahora - tiro["t"]
                               - obs_h[-1]["t"], 0.0)
                    pred = (obs_h[-1]["balon"][0] + vx * dt_n,
                            obs_h[-1]["balon"][1] + vy * dt_n)
                    balon = min(cands_h, key=lambda c:
                                (c["cx"] - pred[0]) ** 2
                                + (c["cy"] - pred[1]) ** 2)
                    if abs(balon["cx"] - pred[0]) > 220 \
                            or abs(balon["cy"] - pred[1]) > 260:
                        balon = None
                else:
                    balon = max(cands_h,
                                key=lambda c: c["area"])
            aro = det.get("aro")
            if balon and aro:
                ax, ay, aw, ah = aro
                cx, cy = balon["cx"], balon["cy"]
                obs = tiro["observaciones"]
                # Un punto idéntico repetido es un icono quieto, no
                # trayectoria (diag-0223: [887,126] fijo = recompensa).
                if obs and abs(obs[-1]["balon"][0] - cx) <= 3 \
                        and abs(obs[-1]["balon"][1] - cy) <= 3:
                    pass
                else:
                    obs.append({"t": round(ahora - tiro["t"], 2),
                                "balon": [round(cx), round(cy)]})
                # resolución anticipada solo con evidencia completa:
                # bajó por el interior y salió bajo la red (acierto),
                # rebotó en el aro (corto) o cayó antes/después.
                # diag-0305: rebotar en el aro y caer a la izquierda
                # NO es acierto aunque la x máxima toque el aro.
                rebote = (len(obs) >= 3
                          and max(o["balon"][0] for o in obs) - cx
                          >= 40 * _escala_juego(full[0])
                          and cx < ax + aw)
                if len(obs) >= 3 and (cy > ay + ah or rebote):
                    resultado, dist = _clasificar_tiro_hoops(obs, aro)
                    if resultado:
                        return self._resolver_tiro_hoops(
                            tiro, resultado, dist, frame)
        if modo == "hoops" and ahora - tiro["t"] > 1.2 and \
                ahora - tiro.get("ultimo_chequeo_aro", 0) > 0.5:
            # diag-fedee: al encestar el aro reaparece en otro
            # sitio; eso + Score tardío es la evidencia. A los
            # 3.2 s se cerraba antes de que el juego actualizara.
            tiro["ultimo_chequeo_aro"] = ahora
            try:
                rim_n = detect_rim(frame, self.cfg.get("hoops_rim"),
                                   (0, 0), 1.0, full)
            except Exception:
                rim_n = None
            aro0 = det.get("aro")
            if rim_n and aro0:
                salto_aro = ((rim_n["cx"] - (aro0[0] + aro0[2] / 2)) ** 2
                             + (rim_n["cy"] - (aro0[1] + aro0[3] / 2)) ** 2) ** 0.5
                if salto_aro > 60 * _escala_juego(full[0]):
                    if tiro.get("aro_teletransporte"):
                        tiro["aro_teletransporte_confirmado"] = True
                        return self._resolver_tiro_hoops(
                            tiro, "no_observable", None, frame)
                    tiro["aro_teletransporte"] = [
                        round(rim_n["cx"]), round(rim_n["cy"])]
        if ahora - tiro["t"] > (1.9 if modo == "darts" else 4.8):
            if modo == "darts":
                # Con trayectoria se estima el cruce; sin dardo visible
                # el clic no disparó (foco/registro), no es un fallo.
                return self._resolver_tiro_dardos(tiro, frame)
            # decidir canastas por trayectoria si se vio el balón
            if modo == "hoops" and det.get("aro"):
                resultado, dist = _clasificar_tiro_hoops(
                    tiro["observaciones"], det["aro"])
                if resultado:
                    return self._resolver_tiro_hoops(
                        tiro, resultado, dist, frame)
                # Sin trayectoria pero con Score que subió: acierto.
                if (tiro.get("score_antes") is not None
                        and tiro.get("score_despues") is not None
                        and tiro["score_despues"]
                        > tiro["score_antes"]):
                    return self._resolver_tiro_hoops(
                        tiro, "no_observable", None, frame)
            self._queue_annotated(frame, modo, "resultado-no-observable", det)
            self._tiro_pendiente = None
            self._resultado_auto(modo, "no_observable",
                                 {"observaciones": tiro["observaciones"],
                                  "score_antes": tiro.get("score_antes"),
                                  "score_despues": tiro.get(
                                      "score_despues")})
            return True
        return False

    def _loop(self):
        import mss
        FPS_OBJETIVO = 30.0
        sct = None
        while True:
            self._watchdog_beat = time.time()
            if not self.running:
                self._soltar_mouse()
                time.sleep(0.05); continue
            if getattr(self, "_dev_enviando", False):
                # Mandando el diagnóstico por la ventana de
                # WhatsApp ya abierta: la pantalla es de ese
                # envío, no pelear por el mouse ni el foco.
                self._soltar_mouse()
                time.sleep(0.2); continue
            if not any(self._hacer().values()):
                self._set_status("Marca al menos uno: Minar, Dardos "
                                 "o Canastas, y sigo solo.")
                time.sleep(0.3); continue
            t_frame = time.time()
            _mod_frame = ("mineria" if getattr(
                self, "_mineria_activa", False) else
                getattr(self, "actividad", None))
            if _mod_frame in ("hoops", "darts", "mineria") and \
                    not self._modulo_recop_completo(_mod_frame):
                self._recop_contar(_mod_frame, "frames")
            try:
                if sct is None:
                    sct = getattr(mss, "MSS", mss.mss)()
                    self._mon = sct.monitors[0]
                mon = self._mon
                self._actualizar_ventana(mon)
                reg = self._region(mon)
                full = (reg["width"], reg["height"])
                estado = self.estado

                # ---- cooldown: la partida visible manda; si ambas
                # están en cooldown confirmado, a minar (Ctrl derecho
                # cada ~0.5 s + recoger minerales) hasta que venza
                # la primera ----
                if estado == "cooldown":
                    self._asegurar_mineria()
                    # calibrando el Ctrl: captura rápida para ver la
                    # respuesta a cada pulsación; si no, escaneo
                    # tranquilo cada 0.45 s
                    calibrando = bool(getattr(self, "_cal", None))
                    if time.time() - self._cd_ultimo_frame < (
                            0.06 if calibrando else 0.45):
                        # entre escaneos: solo el Ctrl si ya es hora
                        self._paso_mineria(None)
                        time.sleep(0.02 if calibrando else 0.05)
                        continue
                    self._cd_ultimo_frame = time.time()
                    img = np.array(sct.grab(reg))[:, :, :3][:, :, ::-1]
                    frame_cd = np.ascontiguousarray(img)
                    self._last_full = frame_cd
                    if time.time() - self._cd_ultimo_check_full >= 0.45:
                        self._cd_ultimo_check_full = time.time()
                        if self._prioridad_minijuego_visible(
                                frame_cd, "cooldown"):
                            self._terminar_mineria("minijuego visible")
                            continue
                        if self._paso_cooldown():
                            self._terminar_mineria("venció un cooldown")
                            continue
                    self._paso_mineria(frame_cd)
                    time.sleep(0.02 if calibrando else 0.05)
                    continue

                # ---- esperando retroalimentación (protección 3 fallos) ----
                if estado == "esperando":
                    img = np.array(sct.grab(reg))[:, :, :3][:, :, ::-1]
                    frame_esp = np.ascontiguousarray(img)
                    self._last_full = frame_esp
                    if self._prioridad_minijuego_visible(frame_esp, "esperando"):
                        continue
                    if time.time() >= self._espera_hasta:
                        for m in self.sin_confirmar:
                            self.sin_confirmar[m] = 0
                        self._learn = {"modo": None, "buenos": 0, "muestras": []}
                        self._set_estado("aprendiendo",
                                         "fin de pausa de protección, re-detecto y sigo")
                    else:
                        falta = int(self._espera_hasta - time.time())
                        self._set_status(f"Pausa de protección ({falta} s): "
                                        "diagnóstico generado para Natalia.")
                        time.sleep(0.3)
                    continue

                # ---- presión larga en curso ----
                if estado == "presion_larga":
                    try:
                        from pynput.mouse import Controller as _MC
                        pos_actual = _MC().position
                        if (self._mouse_esperado and
                                abs(pos_actual[0] - self._mouse_esperado[0]) > 35 or
                                self._mouse_esperado and
                                abs(pos_actual[1] - self._mouse_esperado[1]) > 35):
                            log("JOSE_MOVIO_MOUSE", nota="suelto y re-detecto, no peleo",
                                pos=list(pos_actual))
                            self._soltar_mouse()
                            self._learn = {"modo": None, "buenos": 0, "muestras": []}
                            self._set_estado("aprendiendo", "Jose movió el mouse")
                            continue
                    except Exception:
                        pass
                    if time.time() >= self._press_until:
                        self._soltar_mouse()
                        self._ultimo_intento_actividad = self.actividad
                        self._ultimo_intento_t = time.time()
                        log("PRESION_LARGA_FIN", actividad=self.actividad)
                        self._set_estado("aviso", "esperando aviso de jugar")
                    else:
                        time.sleep(0.05)
                    continue

                # ---- estados que miran pantalla completa (ritmo tranquilo) ----
                if estado in ("aprendiendo", "buscando_item", "aviso", "error"):
                    if time.time() < self._next_try and estado != "aviso":
                        time.sleep(0.1); continue
                    img = np.array(sct.grab(reg))[:, :, :3][:, :, ::-1]
                    frame = np.ascontiguousarray(img)
                    self._last_full = frame
                    half = cv2.resize(frame, (full[0] // 2, full[1] // 2))
                    modo_visto, det = self._clasificar(half, full)
                    if modo_visto and not self._actividad_permitida(
                            modo_visto) and not det.get("game_over"):
                        if self._hacer().get("minar") and not self._es_prueba():
                            # Juego ya iniciado dentro de un minijuego
                            # no marcado y Minar marcado: salir con
                            # EXIT y minar, sin esperar a Jose.
                            if time.time() - getattr(self, "_salir_no_marcado_t", 0) > 5:
                                self._salir_no_marcado_t = time.time()
                                log("SALIR_MINIJUEGO_NO_MARCADO",
                                    actividad=modo_visto,
                                    nota="clic en EXIT y sigo a minar")
                                _fr_exit = getattr(
                                    self, "_last_full", None)
                                self._click(
                                    _punto_exit(_fr_exit)
                                    if _fr_exit is not None else
                                    [full[0] * 0.9625,
                                     full[1] * 0.75])
                            time.sleep(0.5); continue
                        self._set_status(
                            f"Veo {NOMBRES_ACTIVIDAD.get(modo_visto, modo_visto)} "
                            "pero no está marcado. Sal del minijuego "
                            "o márcalo y sigo solo.")
                        time.sleep(0.3); continue
                    if time.time() - self._ultimo_estado_completo > 2.0:
                        completo = self._detectar_estado_completo(frame, half, full)
                        if not completo["juego_abierto"]:
                            self._set_status("No veo IdleOn abierto. Ábrelo en Steam "
                                            "y sigo solo; mientras, observo.")
                            if time.time() - self.estado_desde > 20:
                                self._auto_diag("juego-no-abierto")
                    if (not modo_visto and det.get("platform")
                            and self.actividad == "hoops"
                            and time.time() - getattr(
                                self, "_perdida_reciente_t", 0) < 120):
                        # diag-fa1a: seguía dentro de canastas pero
                        # sin aro clasificado se puso a buscar ITEMS
                        # dentro del minijuego, en ciclo. Con la
                        # plataforma visible la partida sigue: no
                        # busco item, espero a reclasificar.
                        log("PARTIDA_SIGUE_SIN_CLASIFICAR",
                            actividad="hoops",
                            nota="plataforma visible tras perdida "
                                 "reciente: no busco ITEMS dentro "
                                 "del minijuego")
                        self._set_status(
                            "Sigo dentro de canastas pero no veo el "
                            "aro: espero a verlo, no busco items.")
                        time.sleep(0.4); continue
                    if modo_visto and estado == "buscando_item":
                        # Partida viva: nunca buscar item ni esperar
                        # cooldown con el minijuego en pantalla.
                        if self._prioridad_minijuego_visible(
                                frame, "buscando_item"):
                            continue
                    if estado == "aviso" and modo_visto and \
                            det.get("game_over"):
                        self._salir_partida_terminada(
                            frame, modo_visto, det, "aviso")
                        time.sleep(0.3); continue
                    if estado == "aviso" and modo_visto:
                        _presionada_ent = getattr(
                            self, "_ultimo_intento_actividad",
                            None) or self.actividad
                        if _presionada_ent \
                                and modo_visto != _presionada_ent:
                            # Entró OTRA actividad que la
                            # presionada: no cuenta como éxito
                            # del aviso de la presionada ni le
                            # borra sus fallos; la partida
                            # visible se juega igual (ya está
                            # abierta) con la discrepancia en
                            # el log.
                            log("ENTRADA_ACTIVIDAD_DISTINTA",
                                presionada=_presionada_ent,
                                vista=modo_visto,
                                nota="entró otra actividad que "
                                     "la presionada: no reseteo "
                                     "fallos de aviso de la "
                                     "presionada")
                        else:
                            self._aviso_fallos_seguidos = {}
                        # No siempre sale diálogo: puede entrar directo
                        # a la pantalla inicial del minijuego (dardos
                        # verificado) o ya en juego. Eso es éxito de
                        # entrada: nada de AVISO_NO_DETECTADO ni volver
                        # a buscando_item. Canastas: sin evidencia de
                        # pantalla inicial propia, genérico — si se
                        # clasifica canastas, a aprender su oscilación.
                        log("ENTRADA_MINIJUEGO", actividad=modo_visto,
                            pantalla_inicial=bool(det.get("tablero")),
                            nota="entró directo tras la presión larga, sin diálogo")
                        self._marcar_avance(
                            f"entrada a minijuego sin diálogo ({modo_visto})", 6)
                        self.actividad = modo_visto
                        self._diag_episodio = False
                        self._retry_wait = 2.0
                        if modo_visto == "darts" and det.get("texto_inicio"):
                            self._preparar_inicio_dardos(det, "aviso")
                        else:
                            self._learn = {"modo": None, "buenos": 0,
                                           "muestras": []}
                            self._set_estado("aprendiendo",
                                             "entró al minijuego, observo")
                        time.sleep(0.15); continue
                    if modo_visto and estado != "aviso":
                        res = self._aprender(modo_visto, det, full)
                        if res == "game_over":
                            if time.time() >= getattr(
                                    self, "_game_over_bloqueo_hasta", 0):
                                self._salir_partida_terminada(
                                    frame, modo_visto, det, estado)
                            time.sleep(0.3); continue
                        if res == "pantalla_inicial":
                            self._preparar_inicio_dardos(det, estado)
                            time.sleep(0.15); continue
                        if res != "rechazado":
                            if res:
                                self._retry_wait = 2.0
                            self._set_status(f"Aprendiendo {modo_visto}… "
                                            f"({self._learn['buenos']}/10)")
                            time.sleep(0.08); continue
                        # falso positivo estático: seguir al flujo de inventario
                    # no hay minijuego visible
                    # El diálogo sí/no manda sobre cooldown: si está en
                    # pantalla se clica la opción verde y se verifica
                    # la entrada, aunque un banner de la otra actividad
                    # siga visible arriba (diag-0218).
                    dialogo = detect_dialogo_si_no(frame)
                    if dialogo:
                        # El diálogo sí/no es de canastas: solo
                        # se atiende si la actividad presionada
                        # es canastas (o ninguna en esta
                        # corrida). Si se presionó dardos, un
                        # diálogo de canastas viejo en pantalla
                        # no se clica: entraría a otra actividad.
                        _presionada_dlg = getattr(
                            self, "_ultimo_intento_actividad",
                            None)
                        if _presionada_dlg not in (None, "hoops") \
                                and estado == "aviso":
                            log("DIALOGO_OTRA_ACTIVIDAD",
                                presionada=_presionada_dlg,
                                nota="diálogo de canastas visible "
                                     "pero se presionó otra "
                                     "actividad: no lo clico")
                            dialogo = None
                    if dialogo:
                        if self.actividad is None:
                            self.actividad = "hoops"
                        if self._actividad_permitida("hoops"):
                            self.actividad = "hoops"
                            if self._atender_dialogo(frame, dialogo):
                                time.sleep(0.2); continue
                        elif self._hacer().get("minar"):
                            # Canastas no marcado y quiero minar: salir
                            # del diálogo con la opción roja si se ve.
                            rojo = dialogo.get("rojo") or []
                            if len(rojo) == 4 and not self._es_prueba():
                                log("DIALOGO_SALIR_NO_MARCADO",
                                    nota="canastas no marcado: clic en la "
                                         "opción roja y sigo a minar")
                                self._click((rojo[0] + rojo[2] / 2, rojo[1] + rojo[3] / 2))
                                time.sleep(0.5); continue
                    banner = self._detectar_banner(frame)
                    if banner:
                        segundos, act_banner = banner
                        # Un banner solo confirma la actividad recién
                        # intentada (presión larga + estado aviso). El
                        # banner anterior que sigue visible al cambiar
                        # de actividad no confirma la nueva: se ignora
                        # y se sigue al intento real de la nueva.
                        modo_cd = self._banner_confirma(act_banner, segundos)
                        if not modo_cd and act_banner and segundos:
                            # Banner que NOMBRA la actividad (título
                            # Darts/Basketball) ya visible al arrancar
                            # con el juego iniciado: su cooldown es de
                            # esa actividad, se registra y se muestra
                            # sin tener que presionarla para saberlo.
                            self._cd_visto_en_banner(act_banner, segundos)
                            if (estado in ("aprendiendo", "buscando_item")
                                    and self._actividad_disponible() is None):
                                self._entrar_cooldown(
                                    act_banner, segundos,
                                    "banner visible al arrancar",
                                    confirmado=True,
                                    tiempo_confirmado=True)
                                continue
                        if modo_cd:
                            self._registrar_banner_cooldown(modo_cd, segundos)
                            continue
                        _estanc = getattr(self, "_banner_estancado", None)
                        if segundos is None and act_banner and \
                                _estanc and _estanc[0] == act_banner \
                                and time.time() - _estanc[1] < 120:
                            pass  # banner fijo ya aceptado: cuenta mantenida
                        elif segundos is None and act_banner and \
                                estado != "aviso" and not (
                                    self.cooldown_hasta.get(
                                        act_banner, 0) > time.time()
                                    and act_banner in
                                    self.cooldown_confirmado):
                            # diag-33: ya registrado y vigente no
                            # intercepta cada frame la busqueda
                            # del otro item (dardos tardo 83 s).
                            # diag-66fc80ca: banner que NOMBRA la
                            # actividad (Basketball) visible pero
                            # segundos ilegibles: es cooldown de
                            # esa actividad aunque no se la haya
                            # presionado recien. Registrar espera
                            # corta en vez de presionarla en loop.
                            log("BANNER_NOMBRADO_ILEGIBLE",
                                actividad=act_banner, estado=estado,
                                nota="banner nombra la actividad, "
                                     "segundos ilegibles: cooldown "
                                     "con espera corta, no presiono "
                                     "el item en loop")
                            self._registrar_banner_cooldown(
                                act_banner, None)
                            continue
                        if time.time() - self._banner_ignorado_log_t > 5:
                            self._banner_ignorado_log_t = time.time()
                            log("BANNER_IGNORADO_SIN_INTENTO",
                                segundos=segundos, actividad_banner=act_banner,
                                estado=estado, actividad=self.actividad,
                                ultimo_intento=self._ultimo_intento_actividad,
                                nota="banner visible sin intento recién "
                                     "hecho de esa actividad: no confirma "
                                     "nada, sigo al intento real")
                    if estado == "aviso":
                        boton = self._buscar_boton_dialogo(frame)
                        if boton:
                            x, y, razon = boton
                            apr = self.cfg.setdefault("aprendido", {})
                            apr["dialogo_boton"] = {"pos": [x, y], "razon": razon,
                                                    "actividad": self.actividad}
                            self._persistir()
                            self._aviso_fallos_seguidos = {}
                            log("AVISO_BOTON", pos=[int(x), int(y)], razon=razon,
                                actividad=self.actividad)
                            self._marcar_avance("aviso de jugar encontrado", 6)
                            if not self._es_prueba():
                                if self._registrar_loop("accion", "clic_aviso",
                                                        (x, y)):
                                    continue  # loop: corrida detenida
                                self._click((x, y), espera_mouse=0.12)
                            self._learn = {"modo": None, "buenos": 0, "muestras": []}
                            self._set_estado("aprendiendo", "aviso aceptado")
                            continue
                        # Si ya clicqué el diálogo, dar hasta 10 s a
                        # que se clasifique la entrada antes de rendirme.
                        limite_aviso = 7
                        if getattr(self, "_dialogo_clics", 0):
                            limite_aviso = max(
                                7, self._dialogo_clic_t - self.estado_desde + 10)
                        if time.time() - self.estado_desde > limite_aviso:
                            # Jose: pantalla igual, inventario
                            # abierto = presion sin efecto.
                            _nombre_item = ("balon"
                                            if self.actividad == "hoops"
                                            else "dardos")
                            _item_sigue = self._buscar_plantilla(
                                frame, _nombre_item)
                            log("AVISO_NO_DETECTADO", actividad=self.actividad,
                                clics_dialogo=getattr(self, "_dialogo_clics", 0),
                                inventario_sigue_abierto=bool(_item_sigue),
                                nota="pantalla igual con inventario "
                                     "abierto: presion sin efecto, "
                                     "reintento varia punto/duracion"
                                     if _item_sigue else None)
                            # Evidencia del banner en ese instante
                            # (diag-66fc80ca: recopilacion sin
                            # frames y banner fuera del recorte).
                            Hf, Wf = frame.shape[:2]
                            self._recop_frame(
                                frame[:int(Hf * 0.42),
                                      int(Wf * 0.45):],
                                "aviso-no-detectado-banner",
                                {"actividad": self.actividad})
                            self._registrar_aviso_no_detectado()
                            self._auto_diag("aviso-no-detectado")
                            self._set_status("No vi el aviso de jugar. Diagnóstico "
                                            "generado, mándaselo a Natalia. Sigo intentando.")
                            self._next_try = time.time() + self._retry_wait
                            self._retry_wait = min(10.0, self._retry_wait * 2)
                            self._set_estado("buscando_item", "reintento tras aviso no visto")
                        time.sleep(0.25); continue
                    # buscar item para iniciar la actividad disponible
                    if time.time() - self.estado_desde < 2.5 and estado == "aprendiendo":
                        time.sleep(0.15); continue  # dar tiempo a que cargue el juego
                    modo = self._actividad_disponible()
                    if modo is None:
                        self._set_estado("cooldown", "sin actividad disponible")
                        continue
                    self.actividad = modo
                    if self._recoger_ores_antes_minijuego(
                            frame, modo):
                        time.sleep(0.4); continue
                    if estado != "buscando_item":
                        self._set_estado("buscando_item", "no hay minijuego, busco item")
                    nombre = "balon" if modo == "hoops" else "dardos"
                    otro_nombre = "dardos" if modo == "hoops" else "balon"
                    hallado = self._buscar_plantilla(frame, nombre)
                    if hallado:
                        cx, cy, conf, esc = hallado
                        apr = self.cfg.setdefault("aprendido", {})
                        apr["item_" + modo] = {"pos": [cx, cy], "confianza": round(conf, 3)}
                        self._persistir()
                        log("ITEM_ENCONTRADO", actividad=modo, pos=[cx, cy],
                            confianza=f"{conf:.2f}", escala=esc,
                            inventario_abierto=True,
                            clics_items_previos=self._items_intentos)
                        self._diag_episodio = False
                        self._items_intentos = 0
                        self._item_fallos_seguidos = 0
                        self._marcar_avance(f"item encontrado ({modo})", 3)
                        self._presion_larga_item(modo, (cx, cy), frame)
                        continue
                    # ¿se ve el otro item? entonces el inventario SÍ está
                    # abierto: no clicar ITEMS (lo cerraría)
                    otro_hallado = self._buscar_plantilla(frame, otro_nombre)
                    if otro_hallado:
                        log("INVENTARIO_ABIERTO_SIN_ITEM", actividad=modo,
                            otro_item=otro_nombre,
                            pos=[otro_hallado[0], otro_hallado[1]],
                            confianza=f"{otro_hallado[2]:.2f}",
                            nota="no clico ITEMS, cerraría el inventario")
                    elif time.time() < self._items_espera_hasta:
                        # clic en ITEMS reciente: dar tiempo a que abra
                        self._set_status("Esperando a que abra el inventario…")
                        time.sleep(0.4); continue
                    elif self._items_intentos < 2:
                        # inventario cerrado: abrirlo yo con clic en ITEMS
                        # (primer intento + un reintento)
                        if self._abrir_inventario(frame, modo):
                            time.sleep(0.4); continue
                        log("INVENTARIO_NO_ABRIO", actividad=modo,
                            intentos=self._items_intentos,
                            nota="botón ITEMS no localizado")
                    else:
                        log("INVENTARIO_NO_ABRIO", actividad=modo,
                            intentos=self._items_intentos,
                            nota="tras clic en ITEMS no aparecieron los items")
                    if time.time() - self.estado_desde > 6:
                        # diag-fa1a: este ciclo se repetía con esperas
                        # crecientes sin declarar atasco (parado en
                        # silencio). Ahora: conteo, tope de espera y
                        # a los 4 fallos seguidos recuperación o paro
                        # con motivo claro en la salida.
                        # diag-c201: si el juego no está enfocado
                        # puede estar tapado (Chrome encima) y
                        # estaría buscando sobre otra ventana:
                        # primero IdleOn al frente y re-detecto,
                        # sin contar el ciclo.
                        if not self._ventana_enfocada():
                            if self._traer_idleon_al_frente(
                                    "buscando item, el juego no "
                                    "estaba enfocado"):
                                self.estado_desde = time.time()
                                self._items_intentos = 0
                                self._next_try = time.time() + 0.5
                                time.sleep(0.4); continue
                            log("ERROR",
                                contexto="idleon_al_frente",
                                detalle="buscando item y no pude "
                                        "traer IdleOn al frente; "
                                        "cuento el ciclo")
                        self._item_fallos_seguidos = getattr(
                            self, "_item_fallos_seguidos", 0) + 1
                        log("ITEM_NO_ENCONTRADO_CICLO", actividad=modo,
                            fallos_seguidos=self._item_fallos_seguidos,
                            nota="sin item ni boton ITEMS: cuento el "
                                 "ciclo, no espero en silencio")
                        self._auto_diag("item-no-encontrado")
                        if self._item_fallos_seguidos >= 4:
                            self._item_fallos_seguidos = 0
                            if self._hacer().get("minar") and \
                                    self._actividad_disponible() is None:
                                log("RECUPERACION_ITEM_A_MINERIA",
                                    nota="sin item pero todo en "
                                         "cooldown: a minar")
                                self._set_estado(
                                    "cooldown",
                                    "sin item, todo en cooldown: mino")
                                continue
                            log("ERROR",
                                contexto="item no encontrado, atasco",
                                detalle="4 ciclos sin item ni boton "
                                        "ITEMS; paro con motivo y "
                                        "diagnostico para Natalia")
                            self._detener_por_sin_avance(
                                time.time(), 0.0,
                                motivo="item_no_encontrado_atasco",
                                detalle="no encontre el item ni el "
                                        "boton ITEMS en 4 ciclos")
                            continue
                        self._set_status("No encuentro el balón/dardos en el inventario. "
                                        "Diagnóstico actualizado en "
                                        "diagnostico-natalia.zip, mándaselo a Natalia.")
                        self._next_try = time.time() + self._retry_wait
                        self._retry_wait = min(10.0, self._retry_wait * 2)
                        self.estado_desde = time.time()
                        self._items_intentos = 0
                    else:
                        self._set_status(f"Buscando {'balón' if modo=='hoops' else 'dardos'} "
                                        "en el inventario…")
                    time.sleep(0.4); continue

                # ---- jugando: ROI rápido como la versión optimizada ----
                mode = self.actividad or self._modo_actual()
                if not self._actividad_permitida(mode):
                    self._tiro_pendiente = None
                    self._learn = {"modo": None, "buenos": 0,
                                   "muestras": []}
                    self._set_estado(
                        "aprendiendo",
                        f"{mode} desmarcado: dejo de jugarlo y re-detecto")
                    continue
                if self._tiro_pendiente and self._observar_tiro(sct, mon, full):
                    continue
                a, b = self._roi_centers(mode)
                chequeo_texto = (t_frame - self._ultimo_chequeo_texto > 1.0)
                amplio = (a is None or b is None or self._lost_frames > 15
                          or t_frame - self._last_wide > 10.0 or chequeo_texto)
                if amplio:
                    self._last_wide = t_frame
                    img = np.array(sct.grab(reg))[:, :, :3][:, :, ::-1]
                    self._last_full = np.ascontiguousarray(img)
                    self._last_full_t = time.time()
                    frame = cv2.resize(self._last_full, (full[0] // 2, full[1] // 2))
                    if chequeo_texto:
                        self._ultimo_chequeo_texto = t_frame
                        go = detect_game_over(frame, (0, 0), 0.5, full)
                        if go:
                            # diag-769d: en dardos nadie revisaba el
                            # fin en partida; siguio "jugando" una
                            # pantalla muerta 45 s y luego ciclo.
                            self._salir_partida_terminada(
                                self._last_full, mode,
                                {"game_over": go}, "jugando")
                            continue
                    if mode == "darts" and chequeo_texto:
                        self._ultimo_chequeo_texto = t_frame
                        texto = detect_texto_inicio(frame, (0, 0), 0.5, full)
                        if texto and not self._inicio_dardos:
                            modo_t, det_t = self._clasificar(frame, full)
                            if modo_t == "darts":
                                log("TEXTO_INICIO_EN_JUGANDO", texto_inicio=texto,
                                    nota="seguía en pantalla inicial, "
                                         "vuelvo a apuntar al tablero")
                                self._preparar_inicio_dardos(det_t, "jugando")
                                continue
                        elif self._inicio_dardos and not texto \
                                and not self._inicio_lanzamientos:
                            # diag-33: un texto falso desapareció
                            # sin lanzamiento y se «confirmó» un
                            # inicio que nunca hubo.
                            log("INICIO_SOSPECHOSO_SIN_LANZAMIENTO",
                                nota="el texto desapareció sin "
                                     "lanzar: no confirmo inicio, "
                                     "re-clasifico")
                            self._inicio_dardos = False
                            self._learn = {"modo": None,
                                           "buenos": 0,
                                           "muestras": []}
                            self._set_estado(
                                "aprendiendo",
                                "inicio sospechoso sin lanzamiento")
                            continue
                        elif self._inicio_dardos and not texto:
                            log("INICIO_CONFIRMADO",
                                lanzamientos=self._inicio_lanzamientos,
                                angulo_objetivo=self._angulo_objetivo_dardos(),
                                intentos=self._inicio_intentos,
                                nota="el texto desapareció: partida "
                                     "empezada; el ángulo objetivo "
                                     "aprendido queda en calibracion.json")
                            self._inicio_dardos = False
                            self._inicio_lanzamientos = 0
                            self._sin_clic_desde = time.time()
                            self._sin_clic_stats = None
                            self._sin_clic_avisos = 0
                            self._marcar_avance("partida de dardos empezada",
                                                forzar=True)
                        elif (self._inicio_dardos and texto
                                and self._inicio_lanzamientos >=
                                INICIO_DARDOS_MAX_LANZAMIENTOS
                                and t_frame - self._inicio_ultimo_lanzamiento > 2.5):
                            log("INICIO_NO_ARRANCA",
                                lanzamientos=self._inicio_lanzamientos,
                                texto_inicio=texto,
                                angulo_objetivo=self._angulo_objetivo_dardos(),
                                angulo_min_obs=self._angulo_min_obs,
                                sin_disparo=self._inicio_sin_disparo,
                                intentos=self._inicio_intentos,
                                nota="lanzamientos observados con ajuste "
                                     "de ángulo y el texto sigue: "
                                     "diagnóstico con la tabla de "
                                     "intentos para Natalia")
                            self._inicio_dardos = False
                            self._inicio_lanzamientos = 0
                            self._diag_episodio = False
                            self._auto_diag("inicio-dardos-no-arranca")
                            self._espera_hasta = time.time() + 25
                            # No retomar la pantalla inicial al instante
                            # (diag-0227: ciclos seguidos sin pausa).
                            self._inicio_bloqueo_hasta = time.time() + 25
                            self._set_estado("esperando",
                                             "inicio de dardos no arrancó, "
                                             "diagnóstico generado")
                            continue
                    if mode == "darts":
                        msg, fire, det = self._step_darts(frame, (0, 0), 0.5, full, sct, mon)
                    else:
                        msg, fire, det = self._step_hoops(frame, (0, 0), 0.5, full, sct, mon)
                    if a is not None and b is not None and fire:
                        fire = False
                        det["razon_no_clic"] = "busqueda_amplia"
                elif mode == "darts":
                    msg, fire, det = self._step_darts(None, None, 1.0, full, sct, mon)
                else:
                    msg, fire, det = self._step_hoops(None, None, 1.0, full, sct, mon)
                s = getattr(self, "stats", {})
                s["frames"] += 1; self._periodic_frames += 1
                s["frames_" + mode] += 1
                completo = det.get("razon_no_clic") not in (
                    "sin_rojo", "sin_dardo", "sin_deteccion")
                # diag-0b30: det trae "arm" (el dardo) pero el
                # contador se llama det_dardo; s["det_arm"] tronaba
                # cada frame en dardos y nunca llegaba al clic.
                # Mapa explicito y conteo seguro: una estadistica
                # jamas debe tumbar el bucle.
                for clave, contador in (("red", "det_red"),
                                        ("arm", "det_dardo"),
                                        ("platform", "det_platform"),
                                        ("rim", "det_rim")):
                    if det.get(clave):
                        s[contador] = s.get(contador, 0) + 1
                self._lost_frames = 0 if completo else self._lost_frames + 1
                now = time.time()
                if completo:
                    self._last_complete = now
                    self._diag_episodio = False
                elif now - self._last_complete > (
                        20 if det.get("red") else 6):
                    # diag-f8732837: rojo visible = tablero en
                    # pantalla; sin dardo 6 s no es fin de
                    # partida (plataforma reubicada, cola fuera
                    # de pista). Solo sin rojo se pierde a 6 s.
                    # se acabó el minijuego o se perdió: re-aprender / buscar item
                    log("ACTIVIDAD_TERMINADA_O_PERDIDA", actividad=mode,
                        segundos_sin_deteccion=f"{now - self._last_complete:.0f}",
                        jugando_desde_s=f"{now - self._jugando_desde:.0f}"
                        if self._jugando_desde else None,
                        intentos=self.intentos.get(mode),
                        nota="re-detecto estado: cooldown, menú o reiniciar")
                    self._perdida_reciente_t = now
                    self._marcar_avance(
                        f"actividad terminada o perdida detectada ({mode})",
                        forzar=True, reiniciar_nivel=True)
                    self._learn = {"modo": None, "buenos": 0, "muestras": []}
                    self._set_estado("aprendiendo", "detección perdida, re-busco")
                    continue
                # anti-estático en partida: diferencia/ángulo fijos sin
                # clic posible = no era minijuego, re-clasificar ya
                if completo and not fire:
                    valor = det.get("diferencia", det.get("angulo_deg"))
                    if valor is not None:
                        self._hist_jugando.append((now, float(valor)))
                        self._hist_jugando = [(t, v) for t, v in self._hist_jugando
                                              if now - t <= 7.0]
                        hist = self._hist_jugando
                        if len(hist) >= 10 and now - hist[0][0] >= 6.0:
                            vals = [v for _, v in hist]
                            rango = max(vals) - min(vals)
                            lim = 3.0 if mode == "hoops" else 0.6
                            if rango < lim:
                                log("RECLASIFICAR_ESTATICO", actividad=mode,
                                    rango=round(rango, 2), limite=lim,
                                    segundos=round(now - hist[0][0], 1),
                                    nota="valor fijo e imposible en partida")
                                det_rech = ({"platform": {"cx": det["plataforma"][0] + det["plataforma"][2] / 2,
                                                          "cy": det["plataforma"][1] + det["plataforma"][3] / 2},
                                             "rim": {"cx": det["aro"][0] + det["aro"][2] / 2,
                                                     "cy": det["aro"][1] + det["aro"][3] / 2}}
                                            if mode == "hoops" else
                                            {"red": {"cx": det["rojo_cx"], "cy": det["rojo_cy"]}})
                                self._rechazar_estatico(mode, det_rech,
                                                        "estático ya jugando")
                                self._hist_jugando = []
                                self._marcar_avance(
                                    "falso positivo estático rechazado en partida",
                                    forzar=True, reiniciar_nivel=True)
                                self._set_estado("aprendiendo",
                                                 "re-clasifico: no era minijuego")
                                continue
                elif fire:
                    self._hist_jugando = []
                if fire and self._tiro_pendiente:
                    # diag-0236: el siguiente clic pisaba el tiro
                    # pendiente antes de resolverlo (ventana 3,2 s,
                    # clics cada ~2,5 s) y ningún resultado se
                    # observó en 60 clics. Un tiro a la vez.
                    fire = False
                    det["razon_no_clic"] = "observando_resultado"
                self._recop_registrar("modelo_entrada_frame", {
                    "actividad": mode, "fire": bool(fire),
                    "det": {k: det.get(k) for k in (
                        "angulo_deg", "error_px", "diferencia",
                        "prediccion", "prediccion_error_px",
                        "velocidad_px_s", "omega_deg_s",
                        "objetivo", "angulo_objetivo",
                        "viento_mph", "viento_dir",
                        "viento_dir_x", "mano", "dist_px",
                        "bust_activo", "life_activo",
                        "vidas_est",
                        "razon_no_clic", "deteccion_cruda",
                        "rojo_cache_edad_s", "rojo_fuente",
                        "modelo_confianza") if k in det}})
                _lf_t = getattr(self, "_last_full_t", None)
                if (now - getattr(self, "_recop_frame_ultimo", 0)
                        >= 0.15
                        and getattr(self, "_last_full", None)
                        is not None
                        and _lf_t != getattr(
                            self, "_recop_frame_fuente_t", None)):
                    self._recop_frame_ultimo = now
                    self._recop_frame_fuente_t = _lf_t
                    self._recop_frame(
                        self._last_full,
                        mode + ("-inicio-secuencia"
                                if self._inicio_dardos
                                else "-secuencia"),
                        {"fire": bool(fire),
                         "razon_no_clic": det.get(
                             "razon_no_clic")})
                self._seguir_sin_clic(mode, det, fire, now)
                if fire and self.armed and now - self.last_click > 0.9:
                    if self._es_prueba():
                        msg += "  ★ AQUÍ daría clic (prueba)"
                        s["test_clicks"] += 1
                        log("DECISION", modo=mode, accion="daria_clic_prueba", **det)
                    else:
                        try:
                            foto_previa, _ = self._grab()
                        except Exception:
                            foto_previa = None
                        # Dardos: clic en un punto seguro de la ventana;
                        # el punto no importa (Jose), importa el momento
                        # según el ángulo del dardo. Canastas: centro.
                        if mode == "darts":
                            estrategia = "punto_seguro"
                            pos_clic = self._punto_clic_seguro(full)
                        else:
                            estrategia, pos_clic = "centro", [full[0] / 2.0, full[1] / 2.0]
                        det["clic_estrategia"] = estrategia
                        det["clic_pos_local"] = pos_clic
                        t_decision = time.time()
                        t_clic0 = time.perf_counter()
                        _, pos_pantalla = self._click(pos_clic)
                        t_clic1 = time.perf_counter()
                        det["clic_timestamps"] = {
                            "frame_t": round(now, 3),
                            "decision_t": round(t_decision, 3),
                            "clic_inicio_perf": round(t_clic0, 4),
                            "clic_fin_perf": round(t_clic1, 4),
                            "latencia_real_ms": round(
                                (t_clic1 - t_clic0) * 1000.0, 1),
                            # desde el frame, no desde despues
                            # del step: la deteccion tambien
                            # es latencia del disparo
                            "frame_a_clic_ms": round(
                                (t_decision - t_frame) * 1000.0, 1)}
                        self._recop_registrar("clic", {
                            "actividad": mode,
                            "timestamps": det["clic_timestamps"],
                            "pos_local": pos_clic,
                            "error_px": det.get("error_px"),
                            "angulo_deg": det.get("angulo_deg"),
                            "diferencia": det.get("diferencia")})
                        self._recop_fase("clic", t_clic0)
                        det["clic_pos_pantalla"] = list(pos_pantalla) if pos_pantalla else None
                        if pos_pantalla is None:
                            # Clic bloqueado (sin foco/destino inseguro):
                            # no es un tiro, no se cuenta ni se observa.
                            det["razon_no_clic"] = "clic_bloqueado_sin_foco"
                            log("DECISION", modo=mode, accion="no_clic_bloqueado", **det)
                            self.last_click = now
                            self._set_status("No clicqué: el juego no tiene el foco o el destino no es seguro.")
                            continue
                        msg += "  ★ CLIC"
                        if self._inicio_dardos and mode == "darts":
                            self._inicio_lanzamientos += 1
                            self._inicio_ultimo_lanzamiento = time.time()
                            intento = {
                                "lanzamiento": self._inicio_lanzamientos,
                                "pos_local": pos_clic,
                                "pos_pantalla": det["clic_pos_pantalla"],
                                "impacto_y": det.get("impacto_y"),
                                "tablero_y": det.get("tablero_y"),
                                "angulo_deg": det.get("angulo_deg"),
                                "angulo_objetivo": det.get("angulo_objetivo")}
                            self._inicio_intentos.append(intento)
                            log("LANZAMIENTO_INICIO", **intento,
                                nota="clic en punto seguro al llegar el "
                                     "dardo al ángulo objetivo; observo "
                                     "el vuelo y verifico que el texto "
                                     "desaparezca")
                            self._captura_tras_clic(mode, det)
                            # También el arranque se observa: sin eso no
                            # hay ajuste de ángulo ni detección de
                            # clic que no disparó.
                            self._tiro_pendiente = {
                                "modo": mode, "t": time.time(),
                                "det": dict(det), "observaciones": [],
                                "score_antes": (
                                    self._score_leer(
                                        foto_previa, "antes_clic")
                                    if foto_previa is not None
                                    else None),
                                "inicio": True}
                        else:
                            self._tiro_pendiente = {
                                "modo": mode, "t": time.time(),
                                "det": dict(det),
                                "observaciones": [],
                                "score_antes": (
                                    self._score_leer(
                                        foto_previa, "antes_clic")
                                    if foto_previa is not None
                                    else None)}
                        self._fotos_ultimo_tiro = {
                            "antes": foto_previa, "clic": None}
                        if foto_previa is not None and \
                                self._tiro_pendiente is not None:
                            try:
                                if mode == "darts":
                                    self._tiro_pendiente[
                                        "clavados_previos"] = [
                                        [round(c["cx"]),
                                         round(c["cy"])]
                                        for c in
                                        detect_dart_vuelo_candidatos(
                                            foto_previa)]
                                    self._tiro_pendiente[
                                        "colas_previas"] = [
                                        list(q) for q in
                                        _colas_clavadas_dardos(
                                            foto_previa,
                                            det.get("rojo_cx"))]
                                else:
                                    self._tiro_pendiente[
                                        "clavados_previos"] = [
                                        [round(c["cx"]),
                                         round(c["cy"])]
                                        for c in
                                        detect_ball_candidatos(
                                            foto_previa)]
                            except Exception:
                                pass
                        _pa = getattr(self, "_partidas", {}).get(mode) or {}
                        _es_inicio = bool(
                            (self._inicio_dardos and mode == "darts")
                            or not (_pa.get("aciertos")
                                    or _pa.get("fallos")))
                        det["es_inicio"] = _es_inicio
                        det["motivo_captura"] = (
                            "%s %s: %s objetivo=%s error=%s"
                            % ("inicio" if _es_inicio else "tiro",
                               mode,
                               ("angulo=%s" % det.get("angulo_deg")
                                if mode == "darts" else
                                "diferencia=%s" % det.get("diferencia")),
                               det.get("angulo_objetivo")
                               if mode == "darts"
                               else det.get("objetivo"),
                               det.get("error_px")))
                        if foto_previa is not None:
                            self._queue_annotated(
                                foto_previa, mode,
                                "tiro-antes-inicio" if _es_inicio
                                else "tiro-antes", det)
                        s["clicks"] += 1
                        if not (self._inicio_dardos and mode == "darts"):
                            reg = self.intentos.setdefault(
                                mode, {"clics": 0, "aciertos": 0, "fallos": 0})
                            reg["clics"] += 1
                            # sin_confirmar solo lo mueve el resultado
                            # observado, no el clic (doble conteo).
                        self._tol_extra_dardos = 1.0
                        self._persistir()
                        log("DECISION", modo=mode, accion="clic",
                            sin_confirmar=self.sin_confirmar[mode], **det)
                        self._tiros_diag.append({
                            "hora": datetime.datetime.now().isoformat(
                                timespec="seconds"),
                            "actividad": mode,
                            "angulo_deg": det.get("angulo_deg"),
                            "angulo_objetivo": det.get(
                                "angulo_objetivo"),
                            "diferencia": det.get("diferencia"),
                            "objetivo_dy": det.get("objetivo"),
                            "error_px": det.get("error_px"),
                            "velocidad_px_s": det.get(
                                "velocidad_px_s"),
                            "direccion": det.get("direccion"),
                            "omega_deg_s": det.get("omega_deg_s"),
                            "latencia_total_ms": det.get(
                                "latencia_total_ms"),
                            "prediccion_error_px": det.get(
                                "prediccion_error_px"),
                            "modelo_confianza": det.get(
                                "modelo_confianza"),
                            "resultado": None})
                        del self._tiros_diag[:-60]
                        self._marcar_avance(f"tiro hecho ({mode})", forzar=True)
                    if not self._es_prueba():
                        try:
                            foto, _ = self._grab()
                            self._last_full = foto
                            self._last_full_t = time.time()
                            if getattr(self, "_fotos_ultimo_tiro",
                                       None) is not None:
                                self._fotos_ultimo_tiro["clic"] = foto
                            self._queue_annotated(
                                foto, mode,
                                "tiro-clic-inicio"
                                if det.get("es_inicio")
                                else "tiro-clic", det)
                        except Exception:
                            log_error("captura anotada")
                    self.last_click = now; self.armed = False
                    self._set_status(msg)
                    self._last_ui = now
                elif fire and not self.armed:
                    pass
                elif fire:
                    log("DECISION", modo=mode, accion="no_clic_cooldown",
                        espera_s=f"{0.9 - (now - self.last_click):.2f}", **det)
                if not fire:
                    self.armed = True
                if now - self._last_periodic >= 1.0:
                    fps = self._periodic_frames / max(now - self._last_periodic, 0.001)
                    self._fps = fps
                    pared, proc = self._cpu_mark
                    if now > pared:
                        self._cpu_pct = 100.0 * (time.process_time() - proc) / (now - pared)
                    self._cpu_mark = (now, time.process_time())
                    log("ESTADO", modo=mode, estado=self.estado,
                        prueba=self._es_prueba(), fps=f"{fps:.1f}",
                        cpu_pct=f"{self._cpu_pct:.0f}", amplio=amplio,
                        armado=self.armed, **det)
                    self._asegurar_recop().serie(
                        "serie_fps_cpu", {
                            "t": round(now, 3),
                            "fps": round(fps, 1),
                            "cpu_pct_1_nucleo": round(
                                self._cpu_pct),
                            **(_ram_proceso_mb() or
                               {"ram_mb": None}),
                            "estado": self.estado,
                            "actividad": mode,
                            "amplio": bool(amplio)}, 600)
                    self._last_periodic = now; self._periodic_frames = 0
                if now - self._last_ui >= 0.25:
                    self._last_ui = now
                    self._update_health(mode, det)
                    self._set_status(msg)
            except Exception as e:
                # No perder la partida: tiro pendiente y partida
                # quedan como evidencia recuperable.
                log("EXCEPCION_BUCLE_EVIDENCIA", error=str(e),
                    tiro_pendiente=bool(getattr(self, "_tiro_pendiente", None)),
                    actividad=getattr(self, "actividad", None),
                    partidas=getattr(self, "_partidas", {}))
                log_error("bucle principal (watchdog reinicia el ciclo)")
                self._excepciones_bucle = [
                    t for t in getattr(self, "_excepciones_bucle", [])
                    if time.time() - t < 60] + [time.time()]
                if len(self._excepciones_bucle) >= 3:
                    self._excepciones_bucle = []
                    self.running = False
                    self._soltar_mouse()
                    self._set_estado(
                        "pausa", "errores repetidos en el bucle")
                    self.create_diagnostic(
                        "excepciones_bucle", automatico=True)
                    self._registrar_parada(
                        "excepciones_bucle",
                        "error repetido en el bucle principal "
                        "(%s); me detuve" % e)
                    continue
                self._soltar_mouse()
                sct = None
                self._learn = {"modo": None, "buenos": 0, "muestras": []}
                self._set_estado("aprendiendo", "excepción, auto-recuperación")
                self._set_status(f"Error recuperado: {e}. Sigo solo.")
                time.sleep(0.5)
            resto = t_frame + 1.0 / FPS_OBJETIVO - time.time()
            if resto > 0 and self.estado == "jugando":
                time.sleep(resto)


    def _seguir_sin_clic(self, mode, det, fire, now):
        """Jugando sin poder clicar: a los 15 s loguear motivo con
        valores y auto-corregir (ampliar tolerancia gradual en dardos;
        en canastas igual con su tolerancia de sesión), nunca 90 s en
        silencio. Tras 3 avisos sin clic, diagnóstico y re-clasificar."""
        if fire:
            self._sin_clic_desde = now
            self._sin_clic_stats = None
            self._sin_clic_avisos = 0
            return
        if not self._sin_clic_desde:
            self._sin_clic_desde = now
        st = self._sin_clic_stats or {"frames": 0, "con_deteccion": 0,
                                      "ang_min": None, "ang_max": None,
                                      "err_min": None, "err_max": None,
                                      "razones": {}}
        st["frames"] += 1
        razon = det.get("razon_no_clic", "?")
        st["razones"][razon] = st["razones"].get(razon, 0) + 1
        if det.get("angulo_deg") is not None:
            st["con_deteccion"] += 1
            for k, v in (("ang", det["angulo_deg"]), ("err", det.get("error_px"))):
                if v is None:
                    continue
                st[k + "_min"] = v if st[k + "_min"] is None else min(st[k + "_min"], v)
                st[k + "_max"] = v if st[k + "_max"] is None else max(st[k + "_max"], v)
        elif det.get("diferencia") is not None:
            st["con_deteccion"] += 1
            v = det.get("error_px")
            if v is not None:
                st["err_min"] = v if st["err_min"] is None else min(st["err_min"], v)
                st["err_max"] = v if st["err_max"] is None else max(st["err_max"], v)
            dv = det.get("diferencia")
            if dv is not None:
                st["dif_min"] = dv if st.get("dif_min") is None else min(st["dif_min"], dv)
                st["dif_max"] = dv if st.get("dif_max") is None else max(st["dif_max"], dv)
        self._sin_clic_stats = st
        if now - self._sin_clic_desde < SIN_CLIC_AVISO_S:
            return
        self._sin_clic_avisos += 1
        if mode == "darts" and not self._inicio_dardos:
            self._tol_extra_dardos = min(6.0, self._tol_extra_dardos * 1.5)
        log("SIN_CLIC_JUGANDO", actividad=mode, aviso=self._sin_clic_avisos,
            segundos=round(now - self._sin_clic_desde, 1),
            inicio_dardos=self._inicio_dardos,
            lanzamientos_inicio=self._inicio_lanzamientos,
            tol_extra_dardos=round(self._tol_extra_dardos, 2),
            stats=st, ultimo_det={k: det.get(k) for k in
                                  ("angulo_deg", "impacto_y", "error_px",
                                   "tolerancia", "caida_px", "razon_no_clic",
                                   "diferencia", "objetivo")},
            nota="sin clic: sigo observando y el diagnóstico trae "
                 "estos valores (ángulo, objetivo y rango visto)")
        # Historial completo para el diagnóstico (antes solo
        # quedaba el conteo de avisos: diag-9c03 salió pobre).
        if not hasattr(self, "_sin_clic_historial"):
            self._sin_clic_historial = []
        self._sin_clic_historial.append({
            "hora": datetime.datetime.now().isoformat(timespec="seconds"),
            "actividad": mode, "aviso": self._sin_clic_avisos,
            "stats": dict(st),
            "ultimo_det": {k: det.get(k) for k in
                           ("angulo_deg", "error_px", "diferencia",
                            "objetivo", "razon_no_clic")}})
        del self._sin_clic_historial[:-40]
        self._recop_registrar("sin_clic_aviso", {
            "actividad": mode, "aviso": self._sin_clic_avisos,
            "stats": st})
        self._recop_congelar("sin_clic_" + str(mode), {
            "aviso": self._sin_clic_avisos, "stats": st},
            min_intervalo_s=30.0)
        if getattr(self, "_last_full", None) is not None:
            self._queue_annotated(self._last_full, mode,
                                  "sin-clic-aviso", det)
        # diag-9c03: objetivo de canastas INALCANZABLE (aro muy
        # abajo, diferencia nunca llega a -24: error siempre
        # <= -28). Esperar/re-aprender repetía el loop sin tirar
        # nunca. Si el rango de error no incluye el 0, el
        # objetivo de sesión pasa al extremo más cercano visto y
        # se tira ahí; el resultado enseña como siempre.
        if (mode == "hoops" and st.get("err_min") is not None
                and st.get("con_deteccion", 0) >= 20):
            tol = float(det.get("tolerancia") or 8.0)
            objetivo = self._objetivo_hoops()
            nuevo = None
            if st["err_max"] < -tol:
                nuevo = objetivo + st["err_max"]
            elif st["err_min"] > tol:
                nuevo = objetivo + st["err_min"]
            if nuevo is not None:
                rango = self._hoops_aciertos_rango()
                if rango:
                    nuevo = max(rango["min"] - 20.0,
                                min(rango["max"] + 20.0, nuevo))
                else:
                    nuevo = max(-140.0, min(45.0, nuevo))
                if not hasattr(self, "_objetivo_sesion"):
                    self._objetivo_sesion = {}
                self._objetivo_sesion["hoops"] = nuevo
                log("OBJETIVO_INALCANZABLE", actividad=mode,
                    objetivo_antes=round(objetivo, 1),
                    objetivo_sesion=round(nuevo, 1),
                    err_min=round(st["err_min"], 1),
                    err_max=round(st["err_max"], 1),
                    dif_min=st.get("dif_min"), dif_max=st.get("dif_max"),
                    nota="el objetivo no se alcanza con el aro en "
                         "esta posición: tiro en el extremo más "
                         "cercano y aprendo del resultado")
                self._marcar_aprendizaje(
                    "objetivo inalcanzable corregido (hoops)",
                    "El objetivo de canastas no se alcanzaba; "
                    "tiro en el extremo más cercano y aprendo.")
                self._sin_clic_avisos = 0
        self._sin_clic_desde = now
        self._sin_clic_stats = None
        # diag-33: 3 avisos de 6 s = 18 s, no 45: re-clasifico
        # a mitad de partida buena. Esperar ~48 s reales.
        if self._sin_clic_avisos >= 8 and not self._inicio_dardos:
            self._diag_episodio = False
            self._auto_diag("jugando-sin-clic")
            self._learn = {"modo": None, "buenos": 0, "muestras": []}
            self._set_estado(
                "aprendiendo",
                "%d s jugando sin clicar: diagnóstico y re-clasifico"
                % int(self._sin_clic_avisos * SIN_CLIC_AVISO_S))

    def _velocity(self, value, modo="darts"):
        """Velocidad suavizada (EMA) y separada por modo: cambiar
        de dardos (rad) a canastas (px) no contamina la derivada.
        Saltos imposibles se descartan."""
        now = time.time()
        prevs = getattr(self, "_prev_por_modo", None)
        if prevs is None:
            prevs = self._prev_por_modo = {}
        vel = 0.0
        prev = prevs.get(modo)
        if prev is None and getattr(self, "prev", None):
            prev = (self.prev[0], self.prev[1], 0.0)  # semilla legacy
        if prev and now - prev[0] <= 0.5:
            # dt nominal mínimo: frames muy seguidos no anulan la
            # dirección (subiendo/bajando) ni explotan la derivada.
            delta = value - prev[1]
            cruda = delta / max(now - prev[0], 1.0/60.0)
            # Salto imposible = delta enorme entre frames, no la
            # derivada (con dt nominal la oscilación real da alto).
            tope_delta = (0.6 if modo == "darts"
                          else 240.0 if modo == "hoops_aro_x"
                          else 120.0)
            # omega real ~2 rad/s; 20 era un salto de
            # deteccion extrapolado con la latencia
            tope = 4.0 if modo == "darts" else 900.0
            cruda = max(-tope, min(tope, cruda))
            if abs(delta) <= tope_delta:
                anterior = prev[2] if len(prev) > 2 else cruda
                vel = 0.55 * cruda + 0.45 * anterior
        prevs[modo] = (now, value, vel)
        self.prev = (now, value)
        return vel

    def _tablero_cache_guardar(self, red, full, fuente):
        if red is None:
            return
        self._tablero_cache = {
            "cx": float(red["cx"]), "cy": float(red["cy"]),
            "w": float(red.get("w") or 30),
            "h": float(red.get("h") or 60),
            "t": time.time(), "full": list(full),
            "fuente": fuente}

    def _tablero_cache_usable(self, full, ahora=None):
        """Geometría del tablero ya conocida, con su edad.

        diag-63da: sin_rojo 65/72 frames en un tramo y el tiro
        se perdía aunque el tablero se conocía de sobra. Si el
        rojo no se ve este frame pero la geometría es reciente
        (<=30 s, misma ventana) o está aprendida en cfg, se usa
        esa y se registra la edad; el ángulo válido del dardo
        sigue siendo requisito para disparar."""
        ahora = time.time() if ahora is None else ahora
        cache = getattr(self, "_tablero_cache", None)
        if cache and list(full) == cache.get("full"):
            edad = ahora - cache["t"]
            if edad <= 30.0:
                return ({"cx": cache["cx"], "cy": cache["cy"],
                         "w": cache["w"], "h": cache["h"]},
                        round(edad, 1), cache.get("fuente"))
        aprendido = (self.cfg.get("darts_red")
                     if hasattr(self, "cfg") else None)
        if aprendido and 0 <= aprendido[0] < full[0] \
                and 0 <= aprendido[1] < full[1]:
            return ({"cx": float(aprendido[0]),
                     "cy": float(aprendido[1]),
                     "w": 30.0, "h": 60.0},
                    None, "aprendido_cfg")
        return None, None, None

    def _darts_excluidos_vigentes(self, ahora=None):
        ahora = time.time() if ahora is None else ahora
        vigentes = [(d, hasta) for d, hasta in
                    getattr(self, "_darts_angulos_excluidos", [])
                    if hasta > ahora]
        self._darts_angulos_excluidos = vigentes
        return [d for d, _ in vigentes]

    def _darts_registrar_angulo(self, angulo_deg, ahora=None):
        """Cluster constante en el tiempo: el dardo oscila; un
        ángulo clavado +-0.6° durante >=2 s y >=12 frames no es
        el dardo (fondo/mano). Se excluye 20 s y el detector
        busca el siguiente pico válido."""
        ahora = time.time() if ahora is None else ahora
        hist = getattr(self, "_darts_angulos_hist", None)
        if hist is None:
            hist = self._darts_angulos_hist = []
        hist.append((ahora, float(angulo_deg)))
        hist[:] = [(t, v) for t, v in hist if ahora - t <= 3.0]
        if len(hist) >= 12 and ahora - hist[0][0] >= 2.0:
            vals = [v for _, v in hist]
            if max(vals) - min(vals) <= 1.2:
                centro = round(sum(vals) / len(vals), 1)
                excluidos = self._darts_excluidos_vigentes(ahora)
                if not any(abs(centro - e) <= 6.0
                           for e in excluidos):
                    self._darts_angulos_excluidos.append(
                        (centro, ahora + 20.0))
                    log("DARTS_CLUSTER_CONSTANTE",
                        angulo_deg=centro, frames=len(hist),
                        span_s=round(ahora - hist[0][0], 1),
                        nota="ángulo clavado: no es el dardo que "
                             "oscila; lo excluyo 20 s y busco el "
                             "siguiente pico válido")
                    self._recop_registrar(
                        "darts_cluster_constante",
                        {"angulo_deg": centro,
                         "frames": len(hist)})
                hist.clear()
                return centro
        return None

    def _step_darts(self, frame, origin, esc, full, sct, mon):
        t0_fase = time.perf_counter()
        try:
            return self._step_darts_real(
                frame, origin, esc, full, sct, mon)
        finally:
            self._recop_fase("step_dardos", t0_fase)

    def _step_darts_real(self, frame, origin, esc, full, sct, mon):
        cfg = self.cfg
        W, H = full
        if frame is not None:
            # barra superior (viento/Bust/Life/corazones):
            # chequeo barato + OCR en hilo, sin bajar fps
            self._viento_refrescar(frame)
        excluidos = self._darts_excluidos_vigentes()
        det_info = {}
        # diag-33: la pista de mano en cfg era de la pantalla
        # inicial y el ROI no veía el dardo 23 s; la última mano
        # vista manda sobre la guardada.
        mano_pista = (getattr(self, "_last_seen", {}) or {}).get(
            "hand") or cfg.get("darts_hand")
        rojo_pista = (getattr(self, "_last_seen", {}) or {}).get(
            "red") or cfg.get("darts_red")
        if frame is not None:  # búsqueda amplia: frame reducido completo
            red = detect_red(frame, rojo_pista, origin, esc, full)
            # diag-61170143: step_dardos 64 ms/frame (15 fps,
            # 5.7 amplio) y tablero+rojo redundantes cada
            # frame (~24 ms en local). El tablero no se mueve
            # en partida: se re-detecta solo si falta el rojo
            # o cada 2 s (cambio de resolucion/ventana).
            if red is None or time.time() - getattr(
                    self, "_tablero_ultimo_t", 0) > 2.0:
                self._tablero_ultimo_t = time.time()
                tablero = detect_tablero_dardos(
                    frame, origin, esc, full)
                if tablero is not None:
                    red = tablero["red"]
            arm, det_info = detect_dart_angle_detalle(
                frame, mano_pista, origin, esc, full,
                excluir_deg=excluidos)
            if arm is None:
                # diag-f8732837: la plataforma se reubica tras
                # cada tiro y la cola queda fuera del radio de
                # la pista y de los 2 puntos fijos viejos.
                # Rejilla de pistas solo cuando no se ve.
                for fx, fy in ((0.38, 0.58), (0.42, 0.5),
                               (0.30, 0.50), (0.30, 0.62),
                               (0.38, 0.44), (0.46, 0.58),
                               (0.24, 0.56), (0.46, 0.44)):
                    arm, det_info = detect_dart_angle_detalle(
                        frame, [W * fx, H * fy], origin, esc, full,
                        excluir_deg=excluidos)
                    if arm is not None:
                        break
        else:  # ROI: franja del tablero + caja de la mano
            hand_c, red_c = self._roi_centers("darts")
            _by0, _by1 = _banda_contenido_y(W, H)
            f_red, o_red = self._grab_roi(sct, mon, red_c[0] - 240,
                                          _by0, red_c[0] + 240, _by1)
            red = detect_red(f_red, rojo_pista, o_red, 1.0, full)
            R = max(90, int(W * 0.11)) + 30
            f_arm, o_arm = self._grab_roi(sct, mon, hand_c[0] - R, hand_c[1] - R,
                                          hand_c[0] + R, hand_c[1] + R)
            arm, det_info = detect_dart_angle_detalle(
                f_arm, hand_c, o_arm, 1.0, full,
                excluir_deg=excluidos)
            if arm is None:
                for fx, fy in ((0.38, 0.58), (0.42, 0.5)):
                    arm, det_info = detect_dart_angle_detalle(
                        f_arm, [W * fx, H * fy], o_arm, 1.0, full,
                        excluir_deg=excluidos)
                    if arm is not None:
                        break
        rojo_cache_edad = None
        rojo_fuente = "visto"
        if red is not None:
            self._last_seen["red"] = [red["cx"], red["cy"]]
            self._tablero_cache_guardar(red, full, "visto")
        else:
            # sin_rojo no pierde el tiro si el tablero ya se
            # conoce (caché con edad o aprendido en cfg).
            red_cache, rojo_cache_edad, rojo_fuente = \
                self._tablero_cache_usable(full)
            if red_cache is not None and arm is not None:
                red = red_cache
                self._recop_registrar("darts_sin_rojo_con_cache", {
                    "edad_s": rojo_cache_edad,
                    "fuente": rojo_fuente,
                    "rojo": [red["cx"], red["cy"]]})
            else:
                rojo_fuente = None
        if arm is not None:
            self._last_seen["hand"] = [arm[1][0], arm[1][1]]
            self._darts_registrar_angulo(math.degrees(arm[0]))
        if red is None:
            return ("Dardos: no veo el segmento rojo; re-busco solo.", False,
                    {"red": False, "arm": arm is not None,
                     "deteccion_cruda": det_info,
                     "razon_no_clic": "sin_rojo"})
        if arm is None:
            return (f"Dardos: rojo en y={red['cy']:.0f}, no veo el dardo/dardo; re-busco solo.",
                    False,
                    {"red": True, "arm": False, "rojo_cx": round(red["cx"], 1),
                     "rojo_cy": round(red["cy"], 1),
                     "rojo_cache_edad_s": rojo_cache_edad,
                     "rojo_fuente": rojo_fuente,
                     "deteccion_cruda": det_info,
                     "razon_no_clic": "sin_dardo"})
        angle, hand = arm
        # Foto v22: angulo +15.3 grados. El dardo oscila aprox.
        # -64..-8; fuera de [-70,-5] es otra cosa (fondo/mano),
        # no un angulo: no se muestra como dato, no alimenta
        # velocidad/modelo y no se extrapola un error de 836px.
        if not (-70.0 <= math.degrees(angle) <= 20.0):
            return ("Dardos: ángulo sin leer (detección fuera de "
                    "la oscilación real); re-busco solo.", False,
                    {"red": True, "arm": False,
                     "angulo_crudo_deg": round(math.degrees(angle), 1),
                     "razon_no_clic": "angulo_fuera_de_rango"})
        omega = self._velocity(angle, "darts")
        mano_vy = self._velocity(hand[1], "darts_mano")
        # Latencia medida en clics reales (EMA); asumir 105 ms
        # disparaba tarde (diag-1e716141: 137-156 ms).
        lat = self._latencia_total_ms() / 1000.0
        pred_angle = angle + omega * lat
        # Escala con la ventana: caída proporcional a la distancia
        # mano-tablero (base ~1064 px a 1920) y tolerancia según el
        # alto real del segmento rojo (a 960x573 mide ~61 px).
        dist = max(red["cx"] - hand[0], 1.0)
        drop_ef = cfg["drop_px"] * dist / 1064.0
        tol_ef = max(8.0, min(40.0, red["h"] * 0.28)) * \
            getattr(self, "_tol_extra_dardos", 1.0)
        # viento leído de la barra; dirección sin leer (None)
        # no se aplica: no se inventa el empuje
        viento_mph = cfg.get("wind_mph") or 0
        viento_dir = cfg.get("wind_dir")
        wind = (viento_mph * cfg["wind_px"] * viento_dir
                * dist / 1064.0 if viento_dir else 0.0)
        # impacto_y del modelo viejo solo para el log/anotación: la
        # caída real es mucho mayor (diag-0227) y no manda el disparo.
        impact = hand[1] + math.tan(pred_angle) * dist + drop_ef + wind
        err = impact - red["cy"]
        # Disparo por ÁNGULO objetivo aprendido (mecánica de Jose: el
        # dardo sube y baja y así apuntas; al dar clic se dispara a la
        # altura que vaya el dardo). Se dispara al cruzar el objetivo
        # con el dardo subiendo, en inicio y en partida igual: apuntar
        # al rojo también pega en el tablero para empezar.
        angulo_deg = math.degrees(angle)
        pred_deg = math.degrees(pred_angle)
        # diag-0311: el rango del dardo cambia entre pantalla
        # inicial (llega a -30.75°) y partida (-24.6°), porque el
        # personaje se mueve. El mínimo observado se reinicia al
        # cambiar de fase; si no, un objetivo inalcanzable en
        # partida dejaba el programa 45 s sin disparar.
        fase = "inicio" if getattr(self, "_inicio_dardos", False) else "jugando"
        ahora_ang = time.time()
        if getattr(self, "_angulo_fase", None) != fase:
            self._angulo_fase = fase
            self._angulo_fase_desde = ahora_ang
            self._angulo_min_obs = None
            self._angulos_recientes = []
            self._objetivo_ef_prev = None
            self._prev_pred_deg_dardos = None
            self._prev_pred_err_dardos = None
            self._prev_pred_err_dardos_t = None
            self._prev_pred_deg_fire = None
            self._prev_pred_deg_fire_t = None
            self._mejor_pred_dardos = None
        recientes = getattr(self, "_angulos_recientes", [])
        recientes.append((ahora_ang, angulo_deg))
        self._angulos_recientes = [(t, v) for t, v in recientes
                                   if ahora_ang - t <= 3.5]
        min_obs = getattr(self, "_angulo_min_obs", None)
        if min_obs is None or angulo_deg < min_obs:
            min_obs = angulo_deg
            self._angulo_min_obs = min_obs
        min_reciente = min(v for _, v in self._angulos_recientes)
        objetivo = self._angulo_objetivo_dardos()
        # Modelo completo: el angulo bueno depende de direccion,
        # velocidad y latencia de ESTE frame, no es un numero fijo.
        omega_deg = math.degrees(omega)
        lat_total_ms = lat * 1000.0
        beta_m, conf_m = self._darts_modelo()
        pred_err = _darts_modelo_predecir(
            beta_m, pred_deg, omega_deg, lat_total_ms, dist,
            viento_mph=viento_mph, viento_dir=viento_dir,
            mano=hand, rojo_cy=red["cy"], mano_vy=mano_vy)
        # diag-63240a1a: beta[1] real +2.2..+7.1 (47 filas,
        # corr +0.58) pero la compuerta vieja solo aceptaba
        # pendiente NEGATIVA: el modelo se rechazaba siempre
        # y se disparaba con la recta de respaldo de signo
        # contrario (residuo medio -104 px, RMSE 146 en 20
        # tiros, contra RMSE walk-forward 44-51 del modelo).
        # Lo insano de diag-61170143 era pendiente ~0
        # (prediccion constante), no el signo: se acepta
        # |beta[1]| en [1.2, 9] de cualquier signo.
        pendiente_ef = beta_m[1]
        if not (1.2 <= abs(beta_m[1]) <= 9.0):
            # Pendiente colapsada/explotada: recta fisica
            # anclada al objetivo, +3.5 px/grado (mas
            # tendido = impacto mas abajo). Objetivo: el
            # ROJO, no un segmento cualquiera.
            pendiente_ef = 3.5
            pred_err = (3.5 * (pred_deg - objetivo)
                        * dist / 514.0)
        # objetivo_modelo con la pendiente que de verdad
        # produjo pred_err (antes dividia por beta aunque
        # pred_err viniera del respaldo de signo contrario).
        objetivo_modelo = pred_deg \
            - (pred_err * 514.0 / dist) / pendiente_ef
        objetivo_modelo = max(-64.0, min(-8.0, objetivo_modelo))
        objetivo_ef = objetivo_modelo
        if (objetivo_ef < min_reciente - 0.5
                and ahora_ang - self._angulo_fase_desde > 2.8
                and len(self._angulos_recientes) >= 8):
            # En esta fase el dardo no llega tan arriba (ya se vio
            # una oscilación completa): disparar cerca de su punto
            # más alto y aprender de ahí, sin esperar 45 s.
            objetivo_ef = min_reciente + 0.3
            if getattr(self, "_objetivo_ef_prev", None) != round(objetivo_ef, 1):
                self._objetivo_ef_prev = round(objetivo_ef, 1)
                log("OBJETIVO_ANGULO_NO_ALCANZABLE", objetivo=objetivo,
                    angulo_min_obs=round(min_reciente, 2), fase=fase,
                    objetivo_efectivo=round(objetivo_ef, 2),
                    nota="el dardo no llega al objetivo: disparo cerca "
                         "de su punto más alto y aprendo del vuelo")
        max_reciente = max(v for _, v in self._angulos_recientes)
        if (objetivo_ef > max_reciente + 0.5
                and ahora_ang - self._angulo_fase_desde > 2.8
                and len(self._angulos_recientes) >= 8):
            # diag-4fd8: objetivo -14.56° con el dardo llegando
            # solo a ~-17.6° en partida: esperaba para siempre.
            # Disparar cerca del punto más bajo alcanzado y aprender.
            objetivo_ef = max_reciente - 0.3
            if getattr(self, "_objetivo_ef_prev", None) != round(objetivo_ef, 1):
                self._objetivo_ef_prev = round(objetivo_ef, 1)
                log("OBJETIVO_ANGULO_NO_ALCANZABLE", objetivo=objetivo,
                    angulo_max_obs=round(max_reciente, 2), fase=fase,
                    objetivo_efectivo=round(objetivo_ef, 2),
                    nota="el dardo no baja hasta el objetivo: disparo "
                         "cerca de su punto más bajo y aprendo")
        prev_pred = getattr(self, "_prev_pred_deg_dardos", None)
        self._prev_pred_deg_dardos = pred_deg
        # Disparo por ERROR PREDICHO del modelo cruzando cero, en
        # ambas direcciones (la direccion ya es entrada del
        # modelo). Antes solo subiendo contra un angulo fijo.
        extra = min(2.0, max(0.0, getattr(self, "_tol_extra_dardos", 1.0) - 1.0))
        direccion = ("subiendo" if omega_deg < -10 else
                     "bajando" if omega_deg > 10 else "quieto")
        tol_fire = max(10.0, min(26.0, tol_ef)) * (1.0 + 0.5 * extra)
        sin_clic_s = (ahora_ang - self._sin_clic_desde
                      if getattr(self, "_sin_clic_desde", 0) else 0.0)
        if sin_clic_s > 6.0:
            tol_fire *= 1.8
        prev_err = getattr(self, "_prev_pred_err_dardos", None)
        prev_err_t = getattr(self, "_prev_pred_err_dardos_t", None)
        if prev_err_t is None or ahora_ang - prev_err_t > 0.35:
            # Hueco sin dardo/partida anterior: ese error
            # no cruzo con este entre frames.
            prev_err = None
            prev_err_t = None
        self._prev_pred_err_dardos = pred_err
        self._prev_pred_err_dardos_t = ahora_ang
        # Mejor prediccion vista desde el ultimo tiro: si el
        # cruce perfecto no llega (fps bajo, salto entre frames
        # mayor que la tolerancia), se tira en el mejor momento
        # disponible en vez de esperar oscilaciones enteras.
        mejor = getattr(self, "_mejor_pred_dardos", None)
        if mejor is None or abs(pred_err) < mejor[0]:
            mejor = self._mejor_pred_dardos = (
                abs(pred_err), ahora_ang)
        cruza = (prev_err is not None and prev_err * pred_err <= 0)
        # Anticipado: si entre este frame y el siguiente el error
        # cruza cero, el mejor clic es AHORA (la latencia ya va
        # en pred_err); esperar al frame siguiente es llegar
        # tarde con el error ya pasado de largo.
        pendiente = None
        if prev_err is not None and prev_err_t and ahora_ang > prev_err_t:
            pendiente = (pred_err - prev_err) / (ahora_ang - prev_err_t)
        dt_frame = (min(ahora_ang - prev_err_t, 0.35)
                    if prev_err_t else 1.0 / 30.0)
        cruza_antes = bool(
            pendiente and pred_err * (pred_err + pendiente * dt_frame) <= 0
            and abs(pred_err) <= 90.0 * dist / 514.0)
        fire = bool(direccion != "quieto" and (
            abs(pred_err) <= tol_fire * 0.6
            or (cruza and abs(pred_err) <= tol_fire)
            or (cruza and abs(pred_err) <= abs(prev_err)
                and abs(pred_err) <= 45.0 * dist / 514.0)
            or cruza_antes))
        # Fallback por tiempo SOLO con prediccion razonable:
        # diag-61170143 el fallback por "mejor visto" disparo
        # 9 tiros a -90..-137 px predichos (mejor visto era
        # -90 y el 1.25x lo dejaba pasar): vidas gastadas sin
        # chance de rojo. Si la mejor prediccion de la
        # oscilacion sigue lejos, no se tira: se sigue
        # observando y el objetivo se recalibra con el
        # impacto confirmado siguiente.
        if not fire and direccion != "quieto":
            if sin_clic_s > 4.0 and abs(pred_err) <= max(
                    tol_fire, 45.0 * dist / 514.0):
                fire = True
        if fire:
            self._mejor_pred_dardos = None
        # Objetivo topado al extremo alcanzable: disparar ahi
        # solo si la prediccion no es desastrosa; en el
        # extremo correcto el error predicho es el minimo de
        # la oscilacion y ese tiro si ensena (cola clavada).
        if (not fire and objetivo_ef != objetivo_modelo
                and abs(pred_deg - objetivo_ef) <= 1.2 + extra
                and abs(pred_err) <= 80.0 * dist / 514.0
                and direccion != "quieto"):
            fire = True
        # Cruce del angulo objetivo (predicho con latencia):
        # la mecanica de Jose manda el angulo; si el modelo
        # de error discrepa pero el dardo cruza el objetivo
        # aprendido de impactos confirmados, se tira.
        prev_pred_deg = getattr(self, "_prev_pred_deg_fire", None)
        _prev_pred_t = getattr(
            self, "_prev_pred_deg_fire_t", None)
        if _prev_pred_t is None or (
                ahora_ang - _prev_pred_t > 0.35):
            prev_pred_deg = None
        self._prev_pred_deg_fire = pred_deg
        self._prev_pred_deg_fire_t = ahora_ang
        if (not fire and direccion != "quieto"
                and prev_pred_deg is not None
                and (prev_pred_deg - objetivo_ef)
                * (pred_deg - objetivo_ef) <= 0
                and abs(pred_deg - objetivo_ef) <= 4.0):
            fire = True
        # Jose 2026-12-17: el arranque vale en CUALQUIER
        # segmento; los tiros de partida van al ROJO. En
        # pantalla inicial se tira en cuanto el impacto
        # predicho cae dentro del tablero (segmentos
        # +-215 px escala 514), sin esperar el rojo.
        # Viento/plataforma/Score los calcula el programa
        # (flecha+OCR, mano relativa/velocidad, glifos).
        if (not fire and fase == "inicio"
                and direccion != "quieto"
                and abs(pred_err) <= 175.0 * dist / 514.0):
            fire = True
        # Compuerta dura (diag-61170143, Jose: tiros al ROJO):
        # en partida ningun camino (cruce de objetivo, extremo,
        # fallback) gasta una vida si la prediccion cae fuera
        # de la zona del rojo. Si en esta geometria el rojo es
        # inalcanzable, se declara y se sigue observando hasta
        # que plataforma/viento lo hagan alcanzable; el tiro
        # de calibracion queda pendiente de decision de Jose.
        compuerta_rojo_px = max(18.0, float(red.get("h") or 61) * 0.5) * dist / 514.0
        # Desempeno segun vidas leidas: con 1 vida no se
        # arriesga un tiro mediocre, solo prediccion fina
        # al rojo; con vidas de sobra manda la normal.
        vidas_d = getattr(self, "_darts_vidas_est", None)
        if vidas_d == 1:
            compuerta_rojo_px = min(compuerta_rojo_px, 35.0 * dist / 514.0)
        if (fire and fase != "inicio"
                and abs(pred_err) > compuerta_rojo_px):
            fire = False
            if getattr(self, "_compuerta_log_t", 0) < ahora_ang - 5.0:
                self._compuerta_log_t = ahora_ang
                log("COMPUERTA_ROJO_DARDOS",
                    prediccion_error_px=round(pred_err, 1),
                    compuerta_px=round(compuerta_rojo_px, 1),
                    objetivo_deg=round(objetivo_ef, 2),
                    nota="no se tira: prediccion fuera del rojo, "
                         "no se gasta vida; objetivo inalcanzable "
                         "en esta geometria hasta que cambie "
                         "plataforma/viento")
        # Extremo alcanzable dentro del rango valido del
        # dardo, no un minimo/maximo de deteccion falsa.
        objetivo_ef = max(-64.0, min(20.0, objetivo_ef))
        if fire:
            # El siguiente tiro no cruza contra el error
            # de este disparo.
            self._prev_pred_err_dardos = None
            self._prev_pred_err_dardos_t = None
            self._prev_pred_deg_fire = None
            self._prev_pred_deg_fire_t = None
        bbox = self._inicio_bbox if getattr(self, "_inicio_dardos", False) else None
        det = {"red": True, "arm": True, "angulo_deg": round(angulo_deg, 2),
               "omega_deg_s": round(math.degrees(omega), 2),
               "angulo_objetivo": round(objetivo_ef, 2),
               "angulo_objetivo_real": round(objetivo, 2),
               "angulo_min_obs": round(self._angulo_min_obs, 2),
               "mano": [round(hand[0], 1), round(hand[1], 1)],
               "mano_vy_px_s": round(mano_vy, 1),
               "mano_rel_y": round(hand[1] - red["cy"], 1),
               "rojo_cx": round(red["cx"], 1), "rojo_cy": round(red["cy"], 1),
               "impacto_y": round(red["cy"] + pred_err, 1),
               "impacto_geometrico_y": round(impact, 1),
               "error_px": round(pred_err, 1),
               "prediccion_error_px": round(pred_err, 1),
               "pred_angulo_deg": round(pred_deg, 2),
               "direccion": direccion,
               "latencia_total_ms": round(lat_total_ms, 1),
               "objetivo_modelo_deg": round(objetivo_modelo, 2),
               "modelo_confianza": conf_m,
               "tolerancia": round(tol_ef, 1),
               "dist_px": round(dist, 1),
               "viento_mph": viento_mph,
               "viento_dir": viento_dir,
               "viento_dir_x": getattr(self, "_viento_dir_x",
                                       None),
               "viento_angulo_deg": getattr(
                   self, "_viento_angulo_deg", None),
               "bust_activo": getattr(self,
                                      "_darts_bust_activo",
                                      None),
               "life_activo": getattr(self,
                                      "_darts_life_activo",
                                      None),
               "vidas_est": getattr(self, "_darts_vidas_est",
                                    None),
               "vidas_leidas": getattr(
                   self, "_darts_vidas_est", None),
               "compuerta_rojo_px": round(compuerta_rojo_px, 1),
               "viento_px": round(wind, 1),
               "caida_px": round(drop_ef, 1), "latencia_ms": cfg["latency_ms"],
               "inicio_dardos": bool(getattr(self, "_inicio_dardos", False)),
               "rojo_cache_edad_s": rojo_cache_edad,
               "rojo_fuente": rojo_fuente,
               "deteccion_cruda": det_info,
               "tablero_y": [round(bbox[1]), round(bbox[3])] if bbox else None}
        if not fire:
            det["razon_no_clic"] = "angulo_aun_no_llega_al_objetivo"
        return (f"Dardos: ángulo {angulo_deg:+.1f}° {direccion} "
                f"omega {omega_deg:+.0f}°/s  objetivo modelo "
                f"{objetivo_ef:+.1f}°  error predicho "
                f"{_error_visible(pred_err, 250.0 * dist / 514.0)} "
                f"(confianza {conf_m['nivel']}, {conf_m['tiros']} tiros)",
                fire, det)

    def _step_hoops(self, frame, origin, esc, full, sct, mon):
        t0_fase = time.perf_counter()
        try:
            return self._step_hoops_real(
                frame, origin, esc, full, sct, mon)
        finally:
            self._recop_fase("step_canastas", t0_fase)

    def _step_hoops_real(self, frame, origin, esc, full, sct, mon):
        cfg = self.cfg
        W, H = full
        if frame is not None:  # búsqueda amplia: frame reducido completo
            # near = último sitio VISTO, no el aprendido viejo:
            # con el aro lateral, el near de cfg elegía un
            # blanco falso cerca del sitio anterior.
            plat = detect_platform(
                frame,
                self._last_seen.get("platform")
                or cfg.get("hoops_platform"), origin, esc, full)
            rim = detect_rim(
                frame,
                self._last_seen.get("rim")
                or cfg.get("hoops_rim"), origin, esc, full)
        else:  # ROI: franja vertical de la plataforma + franja del aro
            plat_c, rim_c = self._roi_centers("hoops")
            _by0, _by1 = _banda_contenido_y(W, H)
            f_plat, o_plat = self._grab_roi(sct, mon, plat_c[0] - 300,
                                            _by0, plat_c[0] + 80, _by1)
            plat = detect_platform(f_plat, cfg.get("hoops_platform"), o_plat, 1.0, full)
            # Jose: el aro cambia de lugar y en nivel alto se
            # mueve lado a lado: franja ancha a la derecha, no
            # solo +-230 del sitio aprendido.
            f_rim, o_rim = self._grab_roi(
                sct, mon, min(rim_c[0] - 230, W * 0.42), _by0,
                max(rim_c[0] + 230, W * 0.95), _by1)
            rim = detect_rim(
                f_rim,
                (self._last_seen.get("rim")
                 or cfg.get("hoops_rim")), o_rim, 1.0, full)
        ahora_h = time.time()
        salto = None
        for nombre, det_ in (("plataforma", plat), ("aro", rim)):
            if det_ is None:
                continue
            clave = "_ultima_" + nombre
            previa = getattr(self, clave, None)
            if previa and ahora_h - previa[0] <= 0.5:
                dt_ = max(ahora_h - previa[0], 0.01)
                dy_salto = det_["cy"] - previa[2]
                dx_salto = det_["cx"] - previa[1]
                if (abs(dy_salto) > max(60.0, 320.0 * dt_)
                        or abs(dx_salto) > max(80.0 * W / 960.0,
                                               450.0 * dt_)):
                    salto = {"pieza": nombre,
                             "desde": [round(previa[1]),
                                       round(previa[2])],
                             "hasta": [round(det_["cx"]),
                                       round(det_["cy"])],
                             "dt_s": round(dt_, 3)}
                    if nombre == "plataforma":
                        plat = None
                    else:
                        # Jose: el aro CAMBIA DE LUGAR (tras
                        # encestar / nivel alto). Antes el salto
                        # se descartaba sin actualizar la
                        # referencia y el aro nuevo se rechazaba
                        # para siempre. Ahora: este frame no se
                        # dispara, se adopta el sitio nuevo y se
                        # reinicia su velocidad lateral.
                        rim = None
                        setattr(self, clave,
                                (ahora_h, det_["cx"], det_["cy"]))
                        self._last_seen["rim"] = [det_["cx"],
                                                  det_["cy"]]
                        self._prev_pred_err_hoops = None
                        for _modo_vel in ("hoops_aro_x",
                                          "hoops_aro_y"):
                            (getattr(self, "_prev_por_modo", {})
                             or {}).pop(_modo_vel, None)
                        log("ARO_CAMBIO_LUGAR",
                            desde=salto["desde"],
                            hasta=salto["hasta"],
                            nota="el aro cambio de lugar: adopto "
                                 "el sitio nuevo, este frame no "
                                 "disparo y sigo su movimiento "
                                 "lateral desde ahi")
                        self._recop_registrar(
                            "hoops_aro_cambio_lugar", salto)
                        salto = None
                    continue
            setattr(self, clave,
                    (ahora_h, det_["cx"], det_["cy"]))
        if salto:
            log("HOOPS_DETECCION_SALTO_IMPOSIBLE", **salto,
                nota="caja detectada lejos de la pieza real "
                     "(abajo de la plataforma en diag-63da): "
                     "se descarta este frame, no se dispara "
                     "con dif falsa")
            self._recop_registrar(
                "hoops_deteccion_salto_imposible", salto)
        if plat is not None:
            self._last_seen["platform"] = [plat["cx"], plat["cy"]]
        if rim is not None:
            self._last_seen["rim"] = [rim["cx"], rim["cy"]]
        if plat is None or rim is None:
            return (f"Canastas: plataforma={'sí' if plat else 'NO'} aro={'sí' if rim else 'NO'}. "
                    "Re-busco solo.", False,
                    {"platform": plat is not None, "rim": rim is not None,
                     "salto_imposible": salto,
                     "razon_no_clic": ("deteccion_salto_imposible"
                                       if salto else
                                       "sin_deteccion")})
        dy = plat["y"] - rim["y"]
        vel = self._velocity(dy, "hoops")
        # Aro lateral (Jose): velocidad x/y del aro y de la
        # plataforma por separado; la dy ya trae el relativo
        # vertical, falta el lateral para la llegada.
        aro_vx = self._velocity(rim["cx"], "hoops_aro_x")
        aro_vy = self._velocity(rim["cy"], "hoops_aro_y")
        plat_vx = self._velocity(plat["cx"], "hoops_plat_x")
        # Escala del juego desde el aro (red ~70 px a 960):
        # objetivo/modelo/tolerancias en px escala 960, así
        # cambiar la resolución no contamina el aprendizaje.
        escala_h = max(0.4, min(2.5, rim["w"] / 70.0))
        lat_h = self._latencia_total_ms() / 1000.0
        pred = dy + vel * lat_h
        distancia_h = rim["cx"] - plat["cx"]
        objetivo_h = self._objetivo_hoops(
            distancia_h / escala_h)
        beta_h, conf_h = self._hoops_modelo()
        # Distancia a la LLEGADA del balon: el aro sigue
        # moviendose de lado durante el vuelo.
        distancia_pred_h = distancia_h + aro_vx * \
            HOOPS_TIEMPO_VUELO_S
        pred_err_h = _hoops_modelo_predecir(
            beta_h, pred, vel,
            distancia_x_aro=distancia_pred_h,
            escala=escala_h, aro_vx_px_s=aro_vx)
        err = pred / escala_h - objetivo_h
        tol_h = min(float(cfg.get("hoops_tol", 8) or 8), 8.0)
        tol_err_h = max(14.0, tol_h * 2.5) * escala_h
        # Vidas de pantalla en canastas (corazones Lives
        # Left): lectura barata como mucho cada 0,5 s sobre
        # el ultimo frame amplio; sin leer queda None.
        if ahora_h - getattr(self, "_hoops_vidas_t", 0) > 0.5:
            self._hoops_vidas_t = ahora_h
            # Frame viejo no manda: en ROI _last_full puede
            # ser de otra pantalla; sin frame fresco (<2 s)
            # las vidas quedan sin leer, no heredadas.
            _frame_vidas = getattr(self, "_last_full", None)
            _frame_vidas_t = getattr(self, "_last_full_t", None)
            if _frame_vidas_t is not None \
                    and ahora_h - _frame_vidas_t > 2.0:
                _frame_vidas = None
            try:
                _vv = _contar_vidas(_frame_vidas)
            except Exception:
                _vv = None
            if _vv is not None:
                self._hoops_vidas = _vv
                self._hoops_vidas_leidas_t = ahora_h
                self.cfg["hoops_vidas"] = _vv
            elif ahora_h - getattr(
                    self, "_hoops_vidas_leidas_t", 0) > 3.0:
                self._hoops_vidas = None  # lectura vencida
        vidas_h = getattr(self, "_hoops_vidas", None)
        if vidas_h == 1:
            # Ultima vida: solo tiro fino, no arriesgar.
            tol_err_h *= 0.6
        prev_err_h = getattr(self, "_prev_pred_err_hoops", None)
        self._prev_pred_err_hoops = pred_err_h
        cruza_h = (prev_err_h is not None
                   and prev_err_h * pred_err_h <= 0
                   and abs(prev_err_h) <= 100 * escala_h
                   and abs(pred_err_h) <= 100 * escala_h)
        fire = bool(abs(pred_err_h) <= tol_err_h * 0.6
                    or (cruza_h and abs(pred_err_h) <= tol_err_h)
                    or (cruza_h and abs(pred_err_h) <= abs(prev_err_h)
                        and abs(pred_err_h) <= 40.0 * escala_h))
        # diag-0341: con la plataforma bajando rápido (+178 y
        # +259 px/s) los dos tiros quedaron cortos por ~80 px y
        # el aprendizaje se fue al tope -30; los que entraron
        # iban a -98 y -62 px/s. La velocidad al disparar manda
        # tanto como la dy: no disparar con la plataforma muy
        # rápida. Si el objetivo solo se cruza rápido y pasan
        # 8 s sin tirar, se relaja la compuerta (y ese tiro no
        # enseña: ver _resultado_auto).
        vel_max = 140.0 * escala_h
        # Con modelo entrenado la velocidad ya esta en la
        # prediccion: se puede tirar mas rapido sin adivinar.
        if conf_h["tiros"] >= 8 and (conf_h["error_tipico_px"] or 99) <= 35:
            vel_max = 220.0 * escala_h
        if (getattr(self, "last_click", 0)
                and time.time() - self.last_click > 8.0
                and (conf_h["error_tipico_px"] or 99) <= 35):
            vel_max = 280.0 * escala_h
        if fire and abs(vel) > vel_max:
            fire = False
        anticipado_h = False
        if not fire and prev_err_h is not None:
            pendiente_h = pred_err_h - prev_err_h
            # diag-fedee: disparaba a pred -59/+53/+54 solo
            # porque el error venía bajando. Anticipado solo si
            # el SIGUIENTE frame ya cruza cero o entra en
            # tolerancia, como en dardos.
            if (pendiente_h and pred_err_h * pendiente_h < 0
                    and abs(pred_err_h) <= 60.0 * escala_h
                    and (pred_err_h * (pred_err_h + pendiente_h) <= 0
                         or abs(pred_err_h + pendiente_h)
                         <= tol_err_h * 0.6)
                    and abs(vel) <= vel_max):
                fire = True
                anticipado_h = True
        sin_tirar_h = (time.time() - self.last_click
                       if getattr(self, "last_click", 0) else 0.0)
        if (not fire and sin_tirar_h > 6.0
                and abs(pred_err_h) <= 28.0 * escala_h
                and abs(vel) <= vel_max * 1.4):
            fire = True
            anticipado_h = True
        det = {"platform": True, "rim": True,
               "plataforma": [plat["x"], plat["y"], plat["w"], plat["h"]],
               "aro": [rim["x"], rim["y"], rim["w"], rim["h"]],
               "diferencia": round(dy, 1), "velocidad_px_s": round(vel, 1),
               "distancia_x_aro": round(rim["cx"] - plat["cx"], 1),
               "distancia_x_aro_predicha": round(
                   distancia_pred_h, 1),
               "aro_cx": round(rim["cx"], 1),
               "aro_vx_px_s": round(aro_vx, 1),
               "aro_vy_px_s": round(aro_vy, 1),
               "plataforma_vx_px_s": round(plat_vx, 1),
               "aro_movimiento_lateral": bool(
                   abs(aro_vx) > 15.0 * escala_h),
               "tiempo_vuelo_estimado_s": HOOPS_TIEMPO_VUELO_S,
               "plataforma_cy": round(plat["cy"], 1),
               "aro_cy": round(rim["cy"], 1),
               "prediccion": round(pred, 1),
               "prediccion_norm": round(pred / escala_h, 1),
               "escala_juego": round(escala_h, 3),
               "objetivo": objetivo_h,
               "error_px": round(pred_err_h, 1),
               "prediccion_error_px": round(pred_err_h, 1),
               "error_dy_px": round(err, 1),
               "vidas_leidas": vidas_h,
               "modelo_confianza": conf_h,
               "latencia_total_ms": round(lat_h * 1000.0, 1),
               "tolerancia": tol_h,
               "tiro_anticipado": anticipado_h,
               "sin_tirar_s": round(sin_tirar_h, 1),
               "objetivo_rango_aciertos":
                   self._hoops_aciertos_rango(
                       distancia_h / escala_h),
               "latencia_ms": cfg["latency_ms"]}
        if not fire:
            det["razon_no_clic"] = (
                "plataforma_muy_rapida"
                if abs(pred_err_h) <= tol_err_h and abs(vel) > vel_max
                else "error_fuera_de_tolerancia")
        det["vel_max_disparo"] = vel_max
        return (f"Canastas: diferencia {dy:+.0f}px vel {vel:+.0f}px/s "
                f"aro vx {aro_vx:+.0f}px/s "
                f"objetivo {objetivo_h:+.0f}  error predicho "
                f"{_error_visible(pred_err_h, 200.0 * escala_h)} "
                f"(confianza {conf_h['nivel']}, "
                f"{conf_h['tiros']} tiros)", fire, det)

if __name__ == "__main__":
    def _hook(tipo, valor, tb):
        log("ERROR_NO_CAPTURADO", tipo=tipo.__name__, error=str(valor))
        with _log_lock:
            _log_fh.write("".join(traceback.format_exception(tipo, valor, tb)))
    sys.excepthook = _hook
    threading.excepthook = lambda a: _hook(a.exc_type, a.exc_value, a.exc_traceback)
    if not _instancia_unica():
        print("IdleOn minijuegos ya está abierto en otra ventana; "
              "uso esa instancia y no abro otra.")
        try:
            _r = tk.Tk(); _r.withdraw()
            messagebox.showinfo("IdleOn minijuegos",
                                "Ya está abierto en otra ventana.")
            _r.destroy()
        except Exception:
            pass
        raise SystemExit(0)
    root = tk.Tk()
    App(root)
    root.mainloop()
