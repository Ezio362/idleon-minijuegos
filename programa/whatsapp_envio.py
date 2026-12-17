"""Envío del diagnóstico por WhatsApp Web desde la PC de Jose.

Jose 2026-12-17: «usaras el whatsapp web de mi pc por medio del
programa». Navegador con perfil persistente propio junto al
programa (carpeta whatsapp-perfil): la primera vez Jose escanea
el QR una vez en esa ventana y la sesión queda guardada ahí.
Ese perfil nunca va en el diagnóstico ni se sube a ningún lado.

Usa Playwright con el Chrome/Edge ya instalado (channel), sin
descargar navegador pesado. Si Playwright no está, iniciar.bat
lo instala solo.

Resultados posibles (texto simple para la ventana):
  ok / qr (escanear QR) / chat_no_encontrado / fallo
"""
import os
import time

URL = "https://web.whatsapp.com/"
PERFIL_NOMBRE = "whatsapp-perfil"

# Selectores con alternativas: WhatsApp Web cambia su HTML seguido.
SEL_QR = ["canvas[aria-label*='Scan']", "canvas[aria-label*='scan']",
          "div[data-ref] canvas", "canvas"]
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


def enviar_en_pagina(page, nombre_chat, ruta_zip, mensaje,
                     espera_sesion_s=120):
    """Con la página de WhatsApp Web ya abierta: espera sesión
    (QR), busca el chat por nombre exacto, adjunta el zip con el
    mensaje y verifica que salió en el chat. Devuelve
    (resultado, detalle). Testeable con página falsa."""
    limite = time.time() + espera_sesion_s
    while True:
        if _primero(page, SEL_BUSCAR, timeout_ms=2000) is not None:
            break
        if time.time() > limite:
            return "qr", "Escanea el QR de WhatsApp Web"
        page.wait_for_timeout(2000)
    buscar = _primero(page, SEL_BUSCAR)
    buscar.click()
    buscar.fill(nombre_chat)
    page.wait_for_timeout(1500)
    # chat por nombre tal como aparece en su WhatsApp
    chat = None
    for sel in ("span[title='%s']" % nombre_chat.replace("'", "\\'"),
                "span:has-text('%s')" % nombre_chat.replace("'", "\\'")):
        try:
            loc = page.locator(sel).first
            loc.wait_for(state="visible", timeout=4000)
            chat = loc
            break
        except Exception:
            continue
    if chat is None:
        return "chat_no_encontrado", nombre_chat
    chat.click()
    page.wait_for_timeout(1200)
    adjuntar = _primero(page, SEL_ADJUNTAR)
    if adjuntar is None:
        return "fallo", "no vi el botón de adjuntar"
    adjuntar.click()
    page.wait_for_timeout(800)
    # input file (puede estar oculto): se le pasa el zip directo
    entrada = None
    try:
        entradas = page.locator("input[type='file']")
        for i in range(entradas.count()):
            entrada = entradas.nth(i)
            break
    except Exception:
        entrada = None
    if entrada is None:
        doc = _primero(page, SEL_DOCUMENTO, timeout_ms=3000)
        if doc is not None:
            try:
                with page.expect_file_chooser(timeout=5000) as fc:
                    doc.click()
                fc.value.set_files(ruta_zip)
                entrada = "chooser"
            except Exception:
                entrada = None
    else:
        entrada.set_input_files(ruta_zip)
    if entrada is None:
        return "fallo", "no pude adjuntar el archivo"
    page.wait_for_timeout(1500)
    caption = _primero(page, SEL_CAPTION, timeout_ms=5000)
    if caption is not None and mensaje:
        try:
            caption.click()
            caption.fill(mensaje)
        except Exception:
            pass
    enviar = _primero(page, SEL_ENVIAR, timeout_ms=5000)
    if enviar is None:
        return "fallo", "no vi el botón de enviar"
    enviar.click()
    # verificar que el mensaje/archivo apareció en el chat
    nombre_archivo = os.path.basename(ruta_zip)
    limite = time.time() + 30
    while time.time() < limite:
        try:
            if page.locator(
                    "text=%s" % nombre_archivo).first.is_visible():
                return "ok", nombre_archivo
            if mensaje and page.locator(
                    "text=%s" % mensaje).first.is_visible():
                return "ok", mensaje
        except Exception:
            pass
        page.wait_for_timeout(1000)
    return "fallo", "no confirmé que el mensaje salió"


def enviar_diagnostico_whatsapp(carpeta_programa, nombre_chat,
                                ruta_zip, mensaje,
                                espera_sesion_s=180):
    """Abre WhatsApp Web con el perfil persistente y manda el zip.
    La ventana queda visible para que Jose escanee el QR la
    primera vez. Devuelve (resultado, detalle)."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return "fallo", ("falta Playwright: cierra y abre "
                         "iniciar.bat, se instala solo")
    perfil = os.path.join(carpeta_programa, PERFIL_NOMBRE)
    os.makedirs(perfil, exist_ok=True)
    with sync_playwright() as pw:
        contexto = None
        ultimo_error = None
        for channel in ("chrome", "msedge", None):
            try:
                kwargs = {"headless": False,
                          "args": ["--no-first-run"]}
                if channel:
                    kwargs["channel"] = channel
                contexto = pw.chromium.launch_persistent_context(
                    perfil, **kwargs)
                break
            except Exception as e:
                ultimo_error = e
                contexto = None
        if contexto is None:
            return "fallo", ("no pude abrir Chrome/Edge: %s"
                             % ultimo_error)
        try:
            page = contexto.pages[0] if contexto.pages \
                else contexto.new_page()
            page.goto(URL, wait_until="domcontentloaded",
                      timeout=60000)
            return enviar_en_pagina(page, nombre_chat, ruta_zip,
                                    mensaje, espera_sesion_s)
        except Exception as e:
            return "fallo", str(e)
        finally:
            try:
                contexto.close()
            except Exception:
                pass
