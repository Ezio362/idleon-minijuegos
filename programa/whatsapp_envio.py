"""Envío del diagnóstico por WhatsApp Web desde la PC de Jose.

Jose 2026-12-17: «usaras el whatsapp web de mi pc por medio del
programa», «mi whatsapp web ya tiene la sesion iniciada», «si la
ventana de WhatsApp web ya está abierta que no abra una nueva y
que la abra en Chrome, que no use explorer» y «no puede usar la
que ya esta abierta?». Solo Chrome, nunca Edge/Explorer:
  1. Si ya hay una pestaña de WhatsApp Web abierta en Chrome
     (CDP 9222/9223/9333), reutilizar ESA misma pestaña y
     traerla al frente; no abrir ventana ni pestaña nueva.
  2. Si Chrome está abierto sin depuración, usar ESA ventana ya
     abierta por pantalla (whatsapp_ventana: traerla al frente,
     OCR de Windows, chat exacto, pegar el archivo o botón
     adjuntar, enviar y verificar). No se pide cerrarla.
  3. Si Chrome está cerrado, abrirlo con su perfil REAL
     (User Data), donde ya tiene la sesión iniciada.
  4. Solo si no hay perfil real: perfil propio junto al
     programa (whatsapp-perfil) en Chrome, QR una vez.
Ningún perfil/sesión va en el diagnóstico ni se sube a ningún lado.

Usa Playwright con el Chrome/Edge ya instalado (channel), sin
descargar navegador pesado. Si Playwright no está, iniciar.bat
lo instala solo.

Resultados posibles (texto simple para la ventana):
  ok / qr (escanear QR) / chat_no_encontrado / fallo
"""
import datetime
import os
import threading
import subprocess
import time
import urllib.request
import json as _json

URL = "https://web.whatsapp.com/"
_LOCK_ENVIO = threading.Lock()  # anti-duplicado entre hilos
PERFIL_NOMBRE = "whatsapp-perfil"

# Selectores con alternativas: WhatsApp Web cambia su HTML seguido.
SEL_QR = ["canvas[aria-label*='Scan']", "canvas[aria-label*='scan']",
          "canvas[aria-label*='Escanea']", "div[data-ref] canvas"]
SEL_BUSCAR = ["div[contenteditable='true'][data-tab='3']",
              "div[aria-label='Search input textbox']",
              "div[aria-label='Cuadro de texto para buscar']",
              "div[role='textbox'][title*='Search']",
              "div[role='textbox'][title*='Buscar']"]
SEL_ADJUNTAR = ["span[data-icon='plus']", "span[data-icon='clip']",
                "div[aria-label='Attach']", "div[aria-label='Adjuntar']",
                "button[aria-label='Attach']",
                "button[aria-label='Adjuntar']"]
SEL_DOCUMENTO = ["span[data-icon='document']",
                 "li:has(span[data-icon='document'])",
                 "div:has-text('Document')", "div:has-text('Documento')"]
SEL_CAPTION = ["div[contenteditable='true'][data-tab='10']",
               "div[aria-label='Add a caption']",
               "div[aria-label='Añade un comentario']",
               "div[role='textbox'][aria-placeholder*='caption']"]
SEL_CAJA = ["footer div[contenteditable='true']",
            "div[aria-label='Type a message']",
            "div[aria-label='Escribe un mensaje']"]
SEL_ENVIAR = ["span[data-icon='send']", "div[aria-label='Send']",
              "div[aria-label='Enviar']", "button[aria-label='Send']",
              "button[aria-label='Enviar']"]


def _primero(page, selectores, timeout_ms=4000):
    for sel in selectores:
        try:
            loc = page.locator(sel).first
            loc.wait_for(state="visible", timeout=timeout_ms)
            return loc
        except Exception:
            continue
    return None


def _hay_qr(page):
    """QR visible = sesión expirada o primera vez. El canvas del
    QR convive con texto de escaneo; sin buscador de chats, es QR."""
    if _primero(page, SEL_BUSCAR, timeout_ms=1500) is not None:
        return False
    return _primero(page, SEL_QR, timeout_ms=1500) is not None


def _captura_fallo(page, captura_ruta, motivo=""):
    """Captura de WhatsApp TAL COMO QUEDO al fallar el envio:
    resolucion real, banda con motivo/hora, lista de chats
    difuminada por privacidad y chat destino visible."""
    if not captura_ruta:
        return
    try:
        page.screenshot(path=captura_ruta)
        from PIL import (Image, ImageDraw, ImageFilter,
                         ImageFont)
        img = Image.open(captura_ruta).convert("RGB")
        w, h = img.size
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
        lienzo.save(captura_ruta, quality=92)
    except Exception:
        pass


def _entrada_archivo(page, es_imagen):
    """Input file adecuado: para imagen el que acepta imágenes,
    para el zip el de documento (no solo imágenes)."""
    try:
        entradas = page.locator("input[type='file']")
        total = entradas.count()
    except Exception:
        return None
    candidatas = []
    for i in range(total):
        entrada = entradas.nth(i)
        acepta = ""
        try:
            acepta = (entrada.get_attribute("accept") or "").lower()
        except Exception:
            acepta = ""
        candidatas.append((acepta, entrada))
    if not candidatas:
        return None
    if es_imagen:
        for acepta, entrada in candidatas:
            if "image" in acepta:
                return entrada
    else:
        for acepta, entrada in candidatas:
            if not acepta or "*" in acepta or "application" in acepta:
                return entrada
    return candidatas[0][1]


def _encabezado_exacto_pagina(page, nombre_chat):
    """Header del chat abierto con title EXACTO. Estricto:
    title None no confirma (antes pasaba como bueno) y el
    selector va solo en <header>, nunca en la lista de chats
    ni en un participante citado."""
    sel = "header span[title='%s']" % str(nombre_chat).replace(
        "\\", "\\\\").replace("'", "\\'")
    try:
        loc = page.locator(sel).first
        loc.wait_for(state="visible", timeout=3000)
        return loc.get_attribute("title") == nombre_chat
    except Exception:
        return False


def _adjuntar_y_enviar(page, ruta, mensaje, captura_ruta=None,
                       es_imagen=False, nombre_chat=None):
    """Adjunta un archivo en el chat ya abierto, pone el texto y
    envía verificando que apareció. (ok, detalle); ok puede
    ser "posible" si el clic de enviar ya se dio pero no se
    verificó: eso NO se reenvía por otra vía."""
    def _conteo(texto):
        try:
            loc=page.locator("#main .message-out").filter(has_text=texto)
            n = loc.count()
            if n:
                return n
            return 1 if loc.first.is_visible() else 0
        except Exception:
            return 0
    base_archivo = _conteo(os.path.basename(ruta))
    if nombre_chat and not _encabezado_exacto_pagina(
            page, nombre_chat):
        _captura_fallo(page, captura_ruta,
                       "paso adjuntar: header no es el chat exacto")
        return False, ("no confirmé el encabezado exacto "
                       "«%s»; no adjunté nada" % nombre_chat)
    adjuntar = _primero(page, SEL_ADJUNTAR)
    if adjuntar is None:
        _captura_fallo(page, captura_ruta, "paso adjuntar: no vi el botón")
        return False, "no vi el botón de adjuntar"
    adjuntar.click()
    page.wait_for_timeout(800)
    entrada = _entrada_archivo(page, es_imagen)
    if entrada is None:
        doc = _primero(page, SEL_DOCUMENTO, timeout_ms=3000)
        if doc is not None:
            try:
                with page.expect_file_chooser(timeout=5000) as fc:
                    doc.click()
                fc.value.set_files(ruta)
                entrada = "chooser"
            except Exception:
                entrada = None
    else:
        entrada.set_input_files(ruta)
    if entrada is None:
        _captura_fallo(page, captura_ruta, "paso adjuntar: no pude adjuntar")
        return False, "no pude adjuntar el archivo"
    page.wait_for_timeout(1500)
    caption = _primero(page, SEL_CAPTION, timeout_ms=5000)
    previo_guardado = ""
    if caption is not None and mensaje:
        try:
            previo = ""
            try:
                previo = (caption.inner_text() or "").strip()
            except Exception:
                pass
            if previo and previo != mensaje:
                # diag-63da: nunca abortar solo por borrador.
                # Se guarda, se manda el archivo con su mensaje
                # y el borrador se restaura en la caja al final
                # (no se envía como caption ni se pierde).
                previo_guardado = previo
            caption.click()
            caption.fill(mensaje)
        except Exception:
            pass
    enviar = _primero(page, SEL_ENVIAR, timeout_ms=5000)
    if enviar is None:
        _captura_fallo(page, captura_ruta, "paso enviar: no vi el botón")
        return False, "no vi el botón de enviar"
    if nombre_chat and not _encabezado_exacto_pagina(
            page, nombre_chat):
        _captura_fallo(page, captura_ruta,
                       "paso enviar: header cambió antes de enviar")
        return False, ("el chat exacto «%s» ya no se confirma "
                       "antes de enviar; no di clic"
                       % nombre_chat)
    import entregas
    if not entregas.marcar_pulsacion():
        return False,"Envío cancelado"
    try:
        enviar.click()
    except Exception:
        return "posible", ("clic de enviar ambiguo: pudo "
                           "haber salido; no reenviar")
    nombre_archivo = os.path.basename(ruta)
    limite = time.time() + 30
    while time.time() < limite:
        try:
            if (_encabezado_exacto_pagina(page,nombre_chat) and
                    _conteo(nombre_archivo)>base_archivo):
                if previo_guardado:
                    try:
                        caja = _primero(page, SEL_CAJA,
                                        timeout_ms=3000)
                        if caja is not None:
                            caja.click()
                            caja.fill(previo_guardado)
                    except Exception:
                        pass
                return True, mensaje or nombre_archivo
        except Exception:
            pass
        page.wait_for_timeout(1000)
    _captura_fallo(page, captura_ruta, "paso verificar: no confirmé que salió")
    return "posible", ("di clic de enviar pero no confirmé "
                       "que saliera; no reenviar por otra vía")


def _enviar_texto_en_pagina(page, nombre_chat, texto,
                            captura_ruta=None):
    """Escribe un mensaje de texto en el chat exacto ya abierto
    y verifica que apareció. (ok, detalle).

    Jose 2026-12-17: tras mandar el diagnóstico, escribir el
    número de versión en el mismo chat. Solo con el encabezado
    exacto confirmado antes de teclear y antes de Enter (jamás
    a otro chat). Un borrador de Jose en la caja se guarda y se
    restaura al final, salga o no el texto; nunca se manda."""
    def _conteo(t):
        try:
            loc = page.locator("text=%s" % t)
            n = loc.count()
            if n:
                return n
            return 1 if loc.first.is_visible() else 0
        except Exception:
            return 0

    def _encabezado_exacto():
        return _encabezado_exacto_pagina(page, nombre_chat)

    caja = None
    guardado = ""
    apartado = False
    try:
        if not _encabezado_exacto():
            return False, ("no confirmé el encabezado exacto "
                           "«%s»; no escribí la versión en "
                           "ningún chat" % nombre_chat)
        caja = _primero(page, SEL_CAJA, timeout_ms=4000)
        if caja is None:
            return False, "no vi la caja de mensaje"
        previo = ""
        try:
            previo = (caja.inner_text() or "").strip()
        except Exception:
            previo = ""
        # La base no cuenta lo que haya en la caja (borrador):
        # solo burbujas ya en el chat.
        base = _conteo(texto) - (1 if previo == texto else 0)
        if previo:
            guardado = previo
            apartado = True
        caja.click()
        caja.fill(texto)
        page.wait_for_timeout(400)
        en_caja = ""
        try:
            en_caja = (caja.inner_text() or "").strip()
        except Exception:
            en_caja = ""
        if en_caja != texto or not _encabezado_exacto():
            return False, ("no confirmé solo «%s» en la caja "
                           "del chat exacto; no di Enter"
                           % texto)
        import entregas
        if not entregas.marcar_pulsacion():
            return False,"Texto cancelado"
        try:
            caja.press("Enter")
        except Exception:
            return False,"INCIERTO al pulsar Enter"
        for chequeo in range(14):
            page.wait_for_timeout(1400)
            en_caja = ""
            try:
                en_caja = (caja.inner_text() or "").strip()
            except Exception:
                en_caja = ""
            # Verificado solo si apareció una burbuja nueva Y
            # la caja ya no contiene el texto (si no salió,
            # el conteo incluye la propia caja).
            if _conteo(texto)>base and en_caja!=texto and _encabezado_exacto():
                return True, texto
        _captura_fallo(page, captura_ruta,
                       "paso versión texto: no confirmé que "
                       "«%s» apareciera" % texto)
        return False,"INCIERTO tras Enter de versión"
    finally:
        # Restaurar el borrador (o limpiar nuestro texto si
        # quedó en la caja) solo en el chat exacto.
        if caja is not None and _encabezado_exacto():
            try:
                en_caja = (caja.inner_text() or "").strip()
            except Exception:
                en_caja = ""
            if apartado:
                if en_caja in ("", texto):
                    try:
                        caja.click()
                        caja.fill(guardado)
                    except Exception:
                        pass
            elif en_caja == texto:
                try:
                    caja.click()
                    caja.fill("")
                except Exception:
                    pass


def enviar_en_pagina(page, nombre_chat, ruta_zip, mensaje,
                     espera_sesion_s=120, captura_ruta=None,
                     ruta_imagen=None, mensaje_imagen=None,
                     mensaje_version=None):
    """Con la página de WhatsApp Web ya abierta: espera sesión
    (QR), busca el chat por nombre exacto, adjunta el zip con el
    mensaje y verifica que salió en el chat. Jose 2026-12-17:
    junto al archivo manda también una captura de pantalla de
    su PC como imagen en el mismo chat; si la captura no sale,
    el archivo igual cuenta como mandado y el detalle lo dice.
    Devuelve (resultado, detalle). Testeable con página falsa."""
    limite = time.time() + espera_sesion_s
    while True:
        if _primero(page, SEL_BUSCAR, timeout_ms=2000) is not None:
            break
        if time.time() > limite:
            if _hay_qr(page):
                _captura_fallo(page, captura_ruta, "paso sesión: QR visible")
                return "qr", "Escanea el QR de WhatsApp Web"
            _captura_fallo(page, captura_ruta, "paso sesión: sin buscador ni QR")
            return "fallo", "WhatsApp Web no cargó (sin buscador ni QR)"
        page.wait_for_timeout(2000)
    buscar = _primero(page, SEL_BUSCAR)
    buscar.click()
    buscar.fill(nombre_chat)
    page.wait_for_timeout(1500)
    # Verificar que el nombre quedó EN EL BUSCADOR (foco
    # correcto): si fill cayó en la caja de mensaje, no se
    # sigue ni se pisa el borrador de Jose.
    try:
        _en_buscador = (buscar.inner_text() or "").strip()
    except Exception:
        _en_buscador = ""
    if _en_buscador != nombre_chat:
        _captura_fallo(page, captura_ruta,
                       "paso buscador: el nombre no quedó en "
                       "el buscador")
        return "fallo", ("no pude enfocar el buscador de "
                         "chats; no mandé nada")
    chat = None
    sel = "span[title='%s']" % str(nombre_chat).replace(
        "\\", "\\\\").replace("'", "\\'")
    try:
        encontrados=page.locator("#pane-side").locator(sel)
        if encontrados.count()>1:
            return "chat_no_encontrado","Hay varios chats con ese nombre exacto"
        loc=encontrados.first
        loc.wait_for(state="visible", timeout=4000)
        if encontrados.count()!=1:
            return "chat_no_encontrado","No hay un único chat exacto"
        titulo = None
        try:
            titulo = loc.get_attribute("title")
        except Exception:
            titulo = nombre_chat  # selector ya es title exacto
        if titulo == nombre_chat:
            chat = loc
    except Exception:
        chat = None
    if chat is None:
        _captura_fallo(page, captura_ruta, "paso abrir chat: no encontrado %s" % nombre_chat)
        return "chat_no_encontrado", nombre_chat
    chat.click()
    page.wait_for_timeout(1200)
    # El clic en la lista no prueba el chat abierto: manda el
    # header exacto antes de adjuntar cualquier cosa.
    if not _encabezado_exacto_pagina(page, nombre_chat):
        _captura_fallo(page, captura_ruta,
                       "paso abrir chat: header no exacto")
        return "fallo", ("abrí un chat pero su encabezado no "
                         "es «%s»; no adjunté nada" % nombre_chat)
    # Limpiar la búsqueda ya usada (borrador del buscador)
    # sin tocar la caja de mensaje, y re-confirmar header.
    try:
        if (buscar.inner_text() or "").strip() == nombre_chat:
            buscar.fill("")
            page.wait_for_timeout(400)
    except Exception:
        pass
    if not _encabezado_exacto_pagina(page, nombre_chat):
        return "fallo", ("el chat exacto «%s» se perdió al "
                         "limpiar la búsqueda; no adjunté nada"
                         % nombre_chat)
    if ruta_zip is None:
        import entregas
        def visible(t):
            return (_encabezado_exacto_pagina(page,nombre_chat)
                    and page.locator("#main .message-out").filter(has_text=t).count()>0)
        return entregas.comprobar(mensaje,mensaje_version,visible,
            lambda:_enviar_texto_en_pagina(page,nombre_chat,mensaje_version,captura_ruta))
    ok, detalle = _adjuntar_y_enviar(
        page, ruta_zip, mensaje, captura_ruta,
        nombre_chat=nombre_chat)
    if ok == "posible":
        return "fallo_posible_duplicado", detalle
    if not ok:
        return "fallo", detalle
    # Jose 2026-12-17: zip ya verificado en el chat -> escribir
    # el número de versión como mensaje de texto en el mismo
    # chat exacto. Si el texto falla queda en el detalle, pero
    # el zip ya mandado sigue contando como mandado.
    if mensaje_version:
        try:
            ok_txt, det_txt = _enviar_texto_en_pagina(
                page, nombre_chat, mensaje_version, captura_ruta)
        except Exception as exc:
            return "verificar_texto","ZIP confirmado, texto incierto "+str(exc)
        if ok_txt:
            detalle += " + versión escrita «%s»" % mensaje_version
        else:
            return ("verificar_texto" if "INCIERTO" in det_txt else "solo_texto"),det_txt
    if ruta_imagen and os.path.exists(ruta_imagen):
        try:
            ok_img, det_img = _adjuntar_y_enviar(
                page, ruta_imagen,
                mensaje_imagen or "captura de pantalla de mi PC",
                captura_ruta, es_imagen=True,
                nombre_chat=nombre_chat)
        except Exception as e:
            ok_img, det_img = False, str(e)
        if ok_img is True:
            detalle += " + captura de pantalla"
        elif ok_img == "posible":
            detalle += (" (la captura pudo haber salido sin "
                        "verificarse; no se reenvía)")
        else:
            detalle += " (la captura no salió: %s)" % det_img
    return "ok", detalle


def perfiles_reales(env=None):
    """Carpeta User Data real de Chrome en Windows (Jose: Chrome,
    orden. Ahí vive la sesión de WhatsApp Web ya iniciada."""
    env = os.environ if env is None else env
    base = env.get("LOCALAPPDATA") or ""
    if not base:
        return []
    candidatos = [
        ("chrome", os.path.join(base, "Google", "Chrome", "User Data")),
    ]
    return [(c, r) for c, r in candidatos if os.path.isdir(r)]


PUERTOS_CDP = (9222, 9223, 9333)


def chrome_corriendo():
    """True si hay un chrome.exe abierto (Windows)."""
    try:
        salida = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq chrome.exe", "/NH"],
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return "chrome.exe" in salida.lower()
    except Exception:
        return False


def _cdp_es_chrome(puerto):
    """Chrome real, no Edge ni Electron/IdleOn (diag-f8732837:
    IdleOn con --remote-debugging-port=9222 reporta Browser
    Chrome/ y WhatsApp abria una pestana dentro del juego)."""
    try:
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/json/version" % puerto,
                timeout=2) as r:
            datos = _json.loads(r.read().decode("utf-8", "ignore"))
        navegador = str(datos.get("Browser") or "")
        ua = str(datos.get("User-Agent") or "")
        if not navegador.startswith("Chrome/") or "Edg" in navegador:
            return False
        if "electron" in ua.lower():
            return False
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/json/list" % puerto,
                timeout=2) as r:
            paginas = _json.loads(r.read().decode("utf-8", "ignore"))
        for pg in paginas or []:
            texto = (str(pg.get("title") or "") + " " +
                     str(pg.get("url") or "")).lower()
            if "idleon" in texto or "legends of" in texto:
                return False
        return True
    except Exception:
        return False


def _intentar_cdp(pw, nombre_chat, ruta_zip, mensaje, captura_ruta=None,
                  ruta_imagen=None, mensaje_imagen=None,
                  mensaje_version=None):
    """Chrome/Edge ya abierto con depuración: usar esa sesión."""
    for puerto in PUERTOS_CDP:
        if not _cdp_es_chrome(puerto):
            continue
        try:
            navegador = pw.chromium.connect_over_cdp(
                "http://127.0.0.1:%d" % puerto, timeout=3000)
        except Exception:
            continue
        try:
            if not navegador.contexts:
                continue
            # Reutilizar la pestaña de WhatsApp ya abierta en
            # Chrome (Jose: que no abra una nueva).
            page = None
            for contexto in navegador.contexts:
                for pg in contexto.pages:
                    if "web.whatsapp.com" in (pg.url or ""):
                        page = pg
                        break
                if page is not None:
                    break
            if page is None:
                # WhatsApp no está abierto: pestaña nueva en el
                # mismo Chrome, no ventana nueva.
                page = navegador.contexts[0].new_page()
                page.goto(URL, wait_until="domcontentloaded",
                          timeout=60000)
            page.bring_to_front()
            res, det = enviar_en_pagina(
                page, nombre_chat, ruta_zip, mensaje,
                espera_sesion_s=25, captura_ruta=captura_ruta,
                ruta_imagen=ruta_imagen,
                mensaje_imagen=mensaje_imagen,
                mensaje_version=mensaje_version)
            return res, "tu WhatsApp ya abierto en Chrome: " + det
        except Exception:
            import entregas
            if entregas.pendiente_de_verificacion():
                return "fallo_posible_duplicado","Se interrumpió la comprobación"
            continue
    return None


def _intentar_perfil(pw, perfil, channels, nombre_chat, ruta_zip,
                     mensaje, espera_sesion_s, captura_ruta=None,
                     ruta_imagen=None, mensaje_imagen=None,
                     mensaje_version=None):
    contexto = None
    ultimo_error = None
    for channel in channels:
        try:
            kwargs = {"headless": False, "args": ["--no-first-run"]}
            if channel:
                kwargs["channel"] = channel
            contexto = pw.chromium.launch_persistent_context(
                perfil, **kwargs)
            break
        except Exception as e:
            ultimo_error = e
            contexto = None
    if contexto is None:
        return "fallo", str(ultimo_error)
    try:
        page = contexto.pages[0] if contexto.pages \
            else contexto.new_page()
        page.goto(URL, wait_until="domcontentloaded", timeout=60000)
        return enviar_en_pagina(page, nombre_chat, ruta_zip, mensaje,
                                espera_sesion_s, captura_ruta,
                                ruta_imagen, mensaje_imagen,
                                mensaje_version)
    except Exception as e:
        import entregas
        if entregas.pendiente_de_verificacion():
            return "fallo_posible_duplicado","Se interrumpió la comprobación"
        return "fallo", str(e)
    finally:
        try:
            contexto.close()
        except Exception:
            pass


def _intentar_ventana_abierta(nombre_chat, ruta_zip, mensaje,
                              captura_ruta=None, ruta_imagen=None,
                              mensaje_imagen=None, registro=None,
                              mensaje_version=None):
    """Chrome abierto sin CDP: usar la ventana ya abierta por
    pantalla (whatsapp_ventana), sin pedir cerrarla."""
    try:
        import whatsapp_ventana as _ventana
    except Exception as e:
        return "fallo", ("no pude cargar la parte que usa tu "
                         "ventana de Chrome ya abierta: %s" % e)
    pantalla = None
    try:
        pantalla = _ventana.PantallaWindows()
        # Capturas antes/después de cada paso junto a la de
        # fallo: entran al siguiente diagnóstico (recopilación).
        if captura_ruta:
            pantalla.evidencia_dir = os.path.dirname(
                os.path.abspath(captura_ruta))
        res = _ventana.enviar_en_ventana_abierta(
            pantalla, nombre_chat, ruta_zip, mensaje,
            ruta_imagen=ruta_imagen, mensaje_imagen=mensaje_imagen,
            registro=registro, captura_ruta=captura_ruta,
            mensaje_version=mensaje_version)
        if registro:
            registro("paso_evidencia_resumen",
                     "capturas_paso=%d descartadas_tope=%d" % (
                         getattr(pantalla, "_paso_capturas", 0),
                         getattr(pantalla,
                                 "_paso_capturas_descartadas", 0)))
        return res
    except Exception as e:
        return "fallo", ("usando tu ventana de Chrome ya abierta "
                         "falló: %s" % e)
    finally:
        if pantalla is not None:
            try:
                pantalla.restaurar_portapapeles()
            except Exception:
                pass


def enviar_diagnostico_whatsapp(carpeta_programa, nombre_chat,
                                ruta_zip, mensaje,
                                espera_sesion_s=180, registro=None, captura_ruta=None,
                                ruta_imagen=None, mensaje_imagen=None,
                                mensaje_version=None):
    """Manda el zip por el WhatsApp Web de Jose, usando primero
    su sesión ya iniciada. Devuelve (resultado, detalle)."""
    def _reg(via, detalle=""):
        if registro:
            try:
                registro(via, detalle)
            except Exception:
                pass
    if not _LOCK_ENVIO.acquire(blocking=False):
        return "fallo", "ya hay un envío en curso; no duplico"
    try:
        return _enviar_diagnostico_locked(
            carpeta_programa, nombre_chat, ruta_zip, mensaje,
            espera_sesion_s, _reg, captura_ruta, ruta_imagen,
            mensaje_imagen, mensaje_version)
    finally:
        _LOCK_ENVIO.release()

def _enviar_diagnostico_locked(carpeta_programa, nombre_chat, ruta_zip,
                               mensaje, espera_sesion_s, _reg,
                               captura_ruta, ruta_imagen, mensaje_imagen,
                               mensaje_version=None):
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        sync_playwright = None
    if sync_playwright is not None:
        with sync_playwright() as pw:
            # 1) WhatsApp ya abierto en Chrome con CDP: esa pestaña
            intento = _intentar_cdp(pw, nombre_chat, ruta_zip, mensaje, captura_ruta,
                                    ruta_imagen, mensaje_imagen,
                                    mensaje_version)
            if intento is not None:
                _reg("chrome_ya_abierto", intento[1])
                if intento[0] in ("ok","solo_texto","verificar_texto","chat_no_encontrado",
                                  "fallo_posible_duplicado"):
                    return intento
            # 2) Chrome abierto sin depuración: usar la ventana
            #    ya abierta por pantalla, sin pedir cerrarla
            if chrome_corriendo():
                res, det = _intentar_ventana_abierta(
                    nombre_chat, ruta_zip, mensaje, captura_ruta,
                    ruta_imagen, mensaje_imagen, registro=_reg,
                    mensaje_version=mensaje_version)
                _reg("ventana_chrome_abierta", det)
                return res, det
            # 3) perfil real de Chrome (sesión ya iniciada)
            for channel, perfil in perfiles_reales():
                res, det = _intentar_perfil(
                    pw, perfil, ("chrome",), nombre_chat, ruta_zip,
                    mensaje, espera_sesion_s=25, captura_ruta=captura_ruta,
                    ruta_imagen=ruta_imagen,
                    mensaje_imagen=mensaje_imagen,
                    mensaje_version=mensaje_version)
                _reg("perfil_real_chrome", det)
                if res == "ok":
                    return res, "tu sesión de Chrome: " + det
                if res in ("chat_no_encontrado","solo_texto","verificar_texto",
                           "fallo_posible_duplicado"):
                    return res, det  # no reenviar por otra vía
            # 4) perfil propio en Chrome: QR una vez
            perfil = os.path.join(carpeta_programa, PERFIL_NOMBRE)
            os.makedirs(perfil, exist_ok=True)
            res, det = _intentar_perfil(
                pw, perfil, ("chrome",), nombre_chat,
                ruta_zip, mensaje, espera_sesion_s,
                ruta_imagen=ruta_imagen,
                mensaje_imagen=mensaje_imagen,
                mensaje_version=mensaje_version)
            _reg("perfil_propio_chrome", det)
            if res == "qr":
                det = ("no pude usar tu sesión ya iniciada (tu "
                       "navegador estaba abierto y bloquea su perfil): "
                       "escanea el QR de esta ventana una vez y queda "
                       "guardada")
            return res, det
    # Sin Playwright: la ventana ya abierta no lo necesita.
    if chrome_corriendo():
        res, det = _intentar_ventana_abierta(
            nombre_chat, ruta_zip, mensaje, captura_ruta,
            ruta_imagen, mensaje_imagen, registro=_reg,
            mensaje_version=mensaje_version)
        _reg("ventana_chrome_abierta", det)
        return res, det
    return "fallo", ("falta Playwright: cierra y abre "
                     "iniciar.bat, se instala solo")
