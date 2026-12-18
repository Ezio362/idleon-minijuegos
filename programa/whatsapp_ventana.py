"""Usar la ventana de Chrome/WhatsApp Web YA ABIERTA, sin CDP.

Jose 2026-12-17: «no puede usar la que ya esta abierta?» — el
programa le pedía cerrar Chrome porque sin depuración (CDP) no
puede entrar a esa ventana con Playwright. Sí puede usarla como
una persona: traerla al frente, leer la pantalla con el OCR de
Windows (Windows.Media.Ocr, el mismo del banner de cooldown),
buscar el chat exacto configurado, pegar el archivo desde el
portapapeles (Ctrl+V en WhatsApp Web abre la vista previa con
caption) o, si pegar no abre la vista previa, botón adjuntar +
menú Documento/Fotos + diálogo de archivo escribiendo la ruta.
Enviar con Enter y VERIFICAR por OCR que el mensaje apareció en
el chat; sin verificación nunca se cuenta como mandado.

Nunca abre ventana nueva ni Explorer/Edge, nunca pide QR ni
cerrar Chrome. Si el chat abierto no es el correcto lo busca por
nombre exacto; si no puede confirmar el encabezado del chat, no
manda nada (jamás a otro chat).

La lógica (enviar_en_ventana_abierta) trabaja contra una interfaz
de «pantalla» inyectable: PantallaWindows es la real y las
pruebas usan una pantalla falsa simulada.
"""
import os
import re
import subprocess
import time
import datetime
import unicodedata


def _norm(texto):
    """Minúsculas sin acentos ni signos, para comparar OCR.
    Los emoji SE CONSERVAN: «Natalia ❤️» y «Natalia 💙» (o
    «Natalia» a secas) son chats distintos y borrar el emoji
    hacía pasar el encabezado de otro chat como exacto. Se
    quitan solo selectores de variación/ZWJ para canonicalizar
    el mismo emoji leído con o sin ️."""
    t = unicodedata.normalize("NFKD", str(texto or ""))
    t = "".join(c for c in t if not unicodedata.combining(c)
                and c not in "\ufe0f\u200d")
    salida = []
    for c in t.lower():
        if c.isalnum() or c == " ":
            salida.append(c)
        elif unicodedata.category(c) in ("So", "Sk"):
            salida.append(" " + c + " ")
        else:
            salida.append(" ")
    return re.sub(r"\s+", " ", "".join(salida)).strip()


def _es_banner_obtener_whatsapp(texto):
    """diag-5401f7c6 / Jose 2026-12-17: el programa dio clic en
    «Obtener WhatsApp para Windows». Esa tarjeta del panel
    izquierdo NUNCA es buscador, chat ni botón válido: se cierra
    con su X o se ignora, jamás se clica su título/subtítulo."""
    t = _norm(texto)
    return ("obtener whatsapp" in t or "descargar whatsapp" in t
            or "get whatsapp" in t or "download whatsapp" in t
            or "whatsapp para windows" in t
            or "whatsapp for windows" in t)


def _centro(linea):
    return (linea["x"] + linea["w"] / 2.0,
            linea["y"] + linea["h"] / 2.0)


def _buscar_linea(lineas, textos, x_max=None, y_min=None,
                  y_max=None, exacto=False):
    """Primera línea OCR cuyo texto normalizado coincide."""
    buscados = [_norm(t) for t in textos]
    for linea in lineas:
        t = _norm(linea.get("texto"))
        if _es_banner_obtener_whatsapp(t):
            continue  # nunca clicar «Obtener WhatsApp...»
        if exacto:
            ok = t in buscados
        else:
            ok = any(b and b in t for b in buscados)
        if not ok:
            continue
        cx, cy = _centro(linea)
        if x_max is not None and cx > x_max:
            continue
        if y_min is not None and cy < y_min:
            continue
        if y_max is not None and cy > y_max:
            continue
        return linea
    return None


class _Vista:
    """Lo que se entiende de una captura OCR de WhatsApp Web."""

    def __init__(self, lineas, ancho, alto):
        self.lineas = lineas or []
        self.ancho = ancho or 1200
        self.alto = alto or 800
        # Buscador de chats: «Buscar»/«Search» arriba a la izquierda
        # diag-9c03: el buscador puede decir «Buscar un chat»;
        # exigir exacto hacía no reconocer WhatsApp abierto.
        # Buscador real: línea corta «Buscar»/«Buscar un chat».
        # Una línea larga con «buscar» puede ser el subtítulo de
        # la tarjeta «Obtener WhatsApp para Windows» (diag-
        # 5401f7c6: clic ahí abría la descarga): se excluye toda
        # línea con whatsapp/windows/obtener/descargar y se
        # prefiere la coincidencia exacta más corta.
        _cands = []
        for _l in self.lineas:
            _t = _norm(_l.get("texto"))
            if _es_banner_obtener_whatsapp(_t) or "whatsapp" in _t \
                    or "windows" in _t:
                continue
            if _t not in ("buscar", "buscar un chat", "search",
                          "search chats", "buscar chats"):
                continue
            _cx, _cy = _centro(_l)
            if _cx <= self.ancho * 0.45 and _cy <= self.alto * 0.30:
                _cands.append(_l)
        self.buscador = _cands[0] if _cands else None
        self.banner_obtener = next(
            (l for l in self.lineas
             if _es_banner_obtener_whatsapp(l.get("texto"))), None)
        # Ancho aprox. del panel izquierdo (el buscador lo abarca)
        if self.buscador:
            self.panel_izq = self.buscador["x"] + self.buscador["w"] + 40
        else:
            self.panel_izq = self.ancho * 0.38
        # Caja de mensaje: placeholder abajo a la derecha
        self.caja_mensaje = _buscar_linea(
            self.lineas,
            ["escribe un mensaje", "type a message",
             "escribe un mensaje aqui"],
            y_min=self.alto * 0.75)
        textos = [_norm(l.get("texto")) for l in self.lineas]
        self.es_qr = any(
            ("escanea" in t or "scan" in t) and "codigo" in t or
            "escanea el codigo" in t or "scan the code" in t or
            "para usar whatsapp" in t or "to use whatsapp" in t or
            "inicia sesion" in t and "whatsapp" in t
            for t in textos) and not self.caja_mensaje
        self.es_whatsapp = bool(
            (self.buscador and self.caja_mensaje)
            or (self.buscador and any("chats" == t or
                                      "whatsapp" in t
                                      for t in textos))
            or self.es_qr)

    def encabezado_chat(self, nombre):
        """Línea exacta del nombre en el encabezado del chat
        (panel derecho, arriba). None si no se confirma."""
        y_tope = min(self.alto * 0.16,
                     self.buscador["y"] + 46 if self.buscador
                     else self.alto * 0.16)
        objetivo = _norm(nombre)
        for linea in self.lineas:
            texto = _norm(linea.get("texto"))
            if _es_banner_obtener_whatsapp(texto):
                continue
            if texto != objetivo:  # EXACTO: "Natalia Perez" no es "Natalia"
                continue
            cx, cy = _centro(linea)
            # diag-33 auditoría: el nombre en la lista de
            # chats no debe confirmar un chat no abierto.
            if cy <= y_tope and cx >= self.ancho * 0.40 \
                    and linea.get("x", 0) >= self.panel_izq + 20:
                return linea
        return None

    def chat_confirmado(self, nombre):
        """Chat destino confirmado: encabezado exacto en el panel
        derecho. La caja de mensaje NO se exige: con foco el
        placeholder desaparece y OCR no la ve (diag-0738: chat
        Natalia abierto y envio rechazado por caja=False)."""
        # diag-1afa5b02: chat exacto ya abierto, pero buscador y
        # placeholder no se leyeron por OCR (borrador presente,
        # selector de emojis abierto) y el envio 3+3+3 fallo sin
        # mandar. El encabezado exacto en el panel derecho, con
        # la ventana ya verificada como WhatsApp por el titulo,
        # basta: exigir buscador/caja rechazaba el chat bueno.
        return bool(self.encabezado_chat(nombre))

    def resultado_chat(self, nombre):
        """Resultado exacto en la lista/búsqueda (panel izquierdo,
        debajo del buscador)."""
        y_desde = (self.buscador["y"] + self.buscador["h"]
                   if self.buscador else 0)
        for linea in self.lineas:
            if _norm(linea.get("texto")) != _norm(nombre):
                continue
            cx, cy = _centro(linea)
            if cy > y_desde and cx < self.panel_izq + 40:
                return linea
        return None

    def contar(self, fragmento, solo_derecha=True):
        frag = _norm(fragmento)
        n = 0
        for linea in self.lineas:
            if frag and frag in _norm(linea.get("texto")):
                if solo_derecha and _centro(linea)[0] < self.panel_izq - 60:
                    continue
                n += 1
        return n

    def region_caja_y0(self):
        """Borde superior de la caja de mensaje (franja inferior).

        diag-63da: la caja estaba VACÍA (sin placeholder, caja=
        False en OCR) y borrador() contaba los últimos mensajes
        del chat (centro > 0.82*alto) como «mensaje sin enviar»:
        dos envíos abortados con la caja vacía en la captura.
        La caja real es la franja pegada al borde inferior
        (~60 px en ventana de 1040); los mensajes quedan arriba
        de esa franja. Placeholder ausente NO basta: hace falta
        texto OCR dentro de esta región."""
        return self.alto - max(72.0, self.alto * 0.075)

    def lineas_region_caja(self):
        y0 = self.region_caja_y0()
        fuera = []
        for linea in self.lineas:
            cx, cy = _centro(linea)
            t = _norm(linea.get("texto"))
            if cy < y0 or cx <= self.panel_izq + 20 or not t:
                continue
            if "escribe un mensaje" in t or "type a message" in t:
                continue
            if re.match(r"^\d{1,2} \d{2}( [ap] m)?$", t):
                continue  # hora de un mensaje, no borrador
            if "mensaje no leido" in t or "mensajes no leidos" in t:
                continue
            fuera.append(linea)
        return fuera

    def borrador(self):
        """Texto sin enviar DENTRO de la caja (protegido).

        Si el placeholder se ve, la caja está vacía seguro. Si no
        se ve (foco sin placeholder, diag-63da), solo cuenta
        texto OCR en la franja de la caja; los mensajes del
        historial arriba de la caja nunca son borrador."""
        if self.caja_mensaje:
            return None
        lineas = self.lineas_region_caja()
        if not lineas:
            return None
        return " ".join(str(l.get("texto") or "") for l in lineas)

    def evidencia_caja(self):
        """Resumen de la caja SIN contenido privado: presencia y
        largos, nunca el texto del borrador ni del chat."""
        b = self.borrador()
        return {
            "placeholder": bool(self.caja_mensaje),
            "borrador_presente": bool(b),
            "borrador_caracteres_ocr": len(b) if b else 0,
            "lineas_en_region_caja": len(self.lineas_region_caja()),
            "region_caja_y0": round(self.region_caja_y0()),
            "alto": self.alto, "ancho": self.ancho,
            "panel_izq": round(self.panel_izq),
            "buscador": bool(self.buscador),
            "lineas_ocr": len(self.lineas)}

    def centro_caja(self):
        """Centro de la caja: placeholder si se ve; si no, la
        franja inferior del panel derecho (diag-63da: caja sin
        placeholder sigue estando ahí)."""
        if self.caja_mensaje:
            return _centro(self.caja_mensaje)
        return (self.panel_izq + (self.ancho - self.panel_izq) * 0.5,
                self.alto - max(34.0, self.alto * 0.04))

    def contar_fuera_de_caja(self, fragmento):
        """Como contar(), pero sin la franja de la caja de
        mensaje: el texto recién tecleado en la caja NO verifica
        su propio envío; solo cuenta ya como burbuja del chat."""
        frag = _norm(fragmento)
        y_caja = self.alto - max(58.0, self.alto * 0.062)
        n = 0
        for linea in self.lineas:
            if not frag or frag not in _norm(linea.get("texto")):
                continue
            cx, cy = _centro(linea)
            if cx < self.panel_izq - 60 or cy >= y_caja:
                continue
            n += 1
        return n

    def contiene(self, fragmento, solo_derecha=True):
        frag = _norm(fragmento)
        if not frag:
            return False
        for linea in self.lineas:
            if frag in _norm(linea.get("texto")):
                if solo_derecha and \
                        _centro(linea)[0] < self.panel_izq - 60:
                    continue
                return True
        return False

    def caption(self):
        return _buscar_linea(
            self.lineas,
            ["anade un comentario", "add a caption",
             "agrega un comentario", "escribe un comentario",
             "anade un pie de foto", "agrega un pie de foto",
             "escribe un pie de foto"],
            y_min=self.alto * 0.55)


def _evidencia(pantalla, hwnd, registro, paso, fase, vista=None):
    """Captura/OCR antes-después de cada paso del envío
    (recopilación pedida por Jose): resumen OCR de la caja sin
    contenido privado, captura del paso si la pantalla sabe
    guardarla y portapapeles solo tipo/tamaño. Nunca rompe el
    envío: la evidencia es para el diagnóstico."""
    try:
        if vista is None:
            try:
                vista = pantalla.vista(hwnd)
            except Exception:
                vista = None
        datos = {"paso": paso, "fase": fase}
        if vista is not None and hasattr(vista, "evidencia_caja"):
            datos.update(vista.evidencia_caja())
        captura = None
        fn = getattr(pantalla, "captura_paso", None)
        if fn is not None:
            try:
                captura = fn(hwnd, paso, fase)
            except Exception:
                captura = None
        if captura:
            datos["captura"] = captura
        fn = getattr(pantalla, "portapapeles_info", None)
        if fn is not None:
            try:
                datos["portapapeles"] = fn()
            except Exception:
                pass
        registro("paso_evidencia",
                 " ".join("%s=%s" % kv for kv in datos.items()))
        return datos
    except Exception:
        return {}


def _cerrar_o_ignorar_banner_obtener(pantalla, hwnd, registro,
                                     vista=None):
    """Cierra la tarjeta «Obtener WhatsApp para Windows» con su
    X (esquina superior derecha de la tarjeta, panel izquierdo)
    o la ignora. NUNCA clica el título/subtítulo. Devuelve la
    vista resultante. Solo un intento de cierre por llamada."""
    if vista is None:
        vista = pantalla.vista(hwnd)
    banner = getattr(vista, "banner_obtener", None)
    if not banner:
        return vista
    _bx, by = _centro(banner)
    # X de la tarjeta: borde derecho del panel izquierdo, a la
    # altura del título. Lejos del texto clicable de descarga.
    x_cierre = max(vista.panel_izq - 24.0,
                   vista.ancho * 0.30 - 24.0)
    x_cierre = max(40.0, min(x_cierre, vista.ancho * 0.45))
    if x_cierre <= banner["x"] + banner["w"] + 8:
        registro("paso_banner_obtener_ignorado",
                 "sin X segura separada del texto; lo ignoro y "
                 "no clico «Obtener WhatsApp para Windows»")
        return vista
    registro("paso_banner_obtener_cerrar",
             "clic solo en la X de la tarjeta en (%d,%d); nunca "
             "en su texto" % (x_cierre, by))
    pantalla.clic(hwnd, x_cierre, by)
    pantalla.dormir(0.7)
    vista2 = pantalla.vista(hwnd)
    if getattr(vista2, "banner_obtener", None):
        registro("paso_banner_obtener_ignorado",
                 "sigue visible tras la X; lo ignoro, sigo solo "
                 "con buscador/chat exactos verificados")
        return vista2
    registro("paso_banner_obtener_cerrado", "tarjeta cerrada")
    return vista2


def _clic_fuera_banner(pantalla, hwnd, vista, x, y, registro,
                       motivo=""):
    """Clic guardado: si el punto cae sobre el texto de la
    tarjeta «Obtener WhatsApp para Windows» no se clica."""
    banner = getattr(vista, "banner_obtener", None) if vista else None
    if banner:
        if (banner["x"] - 6 <= x <= banner["x"] + banner["w"] + 6
                and banner["y"] - 6 <= y
                <= banner["y"] + banner["h"] + 6):
            registro("paso_clic_banner_obtener_bloqueado",
                     "motivo=%s punto=(%d,%d) sobre «Obtener "
                     "WhatsApp para Windows»: no clico"
                     % (motivo, x, y))
            return False
    pantalla.clic(hwnd, x, y)
    return True


def _abrir_chat_exacto(pantalla, hwnd, nombre_chat, registro):
    """Deja abierto el chat exacto o devuelve (resultado, detalle)
    de fallo. (None, vista) si quedó abierto y confirmado."""
    vista = pantalla.vista(hwnd)
    # diag-1afa5b02: si el chat exacto ya esta abierto no tocar
    # la tarjeta «Obtener WhatsApp»: su X cayo sobre el boton de
    # emojis y abrio el selector. Solo se cierra/ignora cuando
    # hace falta el buscador para abrir otro chat.
    if not vista.chat_confirmado(nombre_chat):
        vista = _cerrar_o_ignorar_banner_obtener(
            pantalla, hwnd, registro, vista=vista)
    _evidencia(pantalla, hwnd, registro, "abrir_chat", "antes",
               vista=vista)
    if vista.es_qr:
        return ("qr", "tu WhatsApp Web abierto pide escanear el "
                      "QR; la sesión no está iniciada ahí"), vista
    if vista.chat_confirmado(nombre_chat):
        registro("ventana_chat_ya_abierto", nombre_chat)
        _evidencia(pantalla, hwnd, registro, "abrir_chat",
                   "despues", vista=vista)
        return None, vista
    if not vista.buscador:
        # Panel único (ventana angosta) con otro chat abierto:
        # flecha de regreso arriba a la izquierda y reintentar.
        if getattr(vista, "banner_obtener", None):
            registro("paso_sin_buscador_banner_obtener",
                     "sin buscador y con tarjeta Obtener "
                     "WhatsApp visible: no clico a ciegas arriba "
                     "a la izquierda")
        elif _clic_fuera_banner(pantalla, hwnd, vista, 34, 118,
                                registro, "regreso_panel"):
            pantalla.dormir(0.9)
        vista = pantalla.vista(hwnd)
        if vista.chat_confirmado(nombre_chat):
            return None, vista
    if not vista.buscador:
        return ("fallo", "vi tu WhatsApp abierto pero no el "
                         "buscador de chats; no mandé nada"), vista
    cx, cy = _centro(vista.buscador)
    if not _clic_fuera_banner(pantalla, hwnd, vista, cx, cy,
                              registro, "buscador"):
        return ("fallo", "el buscador caía sobre la tarjeta "
                         "«Obtener WhatsApp para Windows»; no "
                         "clicé ahí ni mandé nada"), vista
    pantalla.dormir(0.4)
    # Sin Ctrl+A ciego: si el clic no enfocó el buscador, el
    # Ctrl+A+escribir caía en la caja de mensaje y el
    # Ctrl+A+Backspace de limpieza borraba el borrador de
    # Jose. Se escribe y se verifica DÓNDE quedó el nombre.
    pantalla.escribir(hwnd, nombre_chat)
    pantalla.dormir(1.4)
    vista = pantalla.vista(hwnd)
    resultado = vista.resultado_chat(nombre_chat)
    if resultado is None:
        _en_caja = _norm(nombre_chat) in " ".join(
            _norm(l.get("texto"))
            for l in vista.lineas_region_caja())
        _en_buscador = any(
            _norm(nombre_chat) in _norm(l.get("texto"))
            and _centro(l)[0] < vista.panel_izq + 40
            and _centro(l)[1] < vista.alto * 0.30
            for l in vista.lineas)
        if _en_caja and not _en_buscador:
            # El nombre quedó en la caja de mensaje: deshacer
            # solo lo tecleado, jamás Ctrl+A (borrador).
            for _ in range(len(nombre_chat)):
                pantalla.tecla(hwnd, "backspace")
            registro("paso_buscador_sin_foco",
                     "el nombre cayó en la caja de mensaje; "
                     "deshice lo tecleado sin tocar el borrador")
            return ("fallo", "no pude enfocar el buscador de "
                             "chats; no mandé nada"), vista
        if _en_buscador:
            # Búsqueda verificada en el buscador: limpiarla
            # con Ctrl+A+Backspace ya es seguro (foco ahí).
            pantalla.tecla(hwnd, "ctrl+a")
            pantalla.tecla(hwnd, "backspace")
        # Nunca Esc: en WhatsApp Web cierra la conversación.
        return ("chat_no_encontrado", nombre_chat), vista
    cx, cy = _centro(resultado)
    if not _clic_fuera_banner(pantalla, hwnd, vista, cx, cy,
                              registro, "resultado_chat"):
        return ("fallo", "el resultado del chat caía sobre la "
                         "tarjeta «Obtener WhatsApp para "
                         "Windows»; no clicé ahí ni mandé "
                         "nada"), vista
    pantalla.dormir(1.1)
    for intento in range(4):
        vista = pantalla.vista(hwnd)
        if vista.chat_confirmado(nombre_chat):
            registro("ventana_chat_abierto", nombre_chat)
            return None, vista
        registro("ventana_encabezado_sin_confirmar",
                 "intento %d buscador=%s caja=%s lineas=%d"
                 % (intento + 1, bool(vista.buscador),
                    bool(vista.caja_mensaje), len(vista.lineas)))
        # Popup de perfil abierto tapando el encabezado
        # (diag-0738): clic en la zona de mensajes lo cierra
        # sin salir del chat; nunca Esc.
        pantalla.clic(hwnd,
                      vista.panel_izq
                      + (vista.ancho - vista.panel_izq) * 0.5,
                      vista.alto - 42)
        pantalla.dormir(0.8)
    return ("fallo", "abrí un chat pero no pude confirmar que "
                     "fuera «%s»; no mandé nada a otro chat"
                     % nombre_chat), vista


def _vista_previa(pantalla, hwnd, ruta, espera_s=6.0):
    """Espera la vista previa del adjunto. Solo el caption la
    prueba: el nombre del archivo ya aparece en burbujas
    viejas del chat (diagnostico-natalia.zip de envíos
    anteriores) y eso daba la previa por buena sin adjuntar;
    luego Enter mandaba solo el texto y se verificaba igual."""
    limite = time.time() + espera_s
    while True:
        vista = pantalla.vista(hwnd)
        if vista.caption():
            return vista
        if time.time() >= limite:
            return None
        pantalla.dormir(0.8)


def _adjuntar_por_boton(pantalla, hwnd, ruta, es_imagen, registro):
    """Respaldo si pegar no abre la vista previa: botón «+» junto
    a la caja de mensaje, menú Documento/Fotos y diálogo de
    archivo escribiendo la ruta completa."""
    vista = pantalla.vista(hwnd)
    _evidencia(pantalla, hwnd, registro, "boton_adjuntar",
               "antes", vista=vista)
    if vista.caja_mensaje:
        caja = vista.caja_mensaje
        unidad = max(0.7, min(1.6, caja["h"] / 20.0))
        _, cy = _centro(caja)
    else:
        # Sin placeholder (diag-63da) la caja sigue en la franja
        # inferior: geometría estimada desde el panel derecho,
        # el menú OCR confirma si el clic dio en el botón +.
        esc = max(0.7, min(1.6, vista.ancho / 1400.0))
        caja = {"x": vista.panel_izq + 120 * esc,
                "y": vista.alto - 55 * esc, "w": 200, "h": 20}
        unidad = esc
        cy = vista.alto - max(34.0, vista.alto * 0.04)
    opciones = (["fotos y videos", "photos videos", "fotos",
                 "photos"] if es_imagen else
                ["documento", "document"])
    for desplazamiento in (66, 86, 46, 30, 110, 20):
        pantalla.clic(hwnd, caja["x"] - desplazamiento * unidad, cy)
        pantalla.dormir(0.9)
        vista = pantalla.vista(hwnd)
        opcion = _buscar_linea(vista.lineas, opciones)
        if opcion is None:
            # Sin Esc (cierra el chat): clic en la caja de
            # mensaje para cerrar cualquier menú y reenfocar.
            vista2 = pantalla.vista(hwnd)
            bx, by = vista2.centro_caja()
            pantalla.clic(hwnd, bx, by)
            pantalla.dormir(0.4)
            continue
        registro("ventana_menu_adjuntar", opcion["texto"])
        cx, cy2 = _centro(opcion)
        pantalla.clic(hwnd, cx, cy2)
        pantalla.dormir(1.2)
        # Diálogo de archivo de Windows (ventana aparte, centrada):
        # se lee la pantalla completa y se escribe la ruta.
        lineas = pantalla.ocr_todo()
        etiqueta = _buscar_linea(
            lineas, ["nombre de archivo", "file name"])
        if etiqueta is None:
            registro("ventana_sin_dialogo_archivo",
                     "no vi el diálogo de archivo: no tecleo la ruta a ciegas")
            return None
        ex, ey = _centro(etiqueta)
        pantalla.clic_abs(ex + 220, ey)
        pantalla.dormir(0.3)
        pantalla.tecla(hwnd, "ctrl+a")
        pantalla.escribir(hwnd, os.path.abspath(ruta))
        pantalla.dormir(0.4)
        pantalla.tecla(hwnd, "enter")
        pantalla.dormir(1.2)
        previa = _vista_previa(pantalla, hwnd, ruta, espera_s=5.0)
        if previa is None:
            # El diálogo puede seguir abierto: botón Abrir/Open.
            lineas = pantalla.ocr_todo()
            boton = _buscar_linea(lineas, ["abrir", "open"],
                                  exacto=True)
            if boton is not None:
                bx, by = _centro(boton)
                pantalla.clic_abs(bx, by)
                pantalla.dormir(1.2)
                previa = _vista_previa(pantalla, hwnd, ruta,
                                       espera_s=6.0)
        if previa is not None:
            return previa
        return None
    return None


def _adjuntar(pantalla, hwnd, ruta, es_imagen, registro,
              preferir_boton=False):
    """Abre la vista previa del adjunto: pegar (Ctrl+V) o botón
    adjuntar. Con borrador real se prefiere el botón clip para
    no tocar la caja. Devuelve la vista previa o None."""
    previa = None
    if preferir_boton:
        registro("paso_boton_adjuntar_borrador",
                 os.path.basename(ruta))
        previa = _adjuntar_por_boton(pantalla, hwnd, ruta,
                                     es_imagen, registro)
        if previa is not None:
            return previa
        registro("paso_boton_adjuntar_sin_previa",
                 "con borrador el clip no abrió previa; "
                 "sigo con cortar-guardar-restaurar")
        return None
    vista = pantalla.vista(hwnd)
    cx, cy = vista.centro_caja()
    pantalla.clic(hwnd, cx, cy)
    pantalla.dormir(0.4)
    registro("paso_pegar", os.path.basename(ruta))
    _evidencia(pantalla, hwnd, registro, "pegar", "antes",
               vista=vista)
    for intento_pegar in range(2):
        if pantalla.pegar_archivo(hwnd, ruta):
            previa = _vista_previa(pantalla, hwnd, ruta,
                                   espera_s=7.0)
            if previa is not None:
                registro("ventana_pegar_archivo",
                         os.path.basename(ruta))
                _evidencia(pantalla, hwnd, registro, "pegar",
                           "despues", vista=previa)
                break
        registro("paso_pegar_sin_vista_previa",
                 "intento %d%s" % (intento_pegar + 1,
                     (" error=" + pantalla.ultimo_error_pegar)
                     if getattr(pantalla, "ultimo_error_pegar",
                                None) else ""))
        vista = pantalla.vista(hwnd)
        cx, cy = vista.centro_caja()
        pantalla.clic(hwnd, cx, cy)
        pantalla.dormir(0.4)
    if previa is None:
        registro("paso_boton_adjuntar", os.path.basename(ruta))
        # diag-a156: nunca Esc (cierra la conversación).
        vista = pantalla.vista(hwnd)
        cx, cy = vista.centro_caja()
        pantalla.clic(hwnd, cx, cy)
        pantalla.dormir(0.4)
        previa = _adjuntar_por_boton(pantalla, hwnd, ruta,
                                     es_imagen, registro)
    return previa


def _cortar_borrador(pantalla, hwnd, vista, borrador_ocr, registro):
    """Cortar-guardar: selecciona la caja y corta el borrador,
    guardándolo para restaurarlo tras enviar. El texto guardado
    sale del portapapeles (exacto) si se puede leer; si no, del
    OCR de la región caja (parcial, se registra así). Nunca se
    registra el contenido, solo su largo."""
    cx, cy = vista.centro_caja()
    pantalla.clic(hwnd, cx, cy)
    pantalla.dormir(0.3)
    pantalla.tecla(hwnd, "ctrl+a")
    pantalla.dormir(0.2)
    pantalla.tecla(hwnd, "ctrl+x")
    pantalla.dormir(0.4)
    guardado = None
    fuente = "ocr_region_caja"
    fn = getattr(pantalla, "leer_portapapeles_texto", None)
    if fn is not None:
        try:
            texto = fn()
        except Exception:
            texto = None
        if texto:
            guardado, fuente = texto, "portapapeles"
    if not guardado:
        guardado = borrador_ocr
    registro("paso_borrador_cortado_guardado",
             "caracteres=%d fuente=%s" % (len(guardado or ""),
                                          fuente))
    _evidencia(pantalla, hwnd, registro, "borrador_cortar",
               "despues")
    return guardado


def _restaurar_borrador(pantalla, hwnd, guardado, registro):
    """Deja el borrador de vuelta en la caja, sin enviarlo."""
    if not guardado:
        return
    try:
        vista = pantalla.vista(hwnd)
        cx, cy = vista.centro_caja()
        pantalla.clic(hwnd, cx, cy)
        pantalla.dormir(0.3)
        pantalla.escribir(hwnd, guardado)
        pantalla.dormir(0.3)
        registro("paso_borrador_restaurado",
                 "caracteres=%d" % len(guardado))
        _evidencia(pantalla, hwnd, registro,
                   "borrador_restaurar", "despues")
    except Exception as e:
        registro("paso_borrador_restaurar_fallo",
                 "%s: %s" % (type(e).__name__, e))


def _enviar_archivo(pantalla, hwnd, ruta, mensaje, es_imagen,
                    registro, nombre_chat=None):
    """Adjunta, pone el texto, envía y verifica que apareció un
    mensaje NUEVO en el chat. (ok, detalle).

    diag-63da: un borrador (real o falso positivo) ya nunca
    aborta el envío. Borrador solo si hay texto real en la
    región de la caja; si lo hay, primero botón clip sin
    tocarlo y, si eso no abre la previa, cortar-guardar y
    restaurar el borrador al terminar (salga o no el envío)."""
    vista = pantalla.vista(hwnd)
    # diag-33 auditoría: re-confirmar el chat exacto justo
    # antes de adjuntar/pegar, no solo al abrirlo.
    if nombre_chat and not vista.chat_confirmado(nombre_chat):
        registro("paso_chat_no_reconfirmado", nombre_chat)
        return False, ("paso adjuntar: el chat exacto «%s» ya "
                       "no se confirma en pantalla; no pegué "
                       "nada" % nombre_chat)
    pantalla._base_conteo_envio = {
        f: vista.contar(f) for f in (
            _norm(mensaje)[:60], "diagnostico idleon",
            os.path.splitext(os.path.basename(ruta))[0]) if f}
    _evidencia(pantalla, hwnd, registro, "enviar_archivo",
               "antes", vista=vista)
    registro("paso_conteo_base",
             " ".join("%s=%d" % kv for kv in
                      pantalla._base_conteo_envio.items()))
    borrador = vista.borrador() if hasattr(vista, "borrador") else None
    guardado = None
    previa = None
    try:
        if borrador:
            registro("paso_borrador_real",
                     "caracteres_ocr=%d nota=hay texto real en "
                     "la caja; adjunto sin tocarlo o lo corto y "
                     "lo restauro, nunca aborto por esto"
                     % len(borrador))
            previa = _adjuntar(pantalla, hwnd, ruta, es_imagen,
                               registro, preferir_boton=True)
            if previa is None:
                vista = pantalla.vista(hwnd)
                guardado = _cortar_borrador(
                    pantalla, hwnd, vista, borrador, registro)
                previa = _adjuntar(pantalla, hwnd, ruta,
                                   es_imagen, registro)
        else:
            registro("paso_sin_borrador",
                     "placeholder=%s lineas_region_caja=%d"
                     % (bool(vista.caja_mensaje),
                        len(vista.lineas_region_caja())
                        if hasattr(vista, "lineas_region_caja")
                        else -1))
            previa = _adjuntar(pantalla, hwnd, ruta, es_imagen,
                               registro)
        if previa is None:
            return False, ("paso adjuntar: no pude adjuntar %s "
                           "en tu WhatsApp abierto (ni pegar ni "
                           "botón adjuntar abrieron la vista "
                           "previa)" % os.path.basename(ruta))
        registro("paso_vista_previa_ok", os.path.basename(ruta))
        _evidencia(pantalla, hwnd, registro, "vista_previa",
                   "despues", vista=previa)
        caption = previa.caption()
        if caption is not None:
            cx, cy = _centro(caption)
            pantalla.clic(hwnd, cx, cy)
            pantalla.dormir(0.3)
            registro("paso_caption", caption.get("texto", ""))
        else:
            pantalla.clic(hwnd, previa.ancho * 0.55,
                          previa.alto * 0.92)
            pantalla.dormir(0.3)
            registro("paso_caption_sin_ocr",
                     "clic zona baja central")
        if mensaje:
            pantalla.escribir(hwnd, mensaje)
            pantalla.dormir(0.3)
        # Re-confirmar el chat exacto JUSTO antes de Enter:
        # adjuntar/caption tardan y el chat pudo cambiar.
        if nombre_chat:
            _vista_enter = pantalla.vista(hwnd)
            if not _vista_enter.chat_confirmado(nombre_chat) \
                    and not _vista_enter.caption():
                registro("paso_chat_no_reconfirmado_enter",
                         nombre_chat)
                return False, ("paso Enter: el chat exacto "
                               "«%s» ya no se confirma; no di "
                               "Enter" % nombre_chat)
        _evidencia(pantalla, hwnd, registro, "enter", "antes")
        registro("paso_enter", os.path.basename(ruta))
        pantalla.tecla(hwnd, "enter")
        # Verificar mensaje NUEVO: conteo del fragmento mayor
        # que la base de antes de adjuntar (un mensaje viejo no
        # verifica), o previa cerrada con la caja de vuelta.
        fragmentos = [f for f in (
            _norm(mensaje)[:60], "diagnostico idleon",
            os.path.splitext(os.path.basename(ruta))[0]) if f]
        base_conteo = getattr(pantalla, "_base_conteo_envio",
                              None) or {}
        limite = time.time() + 30
        intentos_enviar = 0
        previa_cerrada = 0
        chequeos = 0
        while time.time() < limite:
            pantalla.dormir(1.6)
            vista = pantalla.vista(hwnd)
            chequeos += 1
            conteos = {f: vista.contar(f) for f in fragmentos}
            registro("paso_verificacion_chequeo",
                     "chequeo=%d %s base=%s" % (
                         chequeos,
                         " ".join("%s=%d" % kv
                                  for kv in conteos.items()),
                         " ".join("%s=%d" % kv for kv in
                                  base_conteo.items())))
            for frag in fragmentos:
                if frag and conteos.get(frag, 0) > \
                        base_conteo.get(frag, 0) and (
                        not nombre_chat
                        or vista.chat_confirmado(nombre_chat)):
                    registro("paso_verificado", frag)
                    _evidencia(pantalla, hwnd, registro,
                               "verificacion", "despues",
                               vista=vista)
                    return True, frag
            if vista.caption() is None and vista.caja_mensaje \
                    and (not nombre_chat
                         or vista.chat_confirmado(nombre_chat)):
                previa_cerrada += 1
                if previa_cerrada >= 2:
                    registro("paso_verificado_previa_cerrada",
                             "vista previa cerrada y caja de "
                             "mensaje de vuelta tras Enter")
                    _evidencia(pantalla, hwnd, registro,
                               "verificacion", "despues",
                               vista=vista)
                    return True, "vista previa cerrada tras enviar"
            else:
                previa_cerrada = 0
            if vista.caption() and intentos_enviar < 4 and (
                    not nombre_chat
                    or vista.chat_confirmado(nombre_chat)
                    or vista.caption()):
                intentos_enviar += 1
                registro("paso_boton_enviar",
                         "la vista previa seguia abierta tras "
                         "Enter, intento %d" % intentos_enviar)
                if intentos_enviar % 2:
                    pantalla.tecla(hwnd, "enter")
                else:
                    fx, fy = ((0.96, 0.94), (0.95, 0.92),
                              (0.97, 0.95))[intentos_enviar // 2 - 1]
                    pantalla.clic(hwnd, vista.ancho * fx,
                                  vista.alto * fy)
                pantalla.dormir(1.0)
        _evidencia(pantalla, hwnd, registro, "verificacion",
                   "fallo", vista=vista)
        # Enter ya se dio: puede haber salido sin verificarse.
        # Marcarlo POSIBLE_DUPLICADO para que ninguna otra vía
        # lo reenvíe a ciegas (idempotencia entre vías).
        return False, ("POSIBLE_DUPLICADO paso verificación: "
                       "adjunté %s y di Enter pero no confirmé "
                       "que saliera; no reenviar por otra vía"
                       % os.path.basename(ruta))
    finally:
        if guardado:
            _restaurar_borrador(pantalla, hwnd, guardado,
                                registro)


def _restaurar_borrador_si_chat(pantalla, hwnd, nombre_chat,
                                guardado, registro):
    """Restaura el borrador solo si el chat exacto sigue abierto
    y la caja está vacía: nunca dejar el borrador de Jose en la
    caja de otro chat ni pegado a otro texto."""
    if not guardado:
        return
    try:
        vista = pantalla.vista(hwnd)
        if not vista.chat_confirmado(nombre_chat):
            registro("paso_borrador_no_restaurado",
                     "caracteres=%d motivo=chat exacto no "
                     "confirmado al restaurar" % len(guardado))
            return
        if vista.borrador():
            registro("paso_borrador_no_restaurado",
                     "caracteres=%d motivo=la caja no quedó "
                     "vacía" % len(guardado))
            return
    except Exception as e:
        registro("paso_borrador_no_restaurado",
                 "caracteres=%d motivo=%s: %s"
                 % (len(guardado), type(e).__name__, e))
        return
    _restaurar_borrador(pantalla, hwnd, guardado, registro)


def _enviar_texto(pantalla, hwnd, nombre_chat, texto, registro):
    """Escribe un mensaje de texto en el chat exacto ya abierto
    y verifica que apareció como burbuja nueva. (ok, detalle).

    Jose 2026-12-17: tras mandar el diagnóstico, escribir el
    número de versión en el mismo chat. Solo con el encabezado
    exacto confirmado antes de teclear y antes de Enter (jamás
    a otro chat). Si hay borrador de Jose en la caja se aparta
    (cortar-guardar) y se restaura al final, salga o no el
    texto; si no se puede apartar, no se escribe nada para no
    mandar su borrador. Antes de Enter se comprueba por OCR
    que en la caja está SOLO este texto."""
    guardado = None
    apartado = False
    try:
        vista = pantalla.vista(hwnd)
        _evidencia(pantalla, hwnd, registro, "version_texto",
                   "antes", vista=vista)
        if not vista.chat_confirmado(nombre_chat):
            registro("paso_version_texto_fallo",
                     "encabezado exacto «%s» no confirmado; "
                     "no escribí nada" % nombre_chat)
            return False, ("no confirmé el encabezado exacto "
                           "«%s»; no escribí la versión en "
                           "ningún chat" % nombre_chat)
        base = vista.contar_fuera_de_caja(texto)
        registro("paso_version_texto_inicio",
                 "texto=«%s» base_en_chat=%d" % (texto, base))
        borrador = vista.borrador()
        if borrador:
            registro("paso_version_texto_borrador",
                     "caracteres_ocr=%d nota=aparto el borrador "
                     "de Jose y lo restauro al terminar"
                     % len(borrador))
            guardado = _cortar_borrador(
                pantalla, hwnd, vista, borrador, registro)
            apartado = True
            vista = pantalla.vista(hwnd)
            if vista.borrador():
                # No se apartó: su borrador sigue en la caja.
                # No teclear encima ni Enter: se quedaría
                # mezclado y podría mandarse el suyo.
                apartado = False
                registro("paso_version_texto_fallo",
                         "el borrador no se pudo apartar; no "
                         "escribí la versión para no mandar "
                         "el borrador de Jose")
                return False, ("tu borrador sigue en la caja y "
                               "no lo pude apartar; no escribí "
                               "la versión para no mandarlo")
        cx, cy = vista.centro_caja()
        pantalla.clic(hwnd, cx, cy)
        pantalla.dormir(0.3)
        pantalla.escribir(hwnd, texto)
        pantalla.dormir(0.3)
        vista = pantalla.vista(hwnd)
        region = " ".join(
            _norm(l.get("texto"))
            for l in vista.lineas_region_caja())
        if not vista.chat_confirmado(nombre_chat) or \
                _norm(texto) not in region or \
                len(region) > len(_norm(texto)) + 14:
            # En la caja no está solo este texto (o el chat ya
            # no es el exacto): no dar Enter. Limpiar solo si
            # la caja contiene exactamente lo tecleado.
            if region == _norm(texto):
                pantalla.tecla(hwnd, "ctrl+a")
                pantalla.tecla(hwnd, "backspace")
                pantalla.dormir(0.3)
            registro("paso_version_texto_fallo",
                     "antes de Enter no confirmé solo «%s» en "
                     "la caja del chat exacto; no di Enter"
                     % texto)
            _evidencia(pantalla, hwnd, registro,
                       "version_texto", "fallo")
            return False, ("escribí «%s» pero no confirmé que "
                           "estuviera solo en la caja del chat "
                           "exacto; no di Enter" % texto)
        registro("paso_version_texto_enter", texto)
        pantalla.tecla(hwnd, "enter")
        for chequeo in range(14):
            pantalla.dormir(1.4)
            vista = pantalla.vista(hwnd)
            conteo = vista.contar_fuera_de_caja(texto)
            registro("paso_version_texto_chequeo",
                     "chequeo=%d en_chat=%d base=%d"
                     % (chequeo + 1, conteo, base))
            if conteo > base and vista.chat_confirmado(
                    nombre_chat):
                registro("paso_version_texto_ok", texto)
                _evidencia(pantalla, hwnd, registro,
                           "version_texto", "despues",
                           vista=vista)
                return True, texto
            region = " ".join(
                _norm(l.get("texto"))
                for l in vista.lineas_region_caja())
            if chequeo in (3, 7) and region == _norm(texto) \
                    and vista.chat_confirmado(nombre_chat):
                # Sigue en la caja del chat exacto: Enter otra
                # vez (si ya hubiera salido, la caja estaría
                # vacía y no se repite).
                registro("paso_version_texto_reenter",
                         "seguía en la caja, chequeo=%d"
                         % (chequeo + 1))
                pantalla.tecla(hwnd, "enter")
        # No verificado: si el texto sigue solo en la caja, se
        # limpia para que no salga duplicado si Jose da Enter.
        vista = pantalla.vista(hwnd)
        region = " ".join(
            _norm(l.get("texto"))
            for l in vista.lineas_region_caja())
        if region == _norm(texto) and \
                vista.chat_confirmado(nombre_chat):
            pantalla.tecla(hwnd, "ctrl+a")
            pantalla.tecla(hwnd, "backspace")
            pantalla.dormir(0.3)
        registro("paso_version_texto_fallo",
                 "no confirmé que «%s» apareciera en el chat"
                 % texto)
        _evidencia(pantalla, hwnd, registro, "version_texto",
                   "fallo", vista=vista)
        return False, ("no confirmé que «%s» apareciera en "
                       "el chat" % texto)
    finally:
        if apartado and guardado:
            _restaurar_borrador_si_chat(
                pantalla, hwnd, nombre_chat, guardado, registro)


def enviar_en_ventana_abierta(pantalla, nombre_chat, ruta_zip,
                              mensaje, ruta_imagen=None,
                              mensaje_imagen=None, registro=None,
                              captura_ruta=None,
                              mensaje_version=None):
    """Usa la ventana de Chrome ya abierta con WhatsApp Web.
    Devuelve (resultado, detalle) como el resto del envío:
    ok / qr / chat_no_encontrado / fallo."""
    def _reg(via, detalle=""):
        if registro:
            try:
                registro(via, detalle)
            except Exception:
                pass
    ventanas = pantalla.ventanas()
    if not ventanas:
        return "fallo", ("no vi ninguna ventana de Chrome abierta "
                         "para usarla")
    # Primero la que ya dice WhatsApp en el título.
    ventanas.sort(key=lambda v: 0 if "whatsapp" in
                  _norm(v.get("titulo")) else 1)
    hwnd_wa = None
    for ventana in ventanas[:3]:
        hwnd = ventana["hwnd"]
        if not pantalla.traer(hwnd):
            continue
        vista = pantalla.vista(hwnd)
        _reg("paso_ventana_chrome",
             "titulo=%s buscador=%s caja=%s qr=%s lineas_ocr=%d "
             "borrador=%s lineas_region_caja=%d"
             % (ventana.get("titulo", "")[:60],
                bool(vista.buscador), bool(vista.caja_mensaje),
                vista.es_qr, len(vista.lineas),
                bool(vista.borrador()),
                len(vista.lineas_region_caja())))
        _evidencia(pantalla, hwnd, _reg, "ventana_chrome",
                   "despues", vista=vista)
        if vista.es_whatsapp:
            hwnd_wa = hwnd
            break
        if "whatsapp" in _norm(ventana.get("titulo")):
            # El título dice WhatsApp: no recorrer pestañas
            # alejándome; el OCR no lo reconoció y eso se
            # registra con captura de fallo.
            _reg("paso_ocr_no_reconocio_whatsapp",
                 "titulo WhatsApp pero OCR sin buscador/caja")
            hwnd_wa = hwnd
            break
        # Otra pestaña al frente: recorrer pestañas con Ctrl+Tab
        # (sin abrir ninguna) hasta dar con WhatsApp Web.
        titulo_inicial = pantalla.titulo(hwnd)
        pasos_tab = 0
        for _ in range(12):
            pantalla.tecla(hwnd, "ctrl+tab"); pasos_tab += 1
            pantalla.dormir(0.8)
            vista = pantalla.vista(hwnd)
            if vista.es_whatsapp:
                hwnd_wa = hwnd
                pantalla._pasos_tab_restaurar = pasos_tab
                pantalla._titulo_tab_inicial = titulo_inicial
                break
            if pantalla.titulo(hwnd) == titulo_inicial:
                break  # dio la vuelta completa: no está
        if hwnd_wa:
            break
    if not hwnd_wa:
        if captura_ruta and ventanas:
            try:
                pantalla.captura_fallo(
                    ventanas[0]["hwnd"], captura_ruta,
                    motivo="paso pestaña: no encontre WhatsApp "
                           "Web en la ventana de Chrome abierta")
            except Exception:
                pass
        return "fallo", ("paso pestaña: tu Chrome está abierto "
                         "pero no encontré la pestaña de WhatsApp "
                         "Web en esa ventana; no abrí otra ni "
                         "mandé nada")
    _reg("ventana_chrome_abierta", pantalla.titulo(hwnd_wa))
    try:
        return _enviar_en_ventana_inner(pantalla, hwnd_wa, nombre_chat,
                                        ruta_zip, mensaje, ruta_imagen,
                                        mensaje_imagen, _reg, captura_ruta,
                                        mensaje_version)
    finally:
        pasos = getattr(pantalla, "_pasos_tab_restaurar", 0)
        if pasos:
            try:
                for _ in range(pasos):
                    pantalla.tecla(hwnd_wa, "ctrl+shift+tab")
                    pantalla.dormir(0.4)
                _reg("ventana_pestana_restaurada",
                     pantalla.titulo(hwnd_wa))
            except Exception:
                pass
            pantalla._pasos_tab_restaurar = 0

def _enviar_en_ventana_inner(pantalla, hwnd_wa, nombre_chat, ruta_zip,
                             mensaje, ruta_imagen, mensaje_imagen,
                             _reg, captura_ruta, mensaje_version=None):
    fallo, _vista = _abrir_chat_exacto(pantalla, hwnd_wa,
                                       nombre_chat, _reg)
    if fallo is not None:
        if captura_ruta:
            try:
                pantalla.captura_fallo(
                    hwnd_wa, captura_ruta,
                    motivo="paso abrir chat: %s" % (fallo,))
            except Exception:
                pass
        return fallo
    ok, detalle = _enviar_archivo(pantalla, hwnd_wa, ruta_zip,
                                  mensaje, False, _reg,
                                  nombre_chat=nombre_chat)
    if not ok and str(detalle).startswith("POSIBLE_DUPLICADO"):
        return "fallo_posible_duplicado", detalle
    if not ok:
        if captura_ruta:
            try:
                pantalla.captura_fallo(
                    hwnd_wa, captura_ruta,
                    motivo="paso enviar archivo: %s" % detalle)
            except Exception:
                pass
        return "fallo", detalle
    # Jose 2026-12-17: zip ya verificado en el chat -> escribir
    # el número de versión como mensaje de texto en el mismo
    # chat exacto. Si el texto falla se registra, pero el zip
    # ya mandado sigue contando como mandado (nunca «fallo»).
    if mensaje_version:
        try:
            ok_txt, det_txt = _enviar_texto(
                pantalla, hwnd_wa, nombre_chat,
                mensaje_version, _reg)
        except Exception as e:
            ok_txt, det_txt = False, "%s: %s" % (
                type(e).__name__, e)
            _reg("paso_version_texto_fallo", det_txt)
        if ok_txt:
            detalle += " + versión escrita «%s»" % mensaje_version
        else:
            detalle += (" (el zip sí salió; no pude escribir "
                        "la versión: %s)" % det_txt)
    if ruta_imagen and os.path.exists(ruta_imagen):
        try:
            ok_img, det_img = _enviar_archivo(
                pantalla, hwnd_wa, ruta_imagen,
                mensaje_imagen or "captura de pantalla de mi PC",
                True, _reg, nombre_chat=nombre_chat)
        except Exception as e:
            ok_img, det_img = False, str(e)
        if ok_img:
            detalle += " + captura de pantalla"
        else:
            detalle += " (la captura no salió: %s)" % det_img
    return "ok", "en tu WhatsApp ya abierto: " + detalle


# ----------------------------------------------------------------
# Pantalla real en Windows: Win32 (ctypes) + mss + OCR de Windows
# ----------------------------------------------------------------

_SCRIPT_OCR = r"""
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
  $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('es-MX'))
  if ($null -eq $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('en-US')) }
  if ($null -eq $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
  if ($null -eq $engine) { Write-Output '__OCR_NO_DISPONIBLE__'; exit 2 }
  $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
  $lineas = @()
  foreach ($linea in $result.Lines) {
    $x = 1e9; $y = 1e9; $x2 = 0; $y2 = 0
    foreach ($palabra in $linea.Words) {
      $r = $palabra.BoundingRect
      if ($r.X -lt $x) { $x = $r.X }
      if ($r.Y -lt $y) { $y = $r.Y }
      if ($r.X + $r.Width -gt $x2) { $x2 = $r.X + $r.Width }
      if ($r.Y + $r.Height -gt $y2) { $y2 = $r.Y + $r.Height }
    }
    $lineas += [pscustomobject]@{ texto = $linea.Text; x = $x; y = $y; w = ($x2 - $x); h = ($y2 - $y) }
  }
  Write-Output (ConvertTo-Json -InputObject @($lineas) -Compress)
} catch {
  Write-Output '__OCR_NO_DISPONIBLE__'; exit 3
}
"""


def _declarar_prototipos(user32, kernel32, ctypes):
    """Prototipos Win32 con handles/punteros de 64 bits.

    diag-a156: pegar_archivo devolvía False en 0.08 s, dos
    veces, sin llegar a Ctrl+V. Sin argtypes/restype, ctypes
    trata los retornos como int de 32 bits: el handle de
    GlobalAlloc/GlobalLock quedaba truncado y SetClipboardData
    rechazaba el CF_HDROP. Lo mismo truncaba hwnd y handles
    en el resto de la pantalla. Declarar todo lo que se usa.
    """
    from ctypes import wintypes
    H = wintypes.HANDLE
    P = ctypes.c_void_p
    B = wintypes.BOOL
    U = wintypes.UINT
    D = wintypes.DWORD
    def decl(dll, nombre, resto, args):
        fn = getattr(dll, nombre)
        fn.restype = resto
        fn.argtypes = args
    decl(user32, "OpenClipboard", B, [wintypes.HWND])
    decl(user32, "CloseClipboard", B, [])
    decl(user32, "EmptyClipboard", B, [])
    decl(user32, "SetClipboardData", H, [U, H])
    decl(user32, "GetClipboardData", H, [U])
    decl(user32, "IsClipboardFormatAvailable", B, [U])
    decl(kernel32, "GlobalAlloc", H, [U, ctypes.c_size_t])
    decl(kernel32, "GlobalLock", P, [H])
    decl(kernel32, "GlobalUnlock", B, [H])
    decl(kernel32, "GlobalFree", H, [H])
    decl(kernel32, "GetLastError", D, [])
    decl(kernel32, "OpenProcess", H, [D, B, D])
    decl(kernel32, "CloseHandle", B, [H])
    decl(user32, "GetWindowThreadProcessId", D,
         [wintypes.HWND, ctypes.POINTER(D)])
    decl(user32, "IsWindowVisible", B, [wintypes.HWND])
    decl(user32, "GetClassNameW", ctypes.c_int,
         [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int])
    decl(user32, "GetWindowTextW", ctypes.c_int,
         [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int])
    decl(user32, "GetWindowRect", B,
         [wintypes.HWND, ctypes.POINTER(wintypes.RECT)])
    decl(user32, "SetCursorPos", B,
         [ctypes.c_int, ctypes.c_int])
    decl(user32, "mouse_event", None,
         [D, D, D, D, ctypes.c_size_t])
    decl(user32, "keybd_event", None,
         [wintypes.BYTE, wintypes.BYTE, D, ctypes.c_size_t])
    decl(user32, "SendInput", U, [U, P, ctypes.c_int])
    decl(user32, "GetForegroundWindow", wintypes.HWND, [])
    decl(user32, "SetForegroundWindow", B, [wintypes.HWND])
    decl(user32, "ShowWindow", B, [wintypes.HWND, ctypes.c_int])
    decl(user32, "BringWindowToTop", B, [wintypes.HWND])
    decl(user32, "IsIconic", B, [wintypes.HWND])
    decl(user32, "EnumWindows", B, [ctypes.c_void_p, wintypes.LPARAM])
    decl(user32, "AttachThreadInput", B, [D, D, B])
    decl(kernel32, "GetCurrentThreadId", D, [])
    decl(kernel32, "QueryFullProcessImageNameW", B,
         [H, D, wintypes.LPWSTR, ctypes.POINTER(D)])


class PantallaWindows:
    """Ventana de Chrome ya abierta, automatizada por pantalla."""

    def __init__(self):
        import ctypes
        self.ctypes = ctypes
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32",
                                      use_last_error=True)
        _declarar_prototipos(self.user32, self.kernel32, ctypes)
        self.ultimo_error_pegar = None
        self._rects = {}
        self._portapapeles_texto = None
        self._portapapeles_archivos = None
        self._portapapeles_guardado = False
        # Recopilación del envío: carpeta de capturas por paso
        # (la pone whatsapp_envio junto a la captura de fallo,
        # para que entren al siguiente diagnóstico).
        self.evidencia_dir = None
        self._paso_capturas = 0
        self._paso_capturas_descartadas = 0

    # -- ventanas -------------------------------------------------
    def _proceso_es_chrome(self, hwnd):
        from ctypes import wintypes
        pid = wintypes.DWORD(0)
        self.user32.GetWindowThreadProcessId(
            hwnd, self.ctypes.byref(pid))
        if not pid.value or pid.value == os.getpid():
            return False
        handle = self.kernel32.OpenProcess(0x1000, False, pid.value)
        if not handle:
            return False
        try:
            buf = self.ctypes.create_unicode_buffer(1024)
            tam = wintypes.DWORD(1024)
            if not self.kernel32.QueryFullProcessImageNameW(
                    handle, 0, buf, self.ctypes.byref(tam)):
                return False
            return os.path.basename(buf.value).lower() == "chrome.exe"
        finally:
            self.kernel32.CloseHandle(handle)

    def ventanas(self):
        from ctypes import wintypes
        encontradas = []

        def _cb(hwnd, _extra):
            try:
                if not self.user32.IsWindowVisible(hwnd):
                    return True
                clase = self.ctypes.create_unicode_buffer(128)
                self.user32.GetClassNameW(hwnd, clase, 128)
                if not clase.value.startswith("Chrome_WidgetWin"):
                    return True
                titulo = self.titulo(hwnd)
                if not titulo:
                    return True
                rect = wintypes.RECT()
                self.user32.GetWindowRect(
                    hwnd, self.ctypes.byref(rect))
                ancho = rect.right - rect.left
                alto = rect.bottom - rect.top
                if ancho < 400 or alto < 300:
                    return True
                if not self._proceso_es_chrome(hwnd):
                    return True
                encontradas.append({
                    "hwnd": hwnd, "titulo": titulo,
                    "rect": (rect.left, rect.top, ancho, alto)})
            except Exception:
                pass
            return True

        tipo_cb = self.ctypes.WINFUNCTYPE(
            wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        self.user32.EnumWindows(tipo_cb(_cb), 0)
        return encontradas

    def titulo(self, hwnd):
        buf = self.ctypes.create_unicode_buffer(512)
        self.user32.GetWindowTextW(hwnd, buf, 512)
        return buf.value or ""

    def _rect(self, hwnd):
        from ctypes import wintypes
        rect = wintypes.RECT()
        self.user32.GetWindowRect(hwnd, self.ctypes.byref(rect))
        return (rect.left, rect.top,
                rect.right - rect.left, rect.bottom - rect.top)

    def traer(self, hwnd):
        """Trae ESA ventana al frente y verifica el foco (misma
        técnica que traer IdleOn al frente)."""
        for intento in range(1, 4):
            if self.user32.GetForegroundWindow() == hwnd:
                return True
            if self.user32.IsIconic(hwnd):
                self.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            else:
                self.user32.ShowWindow(hwnd, 5)  # SW_SHOW
            self.user32.BringWindowToTop(hwnd)
            if intento == 2:
                fg = self.user32.GetForegroundWindow()
                hilo_fg = self.user32.GetWindowThreadProcessId(
                    fg, None) if fg else 0
                hilo_mio = self.kernel32.GetCurrentThreadId()
                if hilo_fg and hilo_fg != hilo_mio:
                    self.user32.AttachThreadInput(
                        hilo_mio, hilo_fg, True)
                    self.user32.SetForegroundWindow(hwnd)
                    self.user32.AttachThreadInput(
                        hilo_mio, hilo_fg, False)
            elif intento == 3:
                self.user32.keybd_event(0x12, 0, 0, 0)  # Alt
                self.user32.SetForegroundWindow(hwnd)
                self.user32.keybd_event(0x12, 0, 2, 0)
            else:
                self.user32.SetForegroundWindow(hwnd)
            time.sleep(0.25)
        return self.user32.GetForegroundWindow() == hwnd

    # -- captura + OCR --------------------------------------------
    def _capturar(self, rect):
        import mss
        import numpy as np
        from PIL import Image
        x, y, ancho, alto = [int(v) for v in rect]
        with getattr(mss, "MSS", mss.mss)() as sct:
            # Escritorio virtual completo (monitors[0]), no
            # solo el primario: con Chrome en el segundo
            # monitor el recorte salía desplazado y los clics
            # caían corridos respecto al OCR.
            mon = sct.monitors[0]
            x = max(mon["left"], x)
            y = max(mon["top"], y)
            ancho = min(ancho, mon["left"] + mon["width"] - x)
            alto = min(alto, mon["top"] + mon["height"] - y)
            img = np.array(sct.grab(
                {"left": x, "top": y, "width": ancho,
                 "height": alto}))[:, :, :3][:, :, ::-1]
        return Image.fromarray(np.ascontiguousarray(img)), (x, y)

    def _ocr_imagen(self, img):
        """Líneas OCR con posición, en coordenadas de la imagen."""
        import json as _json
        import tempfile
        escala = 2
        grande = img.resize((img.width * escala,
                             img.height * escala))
        ruta = os.path.join(tempfile.gettempdir(),
                            "idleon-whatsapp-ocr.png")
        grande.save(ruta)
        entorno = dict(os.environ)
        entorno["IDLEON_OCR_RUTA"] = ruta
        kw = {}
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            kw["creationflags"] = subprocess.CREATE_NO_WINDOW
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-Command", _SCRIPT_OCR],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=20, env=entorno, **kw)
        salida = (proc.stdout or "").strip()
        if not salida or salida.startswith("__OCR_NO_DISPONIBLE__"):
            raise RuntimeError("OCR de Windows no disponible")
        datos = _json.loads(salida)
        if isinstance(datos, dict):
            datos = [datos]
        lineas = []
        for d in datos or []:
            lineas.append({
                "texto": d.get("texto") or "",
                "x": float(d.get("x") or 0) / escala,
                "y": float(d.get("y") or 0) / escala,
                "w": float(d.get("w") or 0) / escala,
                "h": float(d.get("h") or 0) / escala})
        return lineas

    def vista(self, hwnd):
        rect = self._rect(hwnd)
        img, origen = self._capturar(rect)
        # Si la ventana está parcialmente fuera de pantalla,
        # el origen real del recorte manda: rect guardado =
        # origen + tamaño de la imagen, y el OCR se desplaza
        # a coordenadas de ventana.
        self._rects[hwnd] = (origen[0], origen[1],
                             img.width, img.height)
        lineas = self._ocr_imagen(img)
        for linea in lineas:
            linea["x"] += origen[0] - rect[0]
            linea["y"] += origen[1] - rect[1]
        return _Vista(lineas, rect[2], rect[3])

    def ocr_todo(self):
        import mss
        with getattr(mss, "MSS", mss.mss)() as sct:
            mon = sct.monitors[1]
        rect = (mon["left"], mon["top"], mon["width"],
                mon["height"])
        img, (ox, oy) = self._capturar(rect)
        lineas = self._ocr_imagen(img)
        for linea in lineas:
            linea["x"] += ox
            linea["y"] += oy
        return lineas

    def captura_fallo(self, hwnd, ruta, motivo=""):
        """Captura de la ventana TAL COMO QUEDO al fallar el
        envio (Jose: bien sacada, que se vea donde se quedo).
        Resolucion real, banda con motivo/hora arriba, lista de
        chats difuminada por privacidad pero el chat destino
        (encabezado a la derecha) visible."""
        from PIL import Image, ImageDraw, ImageFilter, ImageFont
        rect = self._rect(hwnd)
        img, _ = self._capturar(rect)
        img = img.convert("RGB")
        w, h = img.size
        # Solo la lista de chats (izquierda, bajo la barra
        # superior): el encabezado del chat destino se lee.
        x1, y0 = int(w * 0.42), min(90, int(h * 0.12))
        if x1 > 40 and h - y0 > 40:
            zona = img.crop((0, y0, x1, h)).filter(
                ImageFilter.GaussianBlur(18))
            img.paste(zona, (0, y0))
        try:
            fuente = ImageFont.truetype(
                "C:/Windows/Fonts/arialbd.ttf",
                max(20, int(w / 48)))
            fuente2 = ImageFont.truetype(
                "C:/Windows/Fonts/arialbd.ttf",
                max(17, int(w / 62)))
        except Exception:
            fuente = fuente2 = ImageFont.load_default()
        alto = getattr(fuente, "size", 20) + \
            getattr(fuente2, "size", 17) + 26
        lienzo = Image.new("RGB", (w, h + alto), (24, 24, 28))
        dibujo = ImageDraw.Draw(lienzo)
        dibujo.text((12, 6), "FALLO ENVIO WHATSAPP",
                    font=fuente, fill=(255, 220, 120))
        dibujo.text(
            (12, getattr(fuente, "size", 20) + 12),
            ("%s | %s" % (datetime.datetime.now().strftime(
                "%Y-%m-%d %H:%M:%S"), motivo))[:130],
            font=fuente2, fill=(235, 235, 235))
        lienzo.paste(img, (0, alto))
        lienzo.save(ruta, quality=92)

    def captura_paso(self, hwnd, paso, fase):
        """Captura de un paso del envío (antes/después), lista
        de chats difuminada, máx 1280 de ancho y 30 por envío;
        el resto se cuenta como descartado. Devuelve el nombre
        del archivo o None."""
        if not self.evidencia_dir:
            return None
        if self._paso_capturas >= 30:
            self._paso_capturas_descartadas += 1
            return None
        from PIL import Image, ImageFilter
        rect = self._rect(hwnd)
        img, _ = self._capturar(rect)
        img = img.convert("RGB")
        w, h = img.size
        x1, y0 = int(w * 0.42), min(90, int(h * 0.12))
        if x1 > 40 and h - y0 > 40:
            zona = img.crop((0, y0, x1, h)).filter(
                ImageFilter.GaussianBlur(18))
            img.paste(zona, (0, y0))
        if w > 1280:
            img = img.resize((1280, int(h * 1280 / w)))
        self._paso_capturas += 1
        nombre = "whatsapp-paso-%s-%02d-%s-%s.jpg" % (
            datetime.datetime.now().strftime("%Y%m%d-%H%M%S"),
            self._paso_capturas,
            re.sub(r"[^a-z0-9]+", "-", str(paso).lower()),
            re.sub(r"[^a-z0-9]+", "-", str(fase).lower()))
        os.makedirs(self.evidencia_dir, exist_ok=True)
        img.save(os.path.join(self.evidencia_dir, nombre),
                 quality=80)
        return nombre

    def portapapeles_info(self):
        """Portapapeles solo tipo/tamaño, sin contenido privado:
        formatos presentes, caracteres de texto y n.º de
        archivos (nunca el texto ni las rutas)."""
        formatos = []
        info = {}
        try:
            for fmt, nombre in ((13, "texto_unicode"),
                                (1, "texto"), (15, "archivos"),
                                (8, "imagen_dib")):
                if self.user32.IsClipboardFormatAvailable(fmt):
                    formatos.append(nombre)
            info["formatos"] = formatos
            texto = self.leer_portapapeles_texto()
            if texto is not None:
                info["texto_caracteres"] = len(texto)
            if "archivos" in formatos and \
                    self.user32.OpenClipboard(None):
                try:
                    handle = self.user32.GetClipboardData(15)
                    ptr = self.kernel32.GlobalLock(handle) \
                        if handle else None
                    if ptr:
                        crudo = self.ctypes.string_at(ptr, 65536)
                        rutas = crudo[20:].decode(
                            "utf-16-le", "ignore")
                        info["archivos"] = len(
                            [r for r in rutas.split("\x00") if r])
                        self.kernel32.GlobalUnlock(handle)
                finally:
                    self.user32.CloseClipboard()
        except Exception:
            pass
        return info

    def leer_portapapeles_texto(self):
        """Texto del portapapeles (para guardar/restaurar el
        borrador cortado). No se registra su contenido."""
        try:
            if not self.user32.IsClipboardFormatAvailable(13):
                return None
            if not self.user32.OpenClipboard(None):
                return None
            try:
                handle = self.user32.GetClipboardData(13)
                if not handle:
                    return None
                ptr = self.kernel32.GlobalLock(handle)
                if not ptr:
                    return None
                texto = self.ctypes.wstring_at(ptr)
                self.kernel32.GlobalUnlock(handle)
                return texto
            finally:
                self.user32.CloseClipboard()
        except Exception:
            return None

    # -- mouse y teclado ------------------------------------------
    def clic_abs(self, x, y):
        self.user32.SetCursorPos(int(x), int(y))
        time.sleep(0.12)
        self.user32.mouse_event(0x0002, 0, 0, 0, 0)  # izquierdo baja
        time.sleep(0.06)
        self.user32.mouse_event(0x0004, 0, 0, 0, 0)  # sube
        time.sleep(0.15)

    def _asegurar_foco(self, hwnd):
        """La ventana destino al frente antes de teclear/
        clicar: sin esto las teclas iban a lo que tuviera el
        foco (juego, otra app) si Jose cambiaba de ventana."""
        try:
            if self.user32.GetForegroundWindow() != hwnd:
                return self.traer(hwnd)
            return True
        except Exception:
            return False

    def clic(self, hwnd, x, y):
        # Rect fresco, no el cacheado de la última vista: la
        # ventana pudo moverse entre el OCR y el clic.
        self._asegurar_foco(hwnd)
        rect = self._rect(hwnd)
        self._rects[hwnd] = rect
        self.clic_abs(rect[0] + x, rect[1] + y)

    def _tecla_vk(self, vk, subir=False):
        self.user32.keybd_event(vk, 0, 2 if subir else 0, 0)

    def tecla(self, hwnd, combo):
        self._asegurar_foco(hwnd)
        vks = {"ctrl": 0x11, "shift": 0x10, "tab": 0x09, "esc": 0x1B,
               "backspace": 0x08,
               "enter": 0x0D, "a": 0x41, "v": 0x56,
               "x": 0x58, "c": 0x43}
        partes = combo.lower().split("+")
        for parte in partes:
            self._tecla_vk(vks[parte])
            time.sleep(0.05)
        for parte in reversed(partes):
            self._tecla_vk(vks[parte], subir=True)
            time.sleep(0.05)

    def escribir(self, hwnd, texto):
        """Texto Unicode por SendInput (acentos incluidos)."""
        self._asegurar_foco(hwnd)
        ctypes = self.ctypes

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", ctypes.c_ushort),
                        ("wScan", ctypes.c_ushort),
                        ("dwFlags", ctypes.c_ulong),
                        ("time", ctypes.c_ulong),
                        ("dwExtraInfo", ctypes.POINTER(
                            ctypes.c_ulong))]

        class _U(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT),
                        ("relleno", ctypes.c_byte * 32)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", ctypes.c_ulong), ("u", _U)]

        for caracter in str(texto):
            for subir in (False, True):
                entrada = INPUT()
                entrada.type = 1  # INPUT_KEYBOARD
                entrada.u.ki.wVk = 0
                entrada.u.ki.wScan = ord(caracter)
                entrada.u.ki.dwFlags = 0x0004 | (0x0002 if subir
                                                 else 0)
                self.user32.SendInput(
                    1, ctypes.byref(entrada),
                    ctypes.sizeof(INPUT))
            time.sleep(0.012)

    def dormir(self, segundos):
        time.sleep(segundos)

    # -- portapapeles: pegar el archivo ---------------------------
    def _guardar_portapapeles(self):
        if self._portapapeles_guardado:
            return
        self._portapapeles_guardado = True
        self._portapapeles_texto = None
        self._portapapeles_archivos = None
        try:
            if self.user32.OpenClipboard(None):
                try:
                    if self.user32.IsClipboardFormatAvailable(15):
                        handle = self.user32.GetClipboardData(15)
                        ptr = self.kernel32.GlobalLock(handle) if handle else None
                        if ptr:
                            # DROPFILES: cabecera 20 bytes + rutas UTF-16
                            crudo = self.ctypes.string_at(ptr, 65536)
                            rutas = crudo[20:].decode("utf-16-le", "ignore")
                            self._portapapeles_archivos = [
                                r for r in rutas.split("\x00") if r]
                            self.kernel32.GlobalUnlock(handle)
                finally:
                    self.user32.CloseClipboard()
            if self.user32.IsClipboardFormatAvailable(13) and \
                    self.user32.OpenClipboard(None):
                try:
                    handle = self.user32.GetClipboardData(13)
                    if handle:
                        ptr = self.kernel32.GlobalLock(handle)
                        if ptr:
                            self._portapapeles_texto = \
                                self.ctypes.wstring_at(ptr)
                            self.kernel32.GlobalUnlock(handle)
                finally:
                    self.user32.CloseClipboard()
        except Exception:
            pass

    def restaurar_portapapeles(self):
        """Deja el portapapeles como estaba (texto de Jose)."""
        if not self._portapapeles_guardado:
            return
        try:
            if not self.user32.OpenClipboard(None):
                return
            try:
                self.user32.EmptyClipboard()
                if self._portapapeles_archivos:
                    cabecera = (20).to_bytes(4, "little") + b"\x00" * 8 + (0).to_bytes(4, "little") + (1).to_bytes(4, "little")
                    datos = cabecera + "\x00".join(self._portapapeles_archivos).encode("utf-16-le") + b"\x00\x00\x00\x00"
                    handle = self.kernel32.GlobalAlloc(0x0042, len(datos))
                    ptr = self.kernel32.GlobalLock(handle)
                    self.ctypes.memmove(ptr, datos, len(datos))
                    self.kernel32.GlobalUnlock(handle)
                    self.user32.SetClipboardData(15, handle)
                elif self._portapapeles_texto:
                    datos = (self._portapapeles_texto
                             .encode("utf-16-le") + b"\x00\x00")
                    handle = self.kernel32.GlobalAlloc(
                        0x0042, len(datos))
                    ptr = self.kernel32.GlobalLock(handle)
                    self.ctypes.memmove(ptr, datos, len(datos))
                    self.kernel32.GlobalUnlock(handle)
                    self.user32.SetClipboardData(13, handle)
            finally:
                self.user32.CloseClipboard()
        except Exception:
            pass
        self._portapapeles_guardado = False

    def pegar_archivo(self, hwnd, ruta):
        """Archivo al portapapeles (CF_HDROP, como copiar en el
        Explorador) y Ctrl+V en el chat: WhatsApp Web abre la
        vista previa del adjunto. Si algo falla, el paso y el
        código de Windows quedan en ultimo_error_pegar para el
        diagnóstico (diag-a156: fallaba en silencio)."""
        self.ultimo_error_pegar = None
        self._guardar_portapapeles()
        try:
            ruta_abs = os.path.abspath(ruta)
            if not os.path.exists(ruta_abs):
                self.ultimo_error_pegar = "no existe %s" % ruta_abs
                return False
            # DROPFILES: pFiles=20, pt, fNC, fWide=1 + ruta UTF-16
            cabecera = (20).to_bytes(4, "little") + b"\x00" * 8 \
                + (0).to_bytes(4, "little") \
                + (1).to_bytes(4, "little")
            datos = cabecera + ruta_abs.encode("utf-16-le") \
                + b"\x00\x00\x00\x00"
            abierto = False
            for _ in range(10):  # portapapeles ocupado: reintentar
                if self.user32.OpenClipboard(None):
                    abierto = True
                    break
                time.sleep(0.15)
            if not abierto:
                self.ultimo_error_pegar = (
                    "OpenClipboard error %d"
                    % self.kernel32.GetLastError())
                return False
            try:
                self.user32.EmptyClipboard()
                handle = self.kernel32.GlobalAlloc(0x0042,
                                                   len(datos))
                if not handle:
                    self.ultimo_error_pegar = (
                        "GlobalAlloc error %d"
                        % self.kernel32.GetLastError())
                    return False
                ptr = self.kernel32.GlobalLock(handle)
                if not ptr:
                    self.ultimo_error_pegar = (
                        "GlobalLock error %d"
                        % self.kernel32.GetLastError())
                    self.kernel32.GlobalFree(handle)
                    return False
                self.ctypes.memmove(ptr, datos, len(datos))
                self.kernel32.GlobalUnlock(handle)
                if not self.user32.SetClipboardData(15, handle):
                    self.ultimo_error_pegar = (
                        "SetClipboardData(CF_HDROP) error %d"
                        % self.kernel32.GetLastError())
                    self.kernel32.GlobalFree(handle)
                    return False
                if not self.user32.IsClipboardFormatAvailable(15):
                    self.ultimo_error_pegar = (
                        "CF_HDROP no quedó en el portapapeles")
                    return False
            finally:
                self.user32.CloseClipboard()
            self.tecla(hwnd, "ctrl+v")
            return True
        except Exception as e:
            self.ultimo_error_pegar = "%s: %s" % (
                type(e).__name__, e)
            return False
