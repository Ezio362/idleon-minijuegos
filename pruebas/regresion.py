#!/usr/bin/env python3
"""Pruebas aisladas de IdleOn minijuegos para Natalia. Python 3.10 o posterior.

Usar con idleon_minijuegos.py, desarrollo.py y plantillas/ de la misma revisión.
Requiere NumPy y OpenCV (opencv-python-headless) de la app.
Las pruebas 1 a 5 corresponden a la revisión previa adaptada a la marca clicable.
Los casos siguientes prueban las rutas visuales, las barras, F9, el reintento,
ambos juegos, la lectura y la actualización en una carpeta temporal.
La salida REVISAR señala que el caso difiere del criterio propuesto.
Los casos se superponen y no equivalen a una cantidad de fallas independientes.
No se descargan archivos ni se modifica el código de la aplicación.
Desde el repositorio local de confianza, ejecutar
    python pruebas/regresion.py programa/idleon_minijuegos.py

Para comparar el orden de procesamiento de XP y recursos en Linux o macOS
    PYTHONHASHSEED=0 python pruebas/regresion.py programa/idleon_minijuegos.py
    PYTHONHASHSEED=2 python pruebas/regresion.py programa/idleon_minijuegos.py

La referencia anterior corresponde al commit 650dedf15f95501339158e6f85b8b6b76eb46973.
Se ejecutan funciones del código elegido. Usa únicamente una copia de confianza.
El aislamiento de funciones para pruebas no es un entorno de seguridad.
El programa de pruebas simula reloj, entrada, capturas y lectura visual.
No arranca IdleOn ni usa red, controles del escritorio o calibraciones del usuario.
Conserva del original el cálculo de perfiles, avisos, estadísticas y acciones
por ciclo. Se omite la calibración automática para aislar la contabilidad.
Si cambian los nombres de las funciones hay que adaptar el banco de pruebas.

El código de salida 1 indica que al menos una comprobación sigue fallando.
Un error de ejecución se distingue de un resultado funcional incorrecto.
"""
import argparse
import builtins
import ast
import datetime
import hashlib
import os
import re
import math
import numpy as np
import cv2
import threading
import tempfile
from pathlib import Path
from types import SimpleNamespace

RELOJ = SimpleNamespace(t=1000.0)
RELOJ.time = RELOJ.perf_counter = lambda: RELOJ.t
ORO, ROBLE = "GOLD ORE", "OAK LOG"
A, B = 3.0, 11.0  # Huellas artificiales de dos lugares distinguibles.

FUNCIONES = set("""
    _mineria_rafaga_sin_duplicados _motivo_zona_prohibida_mineria
    _mineria_cal_elegir _tasas_mineria _normalizar_tipo_ore
    _normalizar_tipo_recurso _familia_recurso _confianza_perfil
    _descriptor_drop _distancia_descriptor _evaluar_estrategias_produccion
    _frecuencia_recogida_s _distancia_huella _contexto_clave
    _parsear_avisos_texto _delta_avisos _banda_contenido_y
    _indicadores_minar_talar _indicadores_juego _contexto_tiro _mae
    _wilson_inf _media_geom _indicador _tendencia_indicador
""".split())

METODOS = set("""
    _stats_mineria_nuevas _asegurar_mineria _perfiles_minar_talar
    _perfil_actual _perfil_sumar _contexto_cambiar _contexto_actualizar
    _estrategia_sumar _aprender_apariencia_drop _mineria_sesiones_contexto
    _mineria_cal_cfg _mineria_intervalo_manual _mineria_ajustar_velocidad
    _mineria_intervalo_base _terminar_mineria _paso_mineria
    _aplicar_avisos _aplicar_avisos_locked _actualizar_avisos
    _recoger_ores_antes_minijuego _drop_descarte _drops_temporales
""".split())


def omitir(*args, **kwargs):
    pass


def importar_simulado(nombre, *args):
    if nombre in ("time", "re") or nombre.startswith("numpy."):
        return builtins.__import__(nombre, *args)
    if nombre in ("pynput.mouse", "pynput.keyboard"):
        return entrada_simulada
    raise ImportError("Banco aislado. Módulo bloqueado " + nombre)


def cargar(ruta):
    texto = ruta.read_text(encoding="utf-8-sig")
    arbol = ast.parse(texto)
    seleccion = []
    import sys
    sys.path.insert(0,str(ruta.resolve().parent))
    import entrada,produccion,recogida,rendimiento,entregas,ensenanza
    entorno = {
        "entrada":entrada,"ensenanza":ensenanza,"produccion":produccion,"recogida":recogida,"rendimiento":rendimiento,"entregas":entregas,
        "__builtins__": {**vars(builtins), "__import__": importar_simulado},
        "time": RELOJ, "np": np, "cv2": cv2, "math": math, "os": SimpleNamespace(name="posix"),
        "re": re, "datetime": datetime, "_estado_lock": threading.RLock(),
        "log": omitir, "log_error": omitir,
        "_huella_escena": lambda imagen: [imagen.lugar] * 432,
    }
    for nodo in arbol.body:
        if isinstance(nodo, ast.Assign) and isinstance(nodo.targets[0], ast.Name):
            nombre = nodo.targets[0].id
            if nombre.startswith(("MINERIA_", "MINAR_TALAR_", "MINERAL_")) or nombre in (
                "INDICADORES_FORMULA","HOOPS_ERROR_MAX_PX", "_ERRORES_MEDIDOS", "_CONFIRMACIONES","ACTIVIDADES_RECOLECCION", "_RECURSO_SUFIJOS", "PROGRAMA_VERSION"
            ):
                entorno[nombre] = ast.literal_eval(nodo.value)
        if isinstance(nodo, ast.FunctionDef) and nodo.name in FUNCIONES:
            seleccion.append(nodo)
        if isinstance(nodo, ast.ClassDef) and nodo.name == "App":
            seleccion.extend(
                m for m in nodo.body
                if isinstance(m, ast.FunctionDef) and m.name in METODOS
            )
    modulo = ast.Module(body=seleccion, type_ignores=[])
    exec(compile(modulo, str(ruta), "exec"), entorno)
    print("Versión", entorno["PROGRAMA_VERSION"])
    print("SHA256 del texto con saltos LF", hashlib.sha256(texto.encode()).hexdigest())
    print("PYTHONHASHSEED", os.environ.get("PYTHONHASHSEED", "aleatoria"))

    class Simulador:
        def __init__(self):
            RELOJ.t = 1000.0
            self.cfg = {}
            self.running=True
            self.estado = "cooldown"
            self._stats_mineria = self._stats_mineria_nuevas()
            self._asegurar_mineria()

        _enviando = lambda self: False
        _persistir = _marcar_aprendizaje = _set_status = omitir
        _activar_ventana_juego = _asegurar_cd = _soltar_ctrl = omitir
        _releer_banner_programado = _recop_fase = _queue_annotated = omitir
        _recop_serie = _mineria_observar_respuesta = _actualizar_xp = omitir
        _auto_diag = omitir

        def _mineria_cerrar_inventario(self, frame, ahora):
            self._mineria_inv_abierto=False  # La escena simulada no tiene paneles.

        def _mineria_necesita_calibracion(self):
            return False

        def _mineria_mouse_movido(self):
            return False

        def _debe_minar(self, *args):
            return True

        def _es_prueba(self):
            return True

        def _presionar_ctrl_derecho(self, t):
            self._ctrl_pulsaciones += 1
            return True

        def _hacer(self):
            return {"minar": True, "darts": False, "hoops": False}

        def _actividades_permitidas(self):
            return []

        def _detectar_minerales(self, imagen):
            return imagen.objetos

        def _zona_avisos_rect(self, imagen):
            return (0, 0, 1, 1)

        def _leer_avisos(self, imagen):
            return entorno["_parsear_avisos_texto"](imagen.aviso), [], []

        def paso(self, t, lugar=None, aviso="", objetos=None):
            RELOJ.t = 1000.0 + t
            imagen = None if lugar is None else SimpleNamespace(
                lugar=lugar, aviso=aviso, objetos=objetos or [], shape=(600, 960, 3)
            )
            self._paso_mineria(imagen, RELOJ.t)

        def cerrar(self, t):
            RELOJ.t = 1000.0 + t
            self._terminar_mineria("fin de la simulación")

        def perfil(self, recurso):
            encontrados = [p for p in self._perfiles_minar_talar().values()
                           if p["recurso"] == recurso]
            if len(encontrados) != 1:
                raise RuntimeError(f"Se esperó un perfil de {recurso}, hay {len(encontrados)}")
            return encontrados[0]

    for nombre in METODOS:
        if nombre in entorno:
            setattr(Simulador, nombre, entorno[nombre])
    return Simulador, entorno


def transicion(clase, aviso_tardio=False):
    s = clase()
    # Ticks de Ctrl cada medio segundo. Hay un escaneo extra en t=61.3.
    for i in range(120):
        s.paso(i / 2, A, "+2 GOLD ORE" if i == 2 else "")
    primer_aviso = "" if aviso_tardio else "+3 OAK LOGS"
    s.paso(60, B, primer_aviso)
    s.paso(60.5)
    s.paso(61)
    s.paso(61.3, B, primer_aviso)  # Sigue visible el mismo aviso.
    s.paso(61.5)
    for i in range(124, 180):
        aviso = "+1 OAK LOG" if i == 140 else ""
        if aviso_tardio and i in (126, 127):
            aviso = "+3 OAK LOGS"
        s.paso(i / 2, B, aviso)
    s.cerrar(90)
    return s


def intervalos(clase):
    s = clase()
    for t in (0, 1, 2, 60, 120, 180, 240):
        s.paso(t, A, "+10 GOLD ORE" if t == 1 else "")
    RELOJ.t = 1300.0
    s._mineria_ajustar_velocidad(1)  # En t=300 baja de 0.50 s a 0.45 s.
    for t in (301, 305, 350, 400, 460, 520, 580):
        s.paso(t, A, "+15 GOLD ORE" if t == 301 else "")
    s.cerrar(600)
    return s.perfil(ORO)["estrategias"]


def velocidades(clase):
    s = clase()
    s.paso(0, A)
    s.paso(2, A, "+2 GOLD ORE")
    s.paso(4, A)
    for _ in range(4):
        s._mineria_ajustar_velocidad(1)
    s.paso(10, B)
    s.paso(12, B)
    s.paso(14, B, "+2 OAK LOGS")
    s.paso(16, B)
    s._mineria_ajustar_velocidad(-1)
    print("Ajustes manuales guardados", s.cfg.get("minar_talar_manual_s"))
    for t, lugar, aviso in ((20, A, "+1 GOLD ORE"), (30, B, "+1 OAK LOG")):
        s.paso(t, lugar)
        s.paso(t + 2, lugar, aviso)
        s.paso(t + 4, lugar)
        yield s._recurso_actual, s._mineria_intervalo_base(), s._ctrl_intervalo


def experiencia(clase):
    s = clase()
    s.paso(0, A)
    s.paso(1, A, "+2 GOLD ORE")
    s.paso(3, A)
    s.paso(5, A, "+6 EXP")
    s.paso(10, A)
    s.paso(60, B, "+3 OAK LOGS\n+30 EXP")
    s.paso(61.3, B, "+3 OAK LOGS\n+30 EXP")
    s.paso(63, B)
    s.paso(70, B, "+1 OAK LOG")
    s.paso(73, B)
    s.cerrar(90)
    return s


def recogida_pendiente(clase):
    s = clase()
    s.paso(0, A)
    s.paso(2, A, "+1 GOLD ORE")
    s.paso(4, A)
    s.paso(10, B)
    s.paso(12, B)
    s.paso(14, B, "+1 OAK LOG")
    s.paso(16, B)
    tronco = {
        "x": 350, "y": 260, "confianza": 0.95, "fuente": "temporal_nuevo", "clicable": True,
        "tipo": "log", "descriptor": [0.1, 0.3, 0.4, 0.25, 0.4, 0.78],
    }
    s.paso(20, B, objetos=[tronco])
    if not s._mineria_pendiente:
        raise RuntimeError("No se generó un clic simulado pendiente")
    s.paso(22, A)  # Se cambió de lugar antes de confirmar el clic.
    return s.perfil(ORO)


def revisar(ruta):
    clase, entorno = cargar(ruta)
    fallos = []

    def comprobar(titulo, valor, esperado):
        correcto = valor == esperado
        print("OK" if correcto else "REVISAR", titulo, "| obtenido", valor,
              "| esperado", esperado)
        if not correcto:
            fallos.append(titulo)

    print("\n1. Cambio de oro a roble sin pausa")
    s = transicion(clase)
    a, b = s.perfil(ORO), s.perfil(ROBLE)
    comprobar("Total de la sesión", s._stats_mineria["ores_avisos_por_tipo"],
              {ORO: 2, ROBLE: 4})
    comprobar("Por actividad",
              {k: f["recursos"] for k, f in s._stats_mineria["por_familia"].items()},
              {"minar": 2, "talar": 4})
    comprobar("Distribución por perfil", (a["recursos_por_tipo"], b["recursos_por_tipo"]),
              ({ORO: 2}, {ROBLE: 4}))
    segundos = (a["tiempo_s"], b["tiempo_s"])
    pulsaciones = (a["pulsaciones"], b["pulsaciones"])
    print("Segundos y pulsaciones en orden oro, roble", segundos, pulsaciones)
    comprobar("Ambos tramos presentes sin perder ni duplicar tiempo y pulsaciones",
              min(segundos) > 0 and min(pulsaciones) > 0
              and round(sum(segundos), 1) == 90 and sum(pulsaciones) == 180, True)
    print("Distribución nominal 60/30 s y 120/60 pulsaciones. El segundo escaneo es en t=61.3.")
    comprobar("Herramientas inferidas al identificar el recurso",
              (a["herramienta_inferida"], b["herramienta_inferida"]), ("pico", "hacha"))
    comprobar("Tiempo de estrategias igual al de su perfil sin calibración",
              tuple(round(sum(e["tiempo_s"] for e in p["estrategias"].values()), 1)
                    for p in (a, b)), segundos)

    control = transicion(clase, aviso_tardio=True)
    comprobar("Control con el aviso después de confirmar la zona",
              tuple(control.perfil(k)["recursos_por_tipo"] for k in (ORO, ROBLE)),
              ({ORO: 2}, {ROBLE: 4}))

    print("\n2. Dos velocidades, un solo lugar")
    est = intervalos(clase)
    comprobar("Segundos por intervalo", {float(k): v["tiempo_s"] for k, v in est.items()},
              {0.50: 300, 0.45: 300})
    evaluacion = entorno["_evaluar_estrategias_produccion"](est, 0.45)
    comprobar("Intervalos con muestra suficiente", len(evaluacion["filas"]), 2)

    for tiempo, diferencia, quiere in ((299, 16, None), (300, 15, None), (300, 16, 0.40)):
        datos = {"0.30": {"tiempo_s": tiempo, "recursos": 100},
                 "0.40": {"tiempo_s": tiempo, "recursos": 100 + diferencia}}
        salida = entorno["_evaluar_estrategias_produccion"](datos, 0.30)
        comprobar(f"Control de recomendación con {tiempo} s y +{diferencia} %",
                  salida["recomendado"], quiere)

    print("\n3. Volver a lugares conocidos con ajustes manuales")
    for recurso, mostrado, activo in velocidades(clase):
        comprobar("Intervalo configurado y activo para " + str(recurso),
                  (mostrado, activo), (0.30, 0.30) if recurso == ORO else (0.55, 0.55))

    print("\n4. Avisos simultáneos de recurso y experiencia")
    s = experiencia(clase)
    comprobar("XP por perfil", (s.perfil(ORO)["xp_total"], s.perfil(ROBLE)["xp_total"]),
              (6, 30))
    comprobar("XP por actividad",
              {k: f["xp"] for k, f in s._stats_mineria["por_familia"].items()},
              {"minar": 6, "talar": 30})

    print("\n5. Recogida sin verificar al cambiar de zona")
    a = recogida_pendiente(clase)
    comprobar("Troncos y apariencias ajenas atribuidos al oro",
              (a["drops_recogidos"], len(a["apariencias"])), (0, 0))
    adicionales(ruta, comprobar)
    controles(ruta, comprobar)
    envio(ruta, comprobar)
    juegos(ruta, comprobar)
    avisos_visuales(ruta, comprobar)
    actualizador(ruta, comprobar)
    print("\nComprobaciones pendientes", len(fallos))
    return int(bool(fallos))



def adicionales(ruta, comprobar):
    print("\n6. Detector y clics de prueba. Sin ratón ni teclado reales")
    print("NumPy", np.__version__, "OpenCV", cv2.__version__)
    METODOS.add("_detectar_minerales")
    FUNCIONES.add("_huella_escena")
    Visor, env = cargar(ruta)
    RELOJ.sleep = omitir

    def pantalla(num=0, color=(120, 85, 55), offset=0):
        # Las figuras son parte del decorado por construcción. No hay botín.
        fondo = np.full((600, 960, 3), (82, 93, 110), dtype=np.uint8)
        # Textura determinista para estimar el desplazamiento entre capturas.
        fondo[:180, :, :] = np.random.default_rng(71).integers(
            55, 150, size=(180, 960, 3), dtype=np.uint8)
        for i in range(num):
            x, y = 220 + i * 85 + offset, 320
            fondo[y:y+18, x:x+32, :] = 15
            fondo[y+1:y+17, x+1:x+31, :] = color
        return fondo

    def visor():
        s = Visor()
        s._mineria_tpl_ultimo = float("inf")
        s._plantilla_mineral = lambda tipo: None
        s._buscar_plantilla = lambda *a: None
        s._leer_avisos = lambda *a: ([], [], [])
        s._recurso_actual = ROBLE
        s._es_prueba = lambda: False  # Activa la rama de emisión. _click es local.
        s.clics = []
        def registrar(pos, **kw):
            s.clics.append((RELOJ.t, pos))
            return pos, pos
        s._click = registrar
        def paso(t, frame):
            RELOJ.t = t + 1000
            s._paso_mineria(frame, RELOJ.t)
        s.mirar = paso
        return s

    marron, claro, limpio = pantalla(3), pantalla(3, (207, 209, 210)), pantalla()
    s = visor()
    for t in range(0, 11, 2):
        s.mirar(t, marron)
    comprobar("Fondo marrón permanente, clics", len(s.clics), 0)
    s = visor()
    s.mirar(0, claro)
    print("Clics simulados con contornos claros", s.clics)
    comprobar("Decorado claro estático en tala, clics en primer escaneo", len(s.clics), 0)
    for modo in ("darts", "hoops"):
        s = visor()
        s._mineria_recogida_pausa_hasta = RELOJ.t + 60
        s._recoger_ores_antes_minijuego(claro, modo)
        print("Antes de", modo, s.clics)
        comprobar("Clics en pausa de recogida antes de " + modo, len(s.clics), 0)
    s = visor()
    for i, imagen in enumerate((limpio, limpio, marron, marron)):
        s.mirar(i * 2, imagen)
    comprobar("No actuar en los dos primeros escaneos del cambio marrón", len(s.clics), 0)
    s.mirar(8, marron)
    print("Clics al tercer escaneo", s.clics)
    comprobar("Cambio decorativo persistente sin corroboración de recurso, clics", len(s.clics), 0)
    s.mirar(10, limpio)
    perfil = s._perfil_actual() or {}
    print("Recogida", perfil.get("recogida"), "apariencias", perfil.get("apariencias"))
    comprobar("Sin aviso de botín, no aprender del decorado que desaparece",
              (s._mineria_recogidos, len(perfil.get("apariencias") or [])), (0, 0))

    print("\n7. Indicadores y muestras")
    p = {"recurso": ROBLE, "familia": "talar", "apariencias": [
        {"fuente":"contorno","n":20, "verificada_v54":False}],
        "cal": {"elegido":0.5, "tabla":{str(i):{"impactos_s":1} for i in range(6)}},
        "zonas_aparicion": {str(i):1 for i in range(6)},
        "estrategias": {"0.5":{"tiempo_s":300}, "0.4":{"tiempo_s":300}},
        "recogida": {"verificados": 10, "clics": 10}, "drops_recogidos":10}
    idx = env["_indicadores_minar_talar"](p)
    print("Aprendizaje con apariencias en cuarentena", idx["aprendizaje"]["valor"])
    comprobar("Muestras registradas como verificadas de las antiguas",
              idx["aprendizaje"]["entradas"]["apariencias_verificadas_n"], 0)
    print("Precisión con 0 o 3 visibles de 10/10",
          idx["precision"]["valor"], env["_indicadores_minar_talar"](p, 3)["precision"]["valor"])
    for modo in ("darts","hoops"):
        juego = env["_indicadores_juego"]
        comprobar("Sin tiros, precisión en gris de "+modo, juego(modo,[])["precision"]["valor"], None)
        hist = [{"resultado":"acierto","segmento":"rojo","confirmacion":"score",
                 "prediccion_error_px":0, "error_norm":10 if i < 20 else 0}
                for i in range(60)]
        res = juego(modo,hist)
        print(modo,"40/40, error 0, precisión",res["precision"]["valor"],
              "aprendizaje",res["aprendizaje"]["valor"],res["aprendizaje"]["que_impide_mejorar"])
        comprobar("El error reciente cero se interpreta como dato válido en "+modo,
                  res["aprendizaje"]["componentes"].get("estabilidad") is not None, True)
        res = juego(modo,hist[:30])
        print(modo, "primeros 20 con error de 10 y últimos 10 con error 0",
              res["aprendizaje"]["entradas"])
        comprobar("Comparar ventanas disjuntas de 20 y 10 en "+modo,
                  res["aprendizaje"]["entradas"]["mae_reciente"], 0.0)


def controles(ruta, comprobar):
    print("\n8. Parada de emergencia con controlador virtual")
    global entrada_simulada
    METODOS.update({"_click", "stop", "_presionar_ctrl_derecho"})
    clase, env = cargar(ruta)
    env["_zona_icono_chat"] = lambda *a: False
    s = clase()
    s.running = True
    s._active_since = None
    s._teclado = None
    s._ventana_enfocada = lambda: True
    s._es_prueba = s._enviando = lambda: False
    s._clic_en_icono_chat = lambda *a: False
    s._a_pantalla = lambda x,y: (x, y)
    s._soltar_mouse = s._clic_bloqueado = s._diag_periodico_si_toca = omitir
    s._modo_actual = s._summary = omitir
    s._dev_cfg = lambda: s.cfg.setdefault("desarrollo", {})
    s._set_estado = lambda estado, *a: setattr(s, "estado", estado)
    eventos = []
    def presionar(tecla):
        eventos.append((tecla, s.running, s.estado))
    mando = SimpleNamespace(position=(100, 100), press=presionar, release=omitir)
    entrada_simulada = SimpleNamespace(Controller=lambda: mando,
        Button=SimpleNamespace(left="izquierda"),Key=SimpleNamespace(ctrl_r="Ctrl"))
    def detener(t):
        if t == 0.12 and s.running:
            s.stop("F9")
    RELOJ.sleep = detener
    s._click((236,329),espera_mouse=0.12)
    comprobar("F9 procesado durante la espera previa a pulsar", (s.running, s.estado), (False,"pausa"))
    comprobar("Pulsaciones nuevas tras detener durante el movimiento",list(eventos),[])
    eventos.clear()
    s._click((236,329),espera_mouse=0.12)
    comprobar("Control con pausa previa al inicio de _click", list(eventos), [])
    s._presionar_ctrl_derecho(RELOJ.t)
    comprobar("Protección en la última función de Ctrl si se la llama en pausa",list(eventos),[])
    RELOJ.sleep = omitir


def envio(ruta, comprobar):
    print("\n9. Criterios de diagnóstico y reintento con transporte simulado")
    # Ejecutar solo las funciones de cálculo del archivo hermano, sin red.
    fuente = ruta.with_name("desarrollo.py")
    dev = {}
    nodos = []
    for nodo in ast.parse(fuente.read_text(encoding="utf-8-sig")).body:
        if isinstance(nodo, ast.Assign) and isinstance(nodo.targets[0], ast.Name):
            nombre = nodo.targets[0].id
            if nombre.startswith("META_") or nombre in (
                    "RECOPILACION_POR_ACTIVIDAD_S", "ACTIVIDADES_RECOPILACION"):
                dev[nombre] = ast.literal_eval(nodo.value)
        if isinstance(nodo, ast.FunctionDef) and nodo.name in (
                "datos_suficientes", "modulo_completo", "faltan_recopilacion"):
            nodos.append(nodo)
    exec(compile(ast.Module(body=nodos, type_ignores=[]),str(fuente),"exec"),dev)
    criterio = dev["datos_suficientes"]
    def progreso(n=40, p=4):
        return {"hoops":{"confirmados":n,"partidas":p},
                "darts":{"confirmados":40, "partidas":4}}
    for tiros, partidas, seg, esperado in (
            (39,4,180,False),(40,3,180,False),(40,4,179,False),(40,4,180,True)):
        r = criterio(0,500,tiempos_actividad={"mineria":seg},progreso=progreso(tiros,partidas))
        comprobar(f"Envío normal con {tiros} tiros, {partidas} partidas y {seg} s",r[0],esperado)
    METODOS.update({"_dev_paso", "_dev_enviar", "_dev_solo_minar"})
    clase, env = cargar(ruta)
    intentos = []
    def transporte(*a, **k):
        intentos.append(RELOJ.t)
        return ("fallo", "sin conexión simulada") if len(intentos)==1 else ("ok","confirmado")
    env.update(_whatsapp=SimpleNamespace(enviar_diagnostico_whatsapp=transporte),
               _desarrollo=SimpleNamespace(GitHubLectura=omitir, datos_suficientes=criterio),
               EXE_DIR=".",os=SimpleNamespace(name="posix",path=SimpleNamespace(
               exists=lambda p: p=="ficticio.zip",join=os.path.join,basename=os.path.basename)))
    s = clase()
    s.running = True
    s._dev_proxima_revision = float("inf")
    s._dev_proximo_intento = s._dev_fallos = 0
    s._dev_corrida_desde = 100
    s._capture_dir = "."
    s._dev_enviando = False
    s._dev_cfg = lambda: s.cfg.setdefault("desarrollo", {"activo":True,"chat_whatsapp":"Chat virtual"})
    s._enviando = lambda: s._dev_enviando
    s._acumular_recopilacion = lambda: {"mineria":180}
    s._recop_progreso = progreso
    s._dev_reflejar = s._captura_para_envio = s._set_checks_hacer = omitir
    s._set_estado = s._soltar_mouse = omitir
    s._asegurar_idleon_al_frente = lambda *a: True
    s.create_diagnostic = lambda *a,**kw: "ficticio.zip"
    s._dev_paso()
    comprobar("Un intento ante fallo confirmado",len(intentos),1)
    comprobar("Se programó un reintento",s._dev_proximo_intento>RELOJ.t,True)
    print("Espera de actualización después del fallo",s._dev_cfg().get("esperando_actualizacion"))
    RELOJ.t = s._dev_proximo_intento + 1
    s._dev_paso()
    comprobar("Segundo intento al expirar la espera tras fallo confirmado",len(intentos),2)
    if len(intentos)==1:
        s._dev_cfg()["esperando_actualizacion"] = False
        s._dev_paso()
        comprobar("Control retirando el bloqueo de espera en la simulación",len(intentos),2)
    else:
        s._dev_paso()
        comprobar("No duplicar entrega",len(intentos),2)


def juegos(ruta, comprobar):
    print("\n10. Resultados sintéticos de partida, aprendizaje y texto de cooldown")
    FUNCIONES.update("""_clasificar_resultado_dardos _darts_fila_aprendible
        _aprendizaje_permitido _limpiar_trayectoria _punto_obs _hoops_resultado_imposible
        _error_cuantitativo_hoops_detalle _clasificar_tiro_hoops_detalle
        _clasificar_tiro_hoops_crudo _parsear_banner_ocr _darts_mano_rel_y""".split())
    METODOS.update({"_resolver_tiro_hoops","_resolver_tiro_dardos","_resultado_auto",
                    "_registrar_modelo_dardos"})
    clase, env = cargar(ruta)
    def partida():
        s = clase()
        s._score_leer = lambda *a: None
        s._captura_fallo = s._recop_registrar = s._recop_congelar = omitir
        s._marcar_avance = s._recop_contar = s._recop_progreso_guardar = omitir
        s._feedback_counts, s.intentos, s.sin_confirmar = {}, {}, {}
        s._objetivo_hoops = s._ajustar_objetivo_hoops = lambda *a, **kw: 0
        s._registrar_modelo_hoops = omitir
        s._darts_modelo = lambda: ([], 0)
        s._latencia_press_ms = lambda *a: None
        s._viento_refrescar = s._asegurar_viento = omitir
        s._darts_bust_activo = s._darts_life_activo = False
        s._darts_vidas_est = 3
        s.pa = {"aciertos":0,"fallos":0,"no_observables":0}
        s._partida_iniciar = lambda *a: s.pa
        return s

    def canasta(puntos, score=(None,None), vidas=(None,None)):
        s = partida()
        env["_contar_vidas"] = lambda im: vidas[1]
        aro = (580,300,72,30)
        obs = [{"t":i*0.1,"balon":xy} for i,xy in enumerate(puntos)]
        tiro = {"det":{"aro":aro, "vidas_leidas":vidas[0],"escala_juego":1.0},
                "observaciones":obs,"score_antes":score[0], "score_despues":score[1]}
        c = env["_clasificar_tiro_hoops_detalle"](obs,aro)
        s._resolver_tiro_hoops(tiro,c["resultado"] or "no_observable",c["distancia_aro_px"],object())
        print("Clasificador",c["resultado"],c["confirmacion"],c["error_fuente"],c["error_x"],
              "  Resultado registrado",s._feedback_counts)
        return s.pa

    limpio = [(450,200),(520,230),(615,301),(618,345)]
    comprobar("Canasta con paso completo por la red",canasta(limpio)["aciertos"],1)
    comprobar("Aro en y=300, balón visto por última vez en y=240, sin otra prueba",
              canasta([(450,160),(540,190),(615,240)])["aciertos"],0)
    comprobar("Vidas de 3 a 2 y sin trayectoria, conservar el fallo sin inventar dirección",
              canasta([],vidas=(3,2))["fallos"],1)
    fuera = [(490,185),(620,205),(748,251),(820,300)]
    comprobar("Paso más allá del aro con magnitud censurada",canasta(fuera)["fallos"],1)
    comprobar("Conservar el acierto por Score aunque se descarte una trayectoria imposible",
              canasta(fuera,score=(3,4))["aciertos"],1)
    comprobar("Control de acierto por Score sin trayectoria",canasta([],score=(3,4))["aciertos"],1)
    clasificar = env["_clasificar_resultado_dardos"]
    comprobar("Azul con Bust y vida perdida",clasificar("azul",True,False,3,3,3,2,12,14)[0],"bust_miss")
    comprobar("Sube Score y bajan vidas, clasificación inicial",
              clasificar("rojo",False,False,3,4,3,2,0,14)[0],"ambiguo")
    env.update(y_en_tablero_detalle=lambda *a:(None,False,{}),
               _colas_clavadas_dardos=lambda *a:[(900,282)],
               _cola_nueva_dardos=lambda *a:(900,282),
               _segmento_dardos_en=lambda *a:"rojo",
               _contar_vidas_dardos=lambda *a:2, _bust_visual=lambda *a:False)
    s = partida()
    s._resolver_tiro_dardos({"det":{"rojo_cx":928,"rojo_cy":300,
        "mano":[414,300],"pred_angulo_deg":3.5,"vidas_est":3},"observaciones":[],
        "score_antes":3, "score_despues":4},object())
    filas = s.cfg.get("darts_modelo_hist") or []
    print("Dardo clavado con lectura contradictoria",s._feedback_counts,
          [(h.get("resultado"), h.get("confirmacion"), h.get("segmento")) for h in filas])
    comprobar("No contar como acierto de partida el dardo contradictorio",s.pa["aciertos"],0)
    comprobar("Descartar del modelo los dardos ambiguos",
              sum(env["_darts_fila_aprendible"](h) for h in filas),0)
    comprobar("Contabilizar la contradicción en la barra",
              s.cfg["indicadores_contadores"]["darts"]["contradicciones"],1)
    for texto, esperado in [
        ("Darts wait another 728 seconds",(728,"darts")),
        ("Basketball wait another 861 seconds",(861,"hoops")),
        ("QUEST HELPER Chop 100 logs",(None,None)),
        ("Darts wait another 1201 seconds",(None,"darts"))]:
        comprobar("Texto de aviso " + texto, env["_parsear_banner_ocr"](texto),esperado)


def avisos_visuales(ruta, comprobar):
    print("\n11. Avisos con las plantillas originales y glifos sintéticos A y K")
    METODOS.update({"_leer_avisos","_plantillas_aviso","_avisos_por_plantilla"})
    FUNCIONES.add("_components")
    clase, env = cargar(ruta)
    env.update(BASE=str(ruta.parent),os=SimpleNamespace(name="posix",path=os.path))
    arbol = ast.parse(ruta.read_text(encoding="utf-8-sig"))
    clase._AVISO_CARACTERES = next(ast.literal_eval(a.value)
        for c in arbol.body if isinstance(c, ast.ClassDef) and c.name == "App"
        for a in c.body if isinstance(a,ast.Assign) and isinstance(a.targets[0],ast.Name)
        and a.targets[0].id == "_AVISO_CARACTERES")
    s = clase()
    originales = s._plantillas_aviso()
    if not set("+1GOLDREXP23") <= originales.keys():
        raise RuntimeError("Se requiere la carpeta plantillas del mismo programa")
    letras = dict(originales)
    letras["A"] = np.array([[int(v) for v in fila] for fila in
        ("0011100","0110110","1100011","1100011","1111111",
         "1111111","1100011","1100011","1100011")],dtype=bool)
    letras["K"] = np.array([[int(v) for v in fila] for fila in
        ("1100011","1100110","1101100","1111000","1111000",
         "1101100","1100110","1100011","1100011")],dtype=bool)
    s._zona_avisos_rect = lambda im:(0,0,160,80)
    def leer(lineas):
        frame = np.zeros((600,960,3),dtype=np.uint8)
        for i,texto in enumerate(lineas):
            x, y = 10, 10 + i*20
            for ch in texto:
                letra = letras[ch]
                h,w = letra.shape
                frame[y:y+h,x:x+w,:] = (letra.astype("uint8")*255)[:,:,None]
                x += w+2
        avisos,crudas,desconocidos = s._leer_avisos(frame)
        print("Entrada",lineas,"lecturas",crudas,"avisos",avisos,"desconocidos",len(desconocidos))
        return [(a["tipo"],a["cantidad"]) for a in avisos]
    comprobar("Control del aviso de oro con glifos conocidos", leer(["+1GOLDORE"]), [(ORO,1)])
    leidos = leer(["+1OAKLOG","+23EXP"])
    comprobar("Sin letras A y K no registrar nombres incompletos de troncos",
              [x for x in leidos if x[0] not in (ROBLE, "EXP")],[])
    comprobar("Conservar la EXP de la otra línea",("EXP",23) in leidos,True)
    s._aviso_tpl = letras
    comprobar("Control con A y K conocidas",leer(["+1OAKLOG"]),[(ROBLE,1)])


def actualizador(ruta, comprobar):
    print("\n12. Actualización offline en carpeta temporal con dos archivos de prueba")
    fuente = ruta.with_name("desarrollo.py")
    env = {"hashlib":hashlib,"os":os}
    especificas = {"_aplicar_locked","_destino_seguro","_ruta_repo_segura",
                   "archivos_lista","sha256_hex"}
    nodos = []
    for n in ast.parse(fuente.read_text(encoding="utf-8-sig")).body:
        if isinstance(n,ast.FunctionDef) and n.name in especificas:
            nodos.append(n)
        elif isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and n.targets[0].id=="PROTEGIDOS":
            env["PROTEGIDOS"]=ast.literal_eval(n.value)
    exec(compile(ast.Module(body=nodos,type_ignores=[]),str(fuente),"exec"),env)
    with tempfile.TemporaryDirectory() as carpeta:
        a,b = Path(carpeta)/"ejemplo.py", Path(carpeta)/"otro.txt"
        a.write_bytes(b"x=1")
        b.write_bytes(b"anterior")
        d = Path(carpeta)/"calibracion.json"
        d.write_bytes(b"{}")
        solicitudes = []
        def leer(nombre):
            solicitudes.append(nombre)
            return b"nuevo"
        cliente = SimpleNamespace(leer_archivo=leer,leer_archivo_api=leer)
        def registro(p, contenido):
            return {"ruta_repo":"programa/"+p.name,"destino":p.name,
                    "sha256":hashlib.sha256(contenido).hexdigest()}
        datos = {"archivos":[registro(a,b"x=1"), registro(b,b"nuevo"),registro(d,b"nuevo")]}
        ok, detalle = env["_aplicar_locked"](cliente,datos,carpeta)
        print("Actualizador",ok,detalle,solicitudes)
        comprobar("Bajar solo el archivo distinto",solicitudes,["programa/otro.txt"])
        comprobar("Actualizar el archivo cambiado y conservar la calibración",(ok,b.read_bytes(),d.read_bytes()),
                  (True,b"nuevo",b"{}"))
        comprobar("Omitir también el respaldo y reemplazo del archivo idéntico",
                  Path(str(a)+".bak").exists(),False)
        datos["archivos"] = [registro(b,b"otro contenido")]
        ok,_ = env["_aplicar_locked"](cliente,datos,carpeta)
        comprobar("Contenido distinto al anunciado, no sustituir el archivo",
                  (ok,b.read_bytes()),(False,b"nuevo"))

if __name__ == "__main__":
    argumentos = argparse.ArgumentParser(description=__doc__)
    argumentos.add_argument("ruta", type=Path, nargs="?",
                             default=Path("programa/idleon_minijuegos.py"))
    raise SystemExit(revisar(argumentos.parse_args().ruta))