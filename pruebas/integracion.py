"""Pruebas sin inyectar entradas físicas. Los perfiles y ZIP quedan en carpetas temporales."""
import sys
import tempfile
import unittest
import os
import json
import hashlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch

RUTA=Path(__file__).resolve().parents[1]
if (RUTA/"programa").is_dir():
    RUTA=RUTA/"programa"
tmp=tempfile.TemporaryDirectory()
os.environ["IDLEON_EXE"]=str(Path(tmp.name)/"prueba.exe")
sys.path.insert(0,str(RUTA))
import idleon_minijuegos as m
import desarrollo
import entregas
import entrada
import produccion
import recogida
import rendimiento
import diagnostico
import cv2
import numpy as np

def app():
    s=m.App.__new__(m.App)
    s.cfg={}
    s._asegurar_mineria()
    s._stats_mineria=s._stats_mineria_nuevas()
    s._ventana=(20,30,960,600)
    s.running=True
    s.estado="cooldown"
    s._mineria_inv_abierto=False
    s._mineria_activa=True
    s._mineria_mouse_movido=lambda:False
    s._es_prueba=lambda:False
    s._persistir=s._set_status=s._queue_annotated=Mock()
    s._soltar_mouse=Mock()
    s._ventana_enfocada=lambda:True
    s._click=Mock(side_effect=lambda pos,**kw:(pos,(pos[0]+20,pos[1]+30)))
    s._hacer=lambda:{"minar":True,"hoops":True,"darts":True}
    return s

def escena(s,recurso="OAK LOG"):
    rng=np.random.default_rng(23)
    base=rng.integers(60,95,size=(600,960,3),dtype=np.uint8)
    imagen=base.copy()
    fam=m._familia_recurso(recurso)
    s._contexto_clave_actual="perfil"
    s._recurso_actual=recurso
    s._ultima_huella=m._huella_escena(base)
    s._perfiles_minar_talar()["perfil"]=dict(recurso=recurso,familia=fam,huella=s._ultima_huella,cal={})
    s._impacto_xp=(1001,"perfil")
    for x in (410,580):
        if fam=="talar":
            cv2.rectangle(imagen,(x,354),(x+36,370),(12,8,4),-1)
            cv2.rectangle(imagen,(x+2,356),(x+33,368),(138,79,35),-1)
            cv2.circle(imagen,(x+29,362),6,(240,190,110),-1)
        else:
            cv2.circle(imagen,(x,365),12,(10,11,12),-1)
            cv2.circle(imagen,(x,365),10,(179,150,29),-1)
            cv2.circle(imagen,(x+2,362),6,(249,218,80),-1)
    return base,imagen

def buscar(s,img,t):
    with patch.object(m.time,"time",return_value=t):
        return s._detectar_minerales(img)

def paso(s,img,t,drops=None,via="rutina"):
    return recogida.ciclo(s,img,buscar(s,img,t) if drops is None else drops,t,via,
        m._huella_escena,m._distancia_huella,m._motivo_zona_prohibida_mineria)

def preparar(s,recurso="OAK LOG"):
    base,img=escena(s,recurso)
    for i,im in enumerate([base,img,img,img]):
        objs=buscar(s,im,1000+i)
    return base,img,objs


class Recoleccion(unittest.TestCase):
    def test_troncos_y_oro_uno_por_uno(self):
        for recurso in ("OAK LOG","GOLD ORE"):
            with self.subTest(recurso=recurso):
                s=app()
                base,img,objs=preparar(s,recurso)
                validos=[d for d in objs if d["clicable"]]
                self.assertGreaterEqual(len(validos),2,objs)
                self.assertTrue(paso(s,img,1003,objs))
                self.assertEqual(s._click.call_count,1)
                q=s._mineria_pendiente
                x=q["x"]
                quedan=img.copy()
                quedan[:,x-36:x+36]=base[:,x-36:x+36]
                s._impacto_xp=(1004,"perfil")
                s._ultimo_recurso=(1004,recurso,"perfil")
                paso(s,quedan,1005)
                self.assertEqual(s._mineria_recogidos,1,s._recogida_eventos)
                self.assertEqual(s._click.call_count,1)
                self.assertTrue(s._perfil_actual()["apariencias"][0]["verificada_v55"])
                paso(s,quedan,1006)
                self.assertEqual(s._click.call_count,1)
                s._impacto_xp=(1009,"perfil")
                paso(s,quedan,1010)
                self.assertEqual(s._click.call_count,2)
                self.assertNotEqual(x,s._mineria_pendiente["x"])
                s._ultimo_recurso=(1011,recurso,"perfil")
                s._impacto_xp=(1011,"perfil")
                paso(s,base,1012)
                self.assertEqual(s._mineria_recogidos,2)

    def test_sin_xp_o_cambio_local_no_verifica(self):
        for caso in ("quieto","aviso_ajeno","sin_golpes","sin_recurso","camara","f9"):
            with self.subTest(caso=caso):
                s=app()
                base,img,objs=preparar(s)
                self.assertTrue(paso(s,img,1003,objs))
                s._ultimo_recurso=(1004,"OAK LOG","otro" if caso=="aviso_ajeno" else "perfil")
                if caso!="sin_golpes":
                    s._impacto_xp=(1004,"perfil")
                if caso=="sin_recurso":
                    del s._ultimo_recurso
                if caso=="camara":
                    s._camara_movida=1004
                if caso=="f9":
                    entrada.cancelar(s,True)
                paso(s,img if caso=="quieto" else base,1007,[])
                self.assertEqual(s._mineria_recogidos,0)
                self.assertFalse(s._perfil_actual().get("apariencias"))

    def test_camara_no_fiable(self):
        s=app()
        base,img,objs=preparar(s)
        for respuesta in (([0,0],0.),([9,0],.8),([float("nan"),0],.8)):
            with patch.object(cv2,"phaseCorrelate",return_value=respuesta):
                self.assertFalse(any(d["clicable"] for d in buscar(s,img,1004)))

    def test_ventana_o_imagen_cambia(self):
        s=app()
        base,img,objs=preparar(s)
        x,y=map(round,[objs[0]["x"],objs[0]["y"]])
        s._validacion_objeto=(img,(x,y),"perfil",s._ventana,m._motivo_zona_prohibida_mineria)
        s._grab=lambda:(img,None)
        self.assertTrue(recogida.comprobar_punto(s,(x,y)))
        s._grab=lambda:(base,None)
        self.assertFalse(recogida.comprobar_punto(s,(x,y)))
        s._grab=lambda:(img,None)
        s._ventana=(5,2,960,600)
        self.assertFalse(recogida.comprobar_punto(s,(x,y)))

    def test_pausa_y_foco_en_rutas(self):
        for via in ("rutina","darts","hoops"):
            for atributo in ("_mineria_recogida_pausa_hasta","_mineria_pausa_hasta","_dev_enviando","_mineria_inv_abierto","_mineria_sin_foco"):
                s=app()
                base,img,objs=preparar(s)
                setattr(s,atributo,1200)
                self.assertFalse(paso(s,img,1003,objs,via))
                s._click.assert_not_called()

    def test_previa_usa_misma_confirmacion(self):
        for modo in ("darts","hoops"):
            s=app()
            base,img,objs=preparar(s)
            s._buscar_plantilla=lambda *a:None
            s._actualizar_avisos=Mock()
            s._contexto_actualizar=Mock()
            with patch.object(m.time,"time",return_value=1004):
                self.assertTrue(s._recoger_ores_antes_minijuego(img,modo))
            s._ultimo_recurso=(1005,"OAK LOG","perfil")
            s._impacto_xp=(1005,"perfil")
            with patch.object(m.time,"time",return_value=1006):
                self.assertFalse(s._recoger_ores_antes_minijuego(base,modo))
            self.assertEqual(s._mineria_recogidos,1)
            self.assertEqual(s._click.call_count,1)
            self.assertEqual(s._recogida_eventos[0]["id"],s._recogida_eventos[1]["id"])

    def test_sin_corroboracion_ni_geometria(self):
        s=app()
        base,img=escena(s)
        s._impacto_xp=(0,None)
        for i,im in enumerate([base,img,img,img,img]):
            self.assertFalse(paso(s,im,1000+i))
        s._click.assert_not_called()
        for x,y in ((0,200),(200,23),(950,380),(500,580),(30,410)):
            self.assertTrue(m._motivo_zona_prohibida_mineria(x,y,960,600))

    def test_perfil_conserva_calibracion(self):
        s=app()
        escena(s)
        perfil=s._perfil_actual()
        perfil.update(manual_s=.65,cal={"elegido":.5},recursos_total=13,
                      apariencias=[{"verificada_v54":True}])
        s.cfg["minar_talar_manual_s"]={"talar":.35}
        produccion.migrar(s.cfg)
        produccion.migrar(s.cfg)
        self.assertEqual(perfil["historial_pre55"]["recursos_total"],13)
        self.assertFalse(perfil["apariencias"])
        self.assertEqual(perfil["cal"]["elegido"],.5)
        self.assertEqual(s._mineria_intervalo_manual(),.65)
        self.assertEqual(perfil["herramienta_inferida"],"hacha")

    def test_pausa_quita_tiempo_inactivo(self):
        s=app()
        escena(s)
        s._segmento_desde=s._ritmo_desde=s._stats_mineria["minando_desde"]=100
        produccion.pausa(s,115,True)
        produccion.pausa(s,145,False)
        produccion.tramo(s,150)
        self.assertEqual(sum(v["tiempo_s"] for v in s._perfil_actual()["estrategias"].values()),20)
        self.assertEqual(s._segmento_desde,130)



    def test_perfil_nuevo_sin_nombre_no_se_queda_bloqueado(self):
        s=app()
        base,img=escena(s)
        p=s._perfil_actual()
        p.update(recurso=None,familia=None)
        s._recurso_actual=None
        s._impacto_xp=(0,None)
        s._pulsos_xp=[(1001,"perfil"),(1002,"perfil")]
        s._movimiento_golpe=1002
        for i,im in enumerate([base,img,img,img]):
            objs=buscar(s,im,1000+i)
        self.assertTrue(paso(s,img,1003,objs))
        s._contexto_clave_actual="nuevo"
        s._perfiles_minar_talar()["nuevo"]=s._perfiles_minar_talar().pop("perfil")
        p.update(recurso="OAK LOG",familia="talar")
        s._impacto_xp=(1004,"nuevo")
        s._ultimo_recurso=(1004,"OAK LOG","nuevo")
        paso(s,base,1005)
        self.assertEqual(s._mineria_recogidos,1)
        self.assertEqual(p["recogida"]["verificados"],1)

    def test_un_icono_sin_identificar_no_autoriza(self):
        s=app()
        base,img=escena(s)
        img[:,500:]=base[:,500:]
        s._perfil_actual().update(recurso=None,familia=None)
        s._recurso_actual=None
        s._pulsos_xp=[(1001,"perfil"),(1002,"perfil")]
        s._movimiento_golpe=1002
        for i,im in enumerate([base,img,img,img]):
            self.assertFalse(paso(s,im,1000+i))
        s._click.assert_not_called()

    def test_doble_visita(self):
        s=app()
        p=dict(tiempo_s=75,recursos_total=5)
        produccion.visita(s,p)
        p.update(tiempo_s=150,recursos_total=12)
        produccion.visita(s,p)
        self.assertEqual(p["visitas_v55"],[240,336])

class Control(unittest.TestCase):
    def test_mouse_foco_f9_y_cambio_ventana(self):
        for causa in ("foco","mouse","ventana","F9","envio","normal"):
            s=app()
            s._ventana_hwnd=232
            s._activar_ventana_juego=lambda:True
            s._enviando=lambda:False
            s._clic_en_icono_chat=lambda *a:False
            s._clic_bloqueado=Mock()
            raton=SimpleNamespace(position=(25,25),press=Mock(),release=Mock())
            modulo=SimpleNamespace(Controller=lambda:raton,Button=SimpleNamespace(left="izq"))
            def espera(t):
                if t!=.12:
                    return
                if causa=="F9":
                    entrada.cancelar(s,True)
                if causa=="ventana":
                    s._ventana=(20,20,900,600)
                if causa=="foco":
                    s._ventana_enfocada=lambda:False
                if causa=="mouse":
                    raton.position=(0,0)
                if causa=="envio":
                    s._dev_enviando=True
            with patch.dict(sys.modules,{"pynput.mouse":modulo}),patch.object(m.time,"sleep",side_effect=espera),patch.object(m.os,"name","posix"):
                m.App._click(s,(240,340),espera_mouse=.12)
            self.assertEqual(raton.press.call_count,int(causa=="normal"),causa)
            self.assertEqual(raton.release.call_count,raton.press.call_count)

    def test_entrada_invalidada_incluso_al_reanudar(self):
        s=app()
        ctl=Mock()
        g=entrada.token(s)
        entrada.cancelar(s,True)
        s.running=True
        self.assertFalse(entrada.pulsar(s,g,ctl,"ctrl"))
        self.assertTrue(entrada.pulsar(s,entrada.token(s),ctl,"ctrl"))
        ctl.press.assert_called_once()

    def test_reintento_de_presion_larga_se_cancela(self):
        s=app()
        s._detectar_banner=lambda f:None
        s._asegurar_cd=Mock()
        s._registrar_loop=lambda *a:False
        s._activar_ventana_juego=lambda:True
        s._enviando=lambda:False
        s._clic_en_icono_chat=lambda *a:False
        s._aviso_bloqueo_hasta={}
        s._press_intentos={}
        s._item_fallos_seguidos=0
        frame=np.zeros((600,960,3),dtype=np.uint8)
        s._grab=lambda:(frame,None)
        s._buscar_plantilla=lambda *a:(710,250,.95,1)
        ctl=SimpleNamespace(position=(0,0),press=Mock(),release=Mock())
        modulo=SimpleNamespace(Controller=lambda:ctl,Button=SimpleNamespace(left="izq"))
        with patch.dict(sys.modules,{"pynput.mouse":modulo}),patch.object(m.time,"sleep",side_effect=lambda t:entrada.cancelar(s,True)),patch.object(m.os,"name","posix"):
            s._presion_larga_item("darts",(710,250),frame)
        ctl.press.assert_not_called()
        self.assertFalse(s.running)

    def test_prioridad_y_vencimiento(self):
        s=app()
        s._debe_minar=lambda t:True
        self.assertEqual(s._actividades_permitidas(),["hoops","darts"])
        s.cooldown_hasta=dict(hoops=120,darts=180)
        self.assertFalse(s._bloqueada("darts",141))
        s.cooldown_confirmado={"darts","hoops"}
        s._cooldown_desde=100
        s._cooldown_falta_inicial=40
        s._items_espera_hasta=0
        s._tiro_pendiente=None
        s._espera_hasta=0
        s._next_try=0
        s._aviso_bloqueo_hasta={"hoops":140}
        self.assertEqual(s._bloqueo_hasta("hoops"),140)
        self.assertTrue(s._bloqueada("hoops",139))
        self.assertFalse(s._bloqueada("hoops",141))
        self.assertTrue(s._bloqueada("darts",141))
        self.assertGreaterEqual(s._espera_legitima(101)[0],140)

    def test_mododesarrollo_apagado(self):
        s=app()
        s._enviando=lambda:False
        s._dev_enviar=Mock()
        s._dev_paso()
        s._dev_enviar.assert_not_called()


class Mediciones(unittest.TestCase):
    def test_sombra_cronologica_y_retirada(self):
        s=app()
        for i in range(31):
            pred,obs=rendimiento.predecir(s,"darts",0,1,"cerca")
            if i<30:
                self.assertEqual(pred,0.)
            rendimiento.evaluar(s,"darts",obs,10.)
        self.assertGreater(pred,0.)
        self.assertEqual(rendimiento.predecir(s,"darts",0,1,"lejos")[0],0)
        for i in range(7):
            _,obs=rendimiento.predecir(s,"darts",0,1,"cerca")
            rendimiento.evaluar(s,"darts",obs,-10.)
        self.assertEqual(rendimiento.predecir(s,"darts",0,1,"cerca")[0],0.)

    def test_aro_lateral_y_aro_nuevo(self):
        tiro={"t":0,"det":{"aro":(300,300,60,20),"aro_vx_px_s":60}}
        for t in (1.5,2.,2.5):
            self.assertFalse(rendimiento.reaparece(tiro,{"cx":330+t*60,"cy":310},t,1))
        self.assertFalse(rendimiento.reaparece(tiro,{"cx":150,"cy":210},3,1))
        self.assertTrue(rendimiento.reaparece(tiro,{"cx":152,"cy":209},3.5,1))

    def test_ventanas_resultado_sin_error(self):
        s=app()
        for i in range(65):
            s._juego_activo_s=3.
            rendimiento.resultado(s,"hoops","acierto",dict(confirmado=True,error_medido=False,
                                    confirmacion="score"),i)
        ind=s._indicadores_actuales()["hoops"]
        self.assertEqual(ind["precision"]["valor"],100)
        self.assertEqual(ind["precision"]["n"],40)
        self.assertEqual(ind["eficiencia"]["entradas"]["aciertos_min"],20)
        self.assertIsNone(ind["aprendizaje"]["valor"])
        self.assertEqual(ind["confiabilidad"]["valor"],100)

    def test_muestras_fijas_y_cero_valido(self):
        s=app()
        for i in range(405):
            rendimiento.resultado(s,"darts","acierto",dict(confirmado=True,error_medido=True,segmento="rojo",
               error_y=10 if i<20 else 0,prediccion_error_px=0,confirmacion="segmento"),i)
        barras=s._indicadores_actuales()["darts"]
        self.assertEqual(barras["aprendizaje"]["entradas"]["mae_base_primeros20"],10.)
        self.assertEqual(barras["aprendizaje"]["entradas"]["mae_reciente"],0.)
        self.assertEqual(barras["precision"]["valor"],100)
        self.assertEqual(len(s.cfg["resultados_v55"]["darts"]),400)

    def test_mascara_ventana_privacidad(self):
        s=app()
        img=np.full((600,960,3),255,dtype=np.uint8)
        copia=m._difuminar_panel_chat_juego(img)
        self.assertEqual(copia[170,123,0],0)
        self.assertEqual(img[170,123,0],255)
        s._ventana=None
        s._grab=Mock()
        self.assertIsNone(s._captura_pantalla_fallo("sin_ventana"))
        s._grab.assert_not_called()
        self.assertFalse(s._cdp_revisar_si_aparece())
        self.assertNotIn("privado",json.dumps(diagnostico.sonda({"clave":"privado"})))

    def test_miniatura_con_mascara(self):
        r=m._Recopilacion()
        r.frame(np.full((600,960,3),255,dtype=np.uint8),"darts-vuelo")
        img=cv2.imdecode(np.frombuffer(r.frames[0]["jpeg"],np.uint8),1)
        h,w=img.shape[:2]
        self.assertLess(int(img[h//3,w//5].max()),8)

    def test_prioridad_por_modulo(self):
        s=app()
        s._asegurar_cd()
        s._limpiar_cooldowns_vencidos=lambda t:None
        completos=set()
        s._modulo_recop_completo=lambda k:k in completos
        self.assertEqual(s._actividad_disponible(100),"hoops")
        s._aviso_bloqueo_hasta={"hoops":140}
        self.assertEqual(s._actividad_disponible(130),"darts")
        self.assertEqual(s._actividad_disponible(141),"hoops")
        completos.add("hoops")
        self.assertEqual(s._actividad_disponible(141),"darts")
        completos.add("darts")
        self.assertIsNone(s._actividad_disponible(141))
        self.assertTrue(s._debe_minar(141))

    def test_tres_escalas(self):
        img=np.zeros((600,960,3),dtype=np.uint8)
        for escala in (1.,1.25,1.5):
            alto,ancho=cv2.resize(img,None,fx=escala,fy=escala).shape[:2]
            for x,y in [(500,380),(28,450),(321,198),(948,360)]:
                self.assertEqual(m._motivo_zona_prohibida_mineria(x*escala,y*escala,ancho,alto,panel_chat=True),
                                 m._motivo_zona_prohibida_mineria(x,y,960,600,panel_chat=True))


class Entregas(unittest.TestCase):
    def test_interrupcion_tras_zip_reanuda_solo_texto(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta=Path(carpeta)/"diagnostico-natalia.zip"
            ruta.write_bytes(b"uno")
            dev={}
            q=entregas.preparar(dev,ruta,"Prueba","recopilacion_completa","55")
            ruta.write_bytes(b"dos")
            self.assertEqual(Path(q["ruta"]).read_bytes(),b"uno")
            transporte=Mock(side_effect=[("solo_texto","falta texto"),("ok","confirmado")])
            entregas.enviar(q,transporte,carpeta,Mock(),None,Mock())
            entregas.terminar(dev,q,150,Mock())
            dev=json.loads(json.dumps(dev))
            q=dev["entrega_v55"]
            entregas.enviar(q,transporte,carpeta,Mock(),None,Mock())
            self.assertIsNone(transporte.call_args_list[-1].args[2])
            self.assertTrue(transporte.call_args_list[-1].args[3].startswith("solo_texto|"))
            entregas.terminar(dev,q,200,Mock())
            self.assertFalse(Path(q["ruta"]).exists())
            self.assertEqual(ruta.read_bytes(),b"dos")
            self.assertNotIn("entrega_v55",dev)

    def test_sin_respuesta_no_reenvia(self):
        q=entregas.preparar({},"sin.zip","Prueba","normal","55")
        tx=Mock(side_effect=[TimeoutError,("fallo_posible_duplicado","incierto")])
        with self.assertRaises(TimeoutError):
            entregas.enviar(q,tx,None,None,None,Mock())
        entregas.enviar(q,tx,None,None,None,Mock())
        self.assertIsNone(tx.call_args.args[2])
        enviar=Mock()
        self.assertEqual(entregas.comprobar("verificar_zip|a.zip","v",lambda s:False,enviar)[0],
                         "fallo_posible_duplicado")
        self.assertEqual(entregas.comprobar("verificar_zip|a.zip","v",lambda s:True,enviar)[0],"ok")
        enviar.assert_not_called()

    def test_chat_exacto_sin_homonimos(self):
        import whatsapp_ventana as w
        for ancho in (680,1200):
            def linea(t,y):
                return dict(texto=t,x=20,y=y,w=80,h=20)
            vista=w._Vista([linea("Obtener WhatsApp para Windows",30),linea("Natalia",140),
                            linea("Natalia",200)],ancho,780)
            self.assertIsNone(vista.resultado_chat("Natalia"))
            self.assertTrue(w._es_banner_obtener_whatsapp("Obtener WhatsApp para Windows"))
            self.assertIsNone(vista.buscador)

    def test_cambio_de_chat(self):
        dev={}
        entregas.preparar(dev,"virtual.zip","A","motivo","55")
        with self.assertRaises(ValueError):
            entregas.preparar(dev,"virtual.zip","B","motivo","55")


class Instalacion(unittest.TestCase):
    def test_archivos_iguales_y_rollback(self):
        with tempfile.TemporaryDirectory() as carpeta:
            raiz=Path(carpeta)
            nuevo={"igual.py":b"x=1","cambio.py":b"x=2","nuevo.py":b"x=3"}
            for nombre,datos in {"igual.py":b"x=1","cambio.py":b"x=1",
                    "igual.py.bak":b"antiguo","nuevo.py.bak":b"obsoleto","sesion.json":b"sesion",
                    "calibracion.json":b"cal","diagnostico-natalia.zip":b"diag"}.items():
                (raiz/nombre).write_bytes(datos)
            datos=dict(archivos=[dict(ruta_repo=k,destino=k,sha256=hashlib.sha256(v).hexdigest()) for k,v in nuevo.items()])
            cli=SimpleNamespace(leer_archivo=nuevo.get,leer_archivo_api=nuevo.get)
            self.assertTrue(desarrollo.aplicar_actualizacion(cli,datos,carpeta)[0])
            cambios=list(datos["_cambios"])
            self.assertEqual(len(cambios),2)
            self.assertTrue(desarrollo.aplicar_actualizacion(cli,datos,carpeta)[0])
            self.assertEqual(datos["_cambios"],[])
            ok,errores=desarrollo.restaurar_respaldo(carpeta,cambios)
            self.assertFalse(errores)
            self.assertEqual(len(ok),2)
            self.assertFalse((raiz/"nuevo.py").exists())
            self.assertEqual((raiz/"igual.py.bak").read_bytes(),b"antiguo")
            self.assertEqual((raiz/"cambio.py").read_bytes(),b"x=1")
            for k,v in (("calibracion.json",b"cal"),("sesion.json",b"sesion"),("diagnostico-natalia.zip",b"diag")):
                self.assertEqual((raiz/k).read_bytes(),v)

    def test_revision_fija(self):
        rutas=[]
        def leer(url):
            rutas.append(url)
            if "commits/main" in url:
                return json.dumps({"sha":"a"*40}).encode()
            return json.dumps({"version":"2026.12.18-55","archivos":[]}).encode()
        cliente=desarrollo.GitHubLectura(leer)
        vista=desarrollo.revisar_version(cliente,"2026.12.18-54")
        self.assertEqual(vista["revision"],"a"*40)
        self.assertIn("a"*40,rutas[-1])
        self.assertEqual(set(vista["vistas"]),{"api","raw"})

    def test_importacion_real(self):
        ok,detalle=desarrollo.verificar_salud(str(RUTA),[p.name for p in RUTA.glob("*.py")])
        self.assertTrue(ok,detalle)


class Ciclo56(unittest.TestCase):
    def preparar_cierre(self):
        s=app()
        s._mineria_desde=990.
        s._stats_mineria["minando_desde"]=990.
        s._cal={"tabla":{"0.5":{}},"pendientes":[.35],"fase":"barrido"}
        s._mineria_cal_persistir=Mock()
        return s

    def test_f9_durante_fin_por_cooldown(self):
        import threading
        s=self.preparar_cierre()
        entra=threading.Event()
        salir=threading.Event()
        errores=[]
        def lento(**kw):
            if not entra.is_set():
                entra.set()
                salir.wait(3)
        def finalizar():
            try:
                s._terminar_mineria("venció un cooldown")
            except Exception as e:
                errores.append(str(e))
        s._mineria_cal_persistir.side_effect=lento
        with patch.object(m,"log") as registro,patch.object(m.time,"time",return_value=1000):
            hilo=threading.Thread(target=finalizar)
            hilo.start()
            try:
                self.assertTrue(entra.wait(2))
                entrada.cancelar(s,True)
                s._terminar_mineria("parada de emergencia")
                s._soltar_mouse.assert_called_once()
            finally:
                salir.set()
                hilo.join(3)
            self.assertFalse(hilo.is_alive())
            self.assertEqual(errores,[])
            self.assertEqual(s._mineria_cal_persistir.call_count,1)
            self.assertEqual(sum(c.args[0]=="MINERIA_FIN" for c in registro.call_args_list),1)
        self.assertFalse(s._mineria_activa)
        self.assertEqual(s._stats_mineria["tiempo_minando_s"],10)
        self.assertIsNone(s._cal)

    def test_manual_no_se_pierde_en_transicion(self):
        s=app()
        escena(s,"GOLD ORE")
        s.cfg["mineria_ctrl_manual_s"]=.4
        s._recurso_actual=None
        s._contexto_candidato={"veces":1}
        self.assertEqual(s._mineria_intervalo_manual(),.4)
        self.assertFalse(s._mineria_necesita_calibracion())
        s._contexto_candidato=None
        self.assertFalse(s._mineria_necesita_calibracion())
        escena(s,"OAK LOG")
        self.assertIsNone(s._mineria_intervalo_manual())

    def test_pausa_calibracion_solo_para_objeto_valido(self):
        for recurso in ("OAK LOG","GOLD ORE"):
            s=app()
            base,img,objs=preparar(s,recurso)
            s._cal={"tabla":{"0.5":{}},"pendientes":[.35],"fase":"barrido"}
            s._mineria_cal_persistir=Mock()
            falsos=[dict(o,clicable=False) for o in objs]
            self.assertFalse(paso(s,img,1003,falsos))
            s._click.assert_not_called()
            self.assertIsNotNone(s._cal)
            self.assertTrue(paso(s,img,1004,objs))
            s._mineria_cal_persistir.assert_called_once()
            self.assertIsNone(s._cal)
            self.assertEqual(s._click.call_count,1)
            self.assertTrue(any(e.get("estado")=="descartado" for e in s._recogida_eventos))

    def test_inventario_pendiente_y_pausa_no_permiten_clic(self):
        for causa in ("_mineria_inv_abierto","_contexto_candidato","_mineria_sin_foco","_mineria_recogida_pausa_hasta"):
            s=app()
            base,img,objs=preparar(s)
            setattr(s,causa,None if causa=="_mineria_inv_abierto" else 1200)
            s._cal={"fase":"localizar"}
            self.assertFalse(paso(s,img,1003,objs))
            s._click.assert_not_called()
            self.assertTrue(s._cal)
            self.assertEqual(len(s._recogida_eventos),1)
            self.assertTrue(s._recogida_eventos[0]["motivo"])
            paso(s,img,1004,objs)
            self.assertEqual(len(s._recogida_eventos),1)

    def test_cancelar_durante_relectura(self):
        s=app()
        base,img,objs=preparar(s)
        s._debe_minar=lambda t: True
        s._auto_diag=Mock()
        s._releer_banner_programado=lambda t:entrada.cancelar(s,True)
        s._actualizar_avisos=Mock()
        s._mineria_cerrar_inventario=Mock()
        s._presionar_ctrl_derecho=Mock()
        self.assertFalse(s._paso_mineria(img,1004))
        s._actualizar_avisos.assert_not_called()
        s._mineria_cerrar_inventario.assert_not_called()
        s._presionar_ctrl_derecho.assert_not_called()
        s._click.assert_not_called()


    def test_ram_windows_y_error_lectura(self):
        import ctypes
        kernel=Mock()
        kernel.GetCurrentProcess.return_value=2**48+9
        api=Mock()
        def medir(handle,ptr,tam):
            self.assertEqual(handle,2**48+9)
            self.assertEqual(tam,8+9*ctypes.sizeof(ctypes.c_size_t))
            self.assertEqual(ptr._obj.cb,tam)
            ptr._obj.WorkingSetSize=143*1024**2
            ptr._obj.PrivateUsage=119*1024**2
            ptr._obj.PeakWorkingSetSize=201*1024**2
            return 1
        api.GetProcessMemoryInfo.side_effect=medir
        r=rendimiento.memoria_windows(kernel,api)
        self.assertEqual((r["ram_mb"],r["ram_privada_mb"],r["ram_pico_mb"]),(143,119,201))
        api.GetProcessMemoryInfo.side_effect=None
        for estado in (0,1):
            api.GetProcessMemoryInfo.return_value=estado
            self.assertIsNone(rendimiento.memoria_windows(kernel,api))

    def test_sin_viento_dos_lecturas_y_dato_caducado(self):
        s=app()
        s.cfg.update(wind_mph=8,wind_dir=1)
        s._viento_leido_t=1000
        m._actualizar_viento_visual(s,"calma",None,1001)
        self.assertIsNone(s.cfg["wind_mph"])
        revision=s._revision_viento
        m._actualizar_viento_visual(s,"calma",None,1001.5)
        self.assertEqual(s.cfg["wind_mph"],0)
        m._actualizar_viento_visual(s,"flecha",dict(viento_dir=1,viento_dir_x=1),1002)
        self.assertIsNone(s.cfg["wind_mph"])
        self.assertGreater(s._revision_viento,revision)
        s._viento_leido_t=1002
        s.cfg.update(wind_mph=8,wind_dir=1)
        m._actualizar_viento_visual(s,None,None,1010)
        self.assertIsNone(s.cfg["wind_mph"])
        self.assertIsNone(s.cfg["wind_dir"])

    def test_panel_viento_exige_leyenda_y_fondo(self):
        im=np.zeros((1040,960,3),np.uint8)
        im[267:315,481:605]=(60,18,3)
        for x in range(507,536,7):
            im[278:286,x:x+4]=(246,188,124)
        self.assertIsNone(m._panel_viento(im))
        for x in range(508,536,7):
            im[298:304,x:x+5]=(251,250,248)
        im[295:304,508:513]=(251,250,248)
        cv2.circle(im,(734,292),10,(0,202,249),-1)
        for escala in (1.,.75,.5,1.5):
            f=cv2.resize(im,None,fx=escala,fy=escala,interpolation=cv2.INTER_AREA)
            self.assertEqual(m._panel_viento(f),"calma",escala)
            self.assertIsNone(m._direccion_flecha_viento(f))
        im[281:301,566:590]=(32,192,247)
        self.assertEqual(m._panel_viento(im),"flecha")
        self.assertIsNone(m._panel_viento(np.zeros_like(im)))

    def test_banner_parcial_no_gasta_un_intento(self):
        s=app()
        s.estado="aviso"
        s.estado_desde=999.7
        s._ultimo_intento_t=999
        s._ultimo_intento_actividad="hoops"
        s._banner_incompleto=True
        self.assertTrue(rendimiento.esperar_banner(s,"hoops",None,1000))
        self.assertFalse(rendimiento.esperar_banner(s,"darts",None,1000.2))
        self.assertTrue(rendimiento.esperar_banner(s,"hoops",None,1000.4))
        self.assertFalse(rendimiento.esperar_banner(s,"hoops",62,1000.7))
        self.assertTrue(rendimiento.esperar_banner(s,"hoops",None,1001))
        self.assertFalse(rendimiento.esperar_banner(s,"hoops",None,1002.8))
        s.estado="jugando"
        self.assertFalse(rendimiento.esperar_banner(s,"hoops",None,1003))

    def test_frase_incompleta_sin_plantillas_ni_ocr(self):
        s=app()
        im=np.zeros((1040,960,3),np.uint8)
        im[270:334,660:900]=(15,28,112)
        im[290:299,679:809]=(255,255,255)
        s._leer_digitos_banner=Mock(side_effect=AssertionError("plantillas prematuras"))
        s._ocr_banner_async=Mock(side_effect=AssertionError("OCR prematuro"))
        def parcial(*a):
            s._banner_segmentacion=dict(motivo="banner_parcial")
            return None,[],"darts"
        s._segmentar_banner=parcial
        s._recop_frame=s._recop_fase=s._recop_registrar=s._registrar_lectura_cd=Mock()
        with patch.object(m,"log"):
            for _ in range(2):
                self.assertEqual(s._detectar_banner(im),(None,"darts"))
                self.assertTrue(s._banner_incompleto)
        s._leer_digitos_banner.assert_not_called()
        s._ocr_banner_async.assert_not_called()

    def test_apertura_y_tiro_no_se_pisan(self):
        s=app()
        s._tiros_diag=[{"actividad":"darts","id":i,"resultado":None} for i in ("1T1","1T2","1T3")]
        rendimiento.registrar_inicio(s,"1T1",False,True,1001)
        rendimiento.registrar_inicio(s,"1T2",True,True,1002)
        self.assertEqual([h["resultado"] for h in s._tiros_diag],["inicio_fuera","inicio_en_tablero",None])
        self.assertFalse(s.cfg.get("resultados_v55"))

    def test_canastas_maximo_no_equivale_a_cruce(self):
        h=dict(pred_dy=-10,vel=110,error_x=61,escala_juego=1.,distancia_x_aro=540,
               resultado="acierto",confirmacion="aro_teletransportado",error_fuente="max_x")
        self.assertEqual(m._aprendizaje_permitido("acierto",h)[:2],(True,False))
        self.assertEqual(m._hoops_modelo_ajustar([h]*38,10),m._hoops_modelo_ajustar([],10))
        h.update(error_fuente="cruce_aro")
        self.assertTrue(m._aprendizaje_permitido("acierto",h)[1])
        self.assertNotEqual(m._hoops_modelo_ajustar([h],10),m._hoops_modelo_ajustar([],10))

    def test_orden_zip_reserva_mineria_y_secuencias(self):
        caps=["mineria-recogida-descartado-R1.jpg","mineria-recogida-clic-R2.jpg",
              "mineria-recogida-verificado-R2.jpg"]
        for i in range(10,40):
            for fase in ("antes","clic","resultado-acierto"):
                caps.append("2026-%s-tiro-%s-1T%d.jpg"%("darts" if i%2 else "hoops",fase,i))
        seleccion=diagnostico.ordenar_capturas(caps[::-1])
        self.assertCountEqual(seleccion,caps)
        self.assertCountEqual(seleccion[:3],caps[:3])
        self.assertEqual(sum("hoops" in n for n in seleccion[:39]),18)
        for i in range(3,39,3):
            self.assertEqual(len({n.split("-")[-1] for n in seleccion[i:i+3]}),1)

    def test_final_no_observable_y_primera_canasta(self):
        s=app()
        s._feedback_counts,s.intentos,s.sin_confirmar={},{},{}
        s._auto_diag=s._recop_registrar=s._recop_congelar=s._recop_contar=Mock()
        s._recop_progreso_guardar=s._marcar_aprendizaje=s._marcar_avance=Mock()
        s._captura_fallo=Mock()
        s._evento_tiro="123T45"
        s._tiros_diag=[{"actividad":"darts","id":s._evento_tiro}]
        with patch.object(m,"log"):
            s._resultado_auto("darts","fallo_arriba",dict(error_y=-130,confirmacion=None))
            self.assertEqual(s._tiros_diag[-1]["resultado"],"no_observable")
            self.assertIsNone(s._tiros_diag[-1]["error_resultado"])
            self.assertEqual(s._captura_fallo.call_args.args[0],"tiro-resultado-no_observable")
            s._evento_tiro="123T46"
            s._resultado_auto("hoops","acierto",dict(confirmacion="score"))
        self.assertEqual(s.cfg["aperturas_v55"]["hoops"]["aciertos"],1)

    def test_color_contradicho_por_vidas_no_entrena(self):
        s=app()
        s._darts_vidas_est=3
        s._resultado_auto=Mock()
        s._registrar_modelo_dardos=Mock()
        s._viento_refrescar=Mock()
        d=dict(rojo_cx=720,rojo_cy=341,mano=[200,356],vidas_est=3)
        tiro=dict(det=d,observaciones=[],score_antes=10,score_despues=10)
        with patch.object(m,"y_en_tablero_detalle",return_value=(398,True,{})), \
             patch.object(m,"_contar_vidas_dardos",return_value=2), \
             patch.object(m,"_segmento_dardos_en",return_value="verde"), \
             patch.object(m,"_bust_visual",return_value=False):
            s._resolver_tiro_dardos(tiro,np.zeros((600,960,3),np.uint8))
        s._registrar_modelo_dardos.assert_not_called()
        modo,res,detalle=s._resultado_auto.call_args.args
        self.assertEqual((res,detalle["confirmacion"],detalle["segmento"]),("fallo","vidas",None))
        self.assertEqual(m._aprendizaje_permitido(res,detalle)[:2],(True,False))


    def test_panel_nuevo_con_pixel_central_intacto(self):
        s=app()
        base,img,objs=preparar(s)
        pos=tuple(round(objs[0][k]) for k in ("x","y"))
        s._validacion_objeto=(img,pos,"perfil",s._ventana,m._motivo_zona_prohibida_mineria)
        cambio=img.copy()
        cambio[:,:260]=240
        s._grab=lambda:(cambio,None)
        self.assertFalse(recogida.comprobar_punto(s,pos))
        s._grab=lambda:(img.copy(),None)
        self.assertTrue(recogida.comprobar_punto(s,pos))
        s._mineria_inv_abierto=None
        self.assertFalse(recogida.comprobar_punto(s,pos))

    def test_recorrido_de_inventario_a_nodo_y_recogida(self):
        for recurso,intervalo in (("GOLD ORE",.40),("OAK LOG",.65)):
            with self.subTest(recurso=recurso):
                s=app()
                fondo,img=escena(s,recurso)
                s.cfg["mineria_ctrl_manual_s"]=.4
                s.cfg["minar_talar_manual_s"]={"talar":.65}
                s._mineria_activa=False
                s._debe_minar=lambda t:True
                s._actividades_permitidas=lambda:[]
                s._activar_ventana_juego=s._releer_banner_programado=s._mineria_observar_respuesta=Mock()
                s._actualizar_xp=s._recop_fase=Mock()
                s._mineria_cal_iniciar=Mock()
                s._presionar_ctrl_derecho=Mock(return_value=True)
                def inventario(frame,t):
                    s._mineria_inv_abierto=t<1001
                s._mineria_cerrar_inventario=inventario
                def avisos(frame,t):
                    s._impacto_xp=(t,s._contexto_clave_actual)
                s._actualizar_avisos=avisos
                with patch.object(m,"log"):
                    for t,f in ((1000,img),(1002,fondo),(1004,img),(1006,img),(1008,img)):
                        with patch.object(m.time,"time",return_value=t):
                            self.assertTrue(s._paso_mineria(f,t))
                            if t<=1002:
                                s._click.assert_not_called()
                    s._click.assert_called_once()
                    s._mineria_cal_iniciar.assert_not_called()
                    self.assertEqual(s._ctrl_intervalo,intervalo)
                    s._ultimo_recurso=(1009,recurso,s._contexto_clave_actual)
                    with patch.object(m.time,"time",return_value=1010):
                        s._paso_mineria(fondo,1010)
                        s._terminar_mineria("fin de prueba")
                self.assertEqual(s._tramos_mineria[-1]["verificados"],1)
                self.assertEqual(s._tramos_mineria[-1]["clics"],1)

    def test_f9_durante_guardado_no_emite_clic(self):
        s=app()
        base,img,objs=preparar(s)
        s._cal={"fase":"barrido"}
        s._mineria_cal_persistir=lambda **kw:entrada.cancelar(s,True)
        self.assertFalse(paso(s,img,1003,objs))
        s._click.assert_not_called()
        self.assertIsNone(s._mineria_pendiente)

    def test_tercer_rojo_separa_recompensa_y_corazones(self):
        for vidas,confirmada in ((None,False),(3,False),(4,True)):
            s=app()
            s._darts_vidas_est=3
            s._darts_rojos_partida=2
            s._registrar_modelo_dardos=Mock()
            s._resultado_auto=Mock()
            s._viento_refrescar=Mock()
            d=dict(rojo_cx=720,rojo_cy=341,mano=[200,356],vidas_est=3)
            tiro=dict(det=d,observaciones=[],score_antes=10,score_despues=15)
            with patch.object(m,"y_en_tablero_detalle",return_value=(341,True,{})), \
                 patch.object(m,"_contar_vidas_dardos",return_value=vidas), \
                 patch.object(m,"_segmento_dardos_en",return_value="rojo"), \
                 patch.object(m,"_bust_visual",return_value=False),patch.object(m,"log"):
                s._resolver_tiro_dardos(tiro,np.zeros((600,960,3),np.uint8))
            modo,res,detalle=s._resultado_auto.call_args.args
            self.assertTrue(detalle["vida_prevista"])
            self.assertEqual(detalle["suma_vida"],confirmada)
            self.assertEqual(detalle["vidas_despues"],4 if confirmada else 3)


class Continuidad(unittest.TestCase):
    """Reloj controlado, capturas simuladas y mandos desconectados."""
    def minero(self,cerrar=1):
        s=app()
        s.cfg["mineria_ctrl_manual_s"]=.45
        s._mineria_activa=False
        s._debe_minar=lambda t:True
        s._actividades_permitidas=lambda:[]
        s._activar_ventana_juego=s._releer_banner_programado=Mock()
        s._mineria_observar_respuesta=s._actualizar_xp=s._recop_fase=Mock()
        s._actualizar_avisos=s._contexto_actualizar=s._soltar_ctrl=s._auto_diag=Mock()
        s._presionar_ctrl_derecho=Mock(return_value=True)
        s._detectar_minerales=Mock(return_value=[])
        s._buscar_plantilla=Mock(side_effect=lambda f,n:s._click.call_count<cerrar)
        s._buscar_items=Mock(return_value=(860,550,.99,1.))
        return s

    def secuencia(self,s,instantes):
        img=np.zeros((600,960,3),np.uint8)
        with patch.object(m,"log"),patch.object(recogida,"descarte"):
            for t in instantes:
                with patch.object(m.time,"time",return_value=t):
                    s._paso_mineria(img,t)
                    s._paso_mineria(None,t+.01)

    def test_espera_inicial_sin_imagen_no_teclea(self):
        s=self.minero()
        with patch.object(m,"log"):
            s._paso_mineria(None,1000)
        s._presionar_ctrl_derecho.assert_not_called()

    def test_cierre_a_frecuencia_normal_y_rapida(self):
        for dt in (.45,.06):
            for intentos in (1,2):
                with self.subTest(dt=dt,intentos=intentos):
                    s=self.minero(intentos)
                    self.secuencia(s,[1000+dt*i for i in range(int(7/dt))])
                    self.assertIs(s._mineria_inv_abierto,False)
                    self.assertEqual(s._click.call_count,intentos)
                    t=s._presionar_ctrl_derecho.call_args_list[0].args[0]
                    self.assertGreaterEqual(t,1000+2*intentos)
                    self.assertLess(t,1000+2*intentos+1)
                    self.assertAlmostEqual(t,s._stats_mineria["minando_desde"],places=2)
                    self.assertTrue(s._detectar_minerales.called)

    def test_inventario_persistente_admite_cierre_manual(self):
        s=self.minero(100)
        self.secuencia(s,[1000+.45*i for i in range(34)])
        s._presionar_ctrl_derecho.assert_not_called()
        s._detectar_minerales.assert_not_called()
        self.assertEqual(s._click.call_count,2)
        s._buscar_plantilla.side_effect=lambda f,n:False
        self.secuencia(s,[1016,1016.45,1016.9,1017.35])
        self.assertTrue(s._presionar_ctrl_derecho.called)
        self.assertEqual(s._click.call_count,2)

    def test_inventario_sin_items_no_adivina(self):
        s=self.minero()
        s._buscar_items.return_value=None
        self.secuencia(s,[1000+.45*i for i in range(12)])
        s._presionar_ctrl_derecho.assert_not_called()
        s._click.assert_not_called()
        s._buscar_plantilla.side_effect=lambda f,n:False
        self.secuencia(s,[1006,1006.45,1006.9,1007.35])
        self.assertTrue(s._presionar_ctrl_derecho.called)
        s._click.assert_not_called()

    def test_movimiento_de_mouse_entre_comprobaciones(self):
        s=self.minero()
        s._mineria_mouse_movido=lambda:s._mineria_mouse_esperado is not None
        self.secuencia(s,[1000+.45*i for i in range(12)])
        s._presionar_ctrl_derecho.assert_not_called()
        self.secuencia(s,[1006+.45*i for i in range(12)])
        self.assertEqual(s._click.call_count,1)
        self.assertTrue(s._presionar_ctrl_derecho.called)

    def lanzador(self):
        s=app()
        s._ventana=(0,0,960,1040)
        s._last_seen={"hand":[340.,562.],"red":[890,532]}
        s.cfg.update(darts_hand=[340.,562.],darts_red=[890,532])
        s._learn={"modo":None}
        s._es_rechazado=lambda *args:False
        s._modo_actual=lambda:"darts"
        s._marcar_avance=s._set_estado=s._viento_refrescar=s._recop_registrar=Mock()
        s._tablero_ultimo_t=1000
        return s

    def dardo(self,x,y,angulo=-28,full=(960,1040),esc=.5):
        w,h=full
        k=w/960
        a=np.radians(angulo)
        imagen=np.full((h,w,3),(150,65,32),np.uint8)
        cv2.line(imagen,(x,y),(x+round(62*k*np.cos(a)),y+round(62*k*np.sin(a))),
                 (190,194,196),max(2,round(3*k)))
        cv2.circle(imagen,(x,y),round(7*k),(250,202,17),-1)
        return cv2.resize(imagen,(round(w*esc),round(h*esc)))

    def test_aprendizaje_corrige_recorte_en_memoria(self):
        s=self.lanzador()
        s._prev_por_modo={"hoops":(998,300,0),"darts":(999,1,0),"darts_mano":(999,561,3)}
        for i in range(6):
            det={"red":{"cx":925,"cy":559},"arm":(-.5+.03*i,[208+i%3,498])}
            with patch.object(m.time,"time",return_value=1000+.23*i),patch.object(m,"log"):
                listo=s._aprender("darts",det,(960,1040))
        self.assertTrue(listo)
        self.assertEqual(s._roi_centers("darts"),([209,498],[925,559]))
        self.assertEqual(set(s._prev_por_modo),{"hoops"})

    def test_cambio_de_plataforma_tambien_en_partida(self):
        for usar_cfg in (True,False):
            s=self.lanzador()
            f=self.dardo(208,498)
            if usar_cfg:
                s.cfg["darts_hand"]=[209,500]
            self.assertIsNotNone(s._detectar_dardo(f,(960,1040)))
            with patch.object(m,"detect_red",return_value={"cx":925,"cy":559}), \
                 patch.object(m.time,"time",return_value=1000),patch.object(m,"log"):
                _,fuego,d=s._step_darts_real(f,(0,0),.5,(960,1040),None,None)
            self.assertFalse(fuego)
            self.assertTrue(d["arm"],d)
            self.assertAlmostEqual(s._last_seen["hand"][0],208,delta=2)
            self.assertAlmostEqual(s._last_seen["hand"][1],498,delta=2)
            s._click.assert_not_called()

    def test_reducido_ambiguo_se_verifica_sobre_el_original(self):
        s=self.lanzador()
        full=(960,1040)
        imagen=self.dardo(204,497,esc=1.)
        mitad=cv2.resize(imagen,(480,520))
        with patch.object(m,"detect_red",return_value={"cx":920,"cy":552,"h":50}), \
             patch.object(m.time,"time",return_value=1000),patch.object(m,"log"):
            _,fire,d=s._step_darts_real(mitad,(0,0),.5,full,None,None,imagen)
        self.assertTrue(d["arm"])
        self.assertFalse(fire)
        self.assertAlmostEqual(s._last_seen["hand"][0],204,delta=2)
        s._click.assert_not_called()

    def test_terreno_fuera_de_referencias_y_dos_resoluciones(self):
        for w,h in ((960,1040),(1440,860)):
            s=self.lanzador()
            x,y=round(.14*w),round(.47*h)
            f=self.dardo(x,y,-32,(w,h))
            arm,info=s._buscar_dardo(f,(0,0),.5,(w,h),[])
            self.assertIsNotNone(arm,info)
            self.assertEqual(info["pista"],"cola")
            self.assertAlmostEqual(arm[1][0],x,delta=3)
            self.assertAlmostEqual(arm[1][1],y,delta=3)

    def test_reubicacion_hasta_una_decision_con_margen(self):
        s=self.lanzador()
        s.cfg.update(m.DEFAULTS)
        s._sin_clic_desde=996
        s._darts_vidas_est=1
        full=(960,1040)
        rojo={"cx":925,"cy":550,"h":48}
        decisiones=[]
        for i,ang in enumerate((-33,-28,-23,-18,-13,-8,-10,-14,-18,-22,-27,-31,-34)):
            original=self.dardo(208,498,ang,full,esc=1.)
            def recorte(sct,mon,x0,y0,x1,y1):
                x,y=max(0,int(x0)),max(0,int(y0))
                return original[y:int(y1),x:int(x1)],(x,y)
            s._grab_roi=recorte
            with patch.object(m,"detect_red",return_value=rojo),patch.object(m,"log"), \
                 patch.object(m.time,"time",return_value=1000+.07*i):
                if not i:
                    _,fire,d=s._step_darts_real(cv2.resize(original,(480,520)),(0,0),.5,
                                                 full,None,None,original)
                else:
                    _,fire,d=s._step_darts_real(None,None,1.,full,None,None)
            if i<2:
                self.assertFalse(fire)
            if fire:
                decisiones.append(d)
                self.assertLessEqual(abs(d["prediccion_error_px"]),d["compuerta_rojo_px"]+.1)
                break
        self.assertTrue(decisiones)
        self.assertFalse(s._click.called)

    def test_inmovil_o_rojo_de_cache_no_confirman(self):
        s=self.lanzador()
        for i in range(18):
            with patch.object(m.time,"time",return_value=1000+.07*i),patch.object(m,"log"):
                v=s._mano_confirmada((-.4 if i<10 else -.4+.03*(i-10),[214,490]),
                      {"cx":925,"cy":550},"visto" if i<10 else "cache",(960,1040),{})
            self.assertFalse(v)

    def test_perdida_acumulada_solo_con_exit_visible_y_confirmado(self):
        s=self.lanzador()
        s._partidas={"darts":{"en_curso":True,"desde":999}}
        s.estado="jugando"
        s.actividad="darts"
        s._partida_cerrar=Mock()
        s._buscar_items=Mock(return_value=None)
        s._minijuego_en_pantalla=Mock(return_value=("darts",{"tablero":{"red":True}}))
        img=np.zeros((1040,960,3),np.uint8)
        d={"razon_no_clic":"sin_dardo","red":True,"rojo_fuente":"visto"}
        with patch.object(m,"log"):
            for i in range(107):
                if i in (40,80):
                    s._last_complete=1000+.5*i
                s._vigilar_mano(d,1000+.5*i,img)
            s._click.assert_not_called()
            cv2.rectangle(img,(898,765),(950,782),(214,173,112),-1)
            for i in range(12):
                s._vigilar_mano(d,1056.+i,img)
            self.assertEqual(s._click.call_count,3)
            s._partida_cerrar.assert_not_called()
            s._minijuego_en_pantalla.return_value=(None,{})
            s._buscar_items.return_value=(610,775,.97,1.)
            self.assertTrue(s._vigilar_mano({"red":False},1069.,np.zeros_like(img)))
            s._partida_cerrar.assert_called_once()
            self.assertIsNone(s._perdida_mano)

    def test_angulo_pausa_y_vuelo_cortan_el_reloj(self):
        s=self.lanzador()
        s.estado="jugando"
        s._partidas={"darts":{"en_curso":True,"desde":999}}
        perdido=dict(red=True,razon_no_clic="sin_dardo",rojo_fuente="visto")
        for i in range(3):
            self.assertFalse(s._vigilar_mano(perdido,1000+i,None))
            self.assertIsNotNone(s._perdida_mano)
            s._tiro_pendiente={"t":1000} if i==1 else None
            if i==2:
                entrada.cancelar(s,True)
            nuevo={"angulo_deg":-31,"razon_no_clic":"angulo_aun_no_llega_al_objetivo"} if not i else perdido
            self.assertFalse(s._vigilar_mano(nuevo,1100+i,None))
            self.assertIsNone(s._perdida_mano)
            s._tiro_pendiente=None
        s._click.assert_not_called()

    def test_titulo_con_panel_lateral_y_actividad_previa(self):
        s=app()
        s.estado="aviso"
        s._asegurar_cd()
        s._ultimo_intento_actividad="darts"
        s._ultimo_intento_t=1000.
        s._banner_base={"actividad":"hoops","segundos":165}
        for hueco,esperada in ((36,"darts"),(60,"hoops"),(48,None)):
            f=np.zeros((60,250),np.uint8)
            f[10:12,10:104-hueco//2]=255
            f[10:12,104+hueco//2:198]=255
            f[8:16,90:119:4]=255
            f[10:16,215:239:3]=255
            leida=s._titulo_entre_lineas(f)
            self.assertEqual(leida,esperada)
            self.assertEqual(s._banner_confirma(leida,13,1004),"darts" if esperada=="darts" else None)
        self.assertIsNone(s._titulo_entre_lineas(np.zeros_like(f)))

    def test_f9_durante_comprobacion_inventario(self):
        s=self.minero()
        def detener(f,n):
            entrada.cancelar(s,True)
            return False
        s._buscar_plantilla.side_effect=detener
        self.secuencia(s,[1000,1000.45])
        s._presionar_ctrl_derecho.assert_not_called()
        s._click.assert_not_called()

    def test_espera_completa_no_se_cuenta_como_trabajo(self):
        s=self.minero(5)
        self.secuencia(s,[1000+i*.45 for i in range(12)])
        with patch.object(m,"log"),patch.object(m.time,"time",return_value=1006):
            t=m._tasas_mineria(s._stats_mineria,1006)
            s._terminar_mineria("prueba")
        self.assertEqual(t["tiempo_minando_s"],0)
        self.assertEqual(s._stats_mineria["tiempo_minando_s"],0)
        self.assertEqual(s._tramos_mineria[-1]["espera_inventario_s"],6.)
        self.assertEqual(s._tramos_mineria[-1]["intentos_cierre"],2)
        self.assertGreater(s._tramos_mineria[-1]["lecturas_inventario"],2)


class ProteccionDelMapa(unittest.TestCase):
    def mapa(self):
        s=app()
        s._ventana=(20,30,960,1040)
        fondo=np.random.default_rng(80).integers(66,91,(1040,960,3),dtype=np.uint8)
        s._contexto_clave_actual="mina"
        s._recurso_actual="GOLD ORE"
        s._perfiles_minar_talar()["mina"]=dict(recurso="GOLD ORE",familia="minar",
                                            huella=m._huella_escena(fondo),cal={})
        s._impacto_xp=(1000,"mina")
        return s,fondo

    def poner_oro(self,fondo,x=305,y=580):
        plantilla=cv2.imread(str(RUTA/"plantillas"/"mineral-oro.png"))
        f=fondo.copy()
        f[y-8:y+9,x-9:x+9]=plantilla[11:28,:18,::-1]
        return f

    def talentos(self,fondo):
        f=fondo.copy()
        f[319:727,585:950]=[181,145,91]
        for y in (424,493,562):
            for x in range(611,908,65):
                f[y:y+48,x:x+48]=[150,167,180]
        return f

    def test_barra_fuera_del_suelo_en_ventana_alta(self):
        for escala in (.75,1,1.25,1.5,2):
            for x in (145,473,585,663,874):
                self.assertTrue(m._motivo_zona_prohibida_mineria(
                         x*escala,756*escala,960*escala,1040*escala))
            self.assertIsNone(m._motivo_zona_prohibida_mineria(
                         280*escala,555*escala,960*escala,1040*escala))

    def test_ambas_rutas_bloquean_objeto_sobre_botones(self):
        for via in ("rutina","hoops","darts"):
            s,fondo=self.mapa()
            d=dict(clicable=True,x=650,y=755,tipo="desconocido",fuente="temporal_nuevo",
                   confianza=.91)
            paso(s,fondo,1002,[d],via)
            s._click.assert_not_called()
            s._validacion_objeto=(fondo,(650,755),"mina",s._ventana,m._motivo_zona_prohibida_mineria)
            s._grab=lambda:(fondo,None)
            self.assertFalse(recogida.comprobar_punto(s,(650,755)))

    def test_oro_inicial_oscilando_se_revalida_antes_del_clic(self):
        s,fondo=self.mapa()
        for i in range(3):
            f=self.poner_oro(fondo,y=580+2*i)
            objetos=buscar(s,f,1000+i)
            if i<2:
                self.assertFalse(any(d["clicable"] for d in objetos))
        validos=[d for d in objetos if d["clicable"]]
        self.assertEqual(len(validos),1,objetos)
        pos=tuple(round(validos[0][k]) for k in ("x","y"))
        self.assertAlmostEqual(pos[1],584,delta=2)
        grabado=self.poner_oro(fondo,y=580)
        def clic(p,**kwargs):
            s._grab=lambda:(grabado,None)
            self.assertTrue(recogida.comprobar_punto(s,p))
            s._grab=lambda:(fondo,None)
            self.assertFalse(recogida.comprobar_punto(s,p))
            return p,p
        s._click.side_effect=clic
        with patch.object(m.time,"time",return_value=1002):
            self.assertTrue(paso(s,f,1002,objetos))
        self.assertEqual(s._mineria_recogidos,0)
        s._ultimo_recurso=(1003,"GOLD ORE","mina")
        s._impacto_xp=(1003,"mina")
        paso(s,fondo,1004,[])
        self.assertEqual(s._mineria_recogidos,1)

    def test_oro_sin_actividad_o_en_otro_perfil(self):
        for nombre in ("GOLD ORE","OAK LOG","COPPER ORE"):
            s,fondo=self.mapa()
            s._perfil_actual().update(recurso=nombre,familia=m._familia_recurso(nombre))
            s._recurso_actual=nombre
            if nombre=="GOLD ORE":
                s._impacto_xp=(0,None)
            for i in range(5):
                self.assertFalse(any(o["clicable"] for o in buscar(s,self.poner_oro(fondo),1000+i)))

    def test_talentos_pausa_y_conserva_el_perfil_y_el_intervalo(self):
        s,fondo=self.mapa()
        s.cfg["minar_talar_manual_s"]={"minar":.45}
        s._mineria_activa=False
        s._debe_minar=lambda t:True
        s._actividades_permitidas=lambda:[]
        s._activar_ventana_juego=s._releer_banner_programado=s._soltar_ctrl=Mock()
        s._mineria_observar_respuesta=s._actualizar_xp=s._recop_fase=s._actualizar_avisos=Mock()
        s._contexto_actualizar=Mock()
        s._detectar_minerales=Mock(return_value=[])
        s._presionar_ctrl_derecho=Mock(return_value=True)
        s._mineria_cal_iniciar=Mock()
        s._buscar_plantilla=Mock(return_value=None)
        abierto=self.talentos(fondo)
        with patch.object(m,"log"):
            for t in (1000,1002,1004,1006):
                s._paso_mineria(abierto,t)
                s._paso_mineria(None,t+.2)
            s._contexto_actualizar.assert_not_called()
            s._mineria_cal_iniciar.assert_not_called()
            s._presionar_ctrl_derecho.assert_not_called()
            s._click.assert_not_called()
            for t in (1008,1008.45,1009.1,1010):
                s._paso_mineria(fondo,t)
        self.assertTrue(s._presionar_ctrl_derecho.called)
        self.assertEqual(s._ctrl_intervalo,.45)
        s._mineria_cal_iniciar.assert_not_called()

    def test_barra_misma_familia_no_pierde_la_primera_parte(self):
        s,_=self.mapa()
        def leer(n):
            s._aplicar_lectura_xp(dict(actual=n,total=10000,texto=str(n)))
        with patch.object(m,"log"):
            leer(540)
            leer(700)
            s._perfiles_minar_talar()["otra"]=dict(s._perfil_actual())
            s._contexto_cambiar("otra",1001,"prueba")
            leer(765)
        self.assertEqual(s._stats_mineria["xp_ganada_barra"],225)

    def test_avisos_y_botones_protegidos_con_bandas_y_sin_bandas(self):
        for alto in (573,1040):
            for k in (.75,1,1.25,1.5):
                tope=(alto-573)/2.
                def zona(x,y):
                    return m._motivo_zona_prohibida_mineria(x*k,(y+tope)*k,960*k,alto*k)
                self.assertEqual(zona(75,467),"avisos_de_recursos")
                self.assertEqual(zona(675,516),"hud")
                self.assertIsNone(zona(235,328))

    def test_inventario_relee_si_cambia_el_panel_o_pasan_30_s(self):
        s,f=self.mapa()
        s._inv_mapa=recogida.franja_inventario(f)
        s._chequeo_inventario=1000
        self.assertTrue(recogida.mapa_sin_cambios(s,f,1029))
        self.assertFalse(recogida.mapa_sin_cambios(s,self.talentos(f),1001))
        self.assertFalse(recogida.mapa_sin_cambios(s,f,1030))
        self.assertFalse(recogida.mapa_sin_cambios(s,None,1003))

    def test_totales_de_sesion_mas_alla_de_la_ventana(self):
        s=app()
        for i in range(425):
            d=dict(confirmado=i<420,error_medido=True,error_y=-3,segmento="rojo",viento_mph=0)
            rendimiento.resultado(s,"darts","acierto" if i<420 else "no_observable",d,i)
        rendimiento.resultado(s,"hoops","corto",dict(confirmado=True),500)
        self.assertEqual(len(s.cfg["resultados_v55"]["darts"]),400)
        self.assertEqual(s._totales_tiros["darts"],dict(total=425,aciertos=420,fallos=0,
                         no_observables=5,con_color=420,rojos=420,errores_medidos=420,
                         suma_error_abs_norm=1260.,con_viento_leido=425))
        self.assertEqual(s._totales_tiros["hoops"]["fallos"],1)

    def test_componentes_conservan_geometria_y_centros(self):
        mascara=np.zeros((100,160),np.uint8)
        mascara[34:42,15:21]=255
        mascara[72:80,60:66]=255
        for esc in (1.,.5,.75):
            valores=m._components(mascara,(13,17),esc)
            for v,(x,y) in zip(valores,((15,34),(60,72))):
                self.assertEqual(v,dict(x=round(13+x/esc),y=round(17+y/esc),
                    w=round(6/esc),h=round(8/esc),area=round(48/esc**2),
                    cx=13+(x+2.5)/esc,cy=17+(y+3.5)/esc))
            self.assertEqual(len(valores),2)

    def test_viento_no_une_lineas_ni_admite_valores_distintos(self):
        for texto,valor in (("Wind 8 mph",8),("7 MPH 7mph",7),("Wind None",0),
                            ("Score 3\nmph",None),("103mph",None),("31 mph",None),
                            ("8 mph 3mph",None),("1.5 mph",None),("Wind",None)):
            self.assertEqual(m._parsear_barra_dardos_ocr(texto)["viento_mph"],valor,texto)

    def test_viento_lee_el_recorte_nativo_sin_duplicar_la_solicitud(self):
        s=app()
        f=np.zeros((520,480,3),np.uint8)
        original=np.full((1040,960,3),88,np.uint8)
        s._ocr_windows=Mock(return_value="3 mph")
        s._aplicar_barra_dardos=Mock()
        with patch.object(m,"log_error") as errores:
            hilo=s._viento_refrescar(f,forzar=True,original=original)
            self.assertIsNotNone(hilo)
            hilo.join(timeout=3)
            errores.assert_not_called()
        s._ocr_windows.assert_called_once()
        recorte=s._ocr_windows.call_args.args[0]
        self.assertEqual(recorte.shape[1],864)
        self.assertTrue((recorte==88).all())
        s._aplicar_barra_dardos.assert_called_once()
        self.assertEqual(s._aplicar_barra_dardos.call_args.args[0]["viento_mph"],3)

    def test_ocr_no_comparte_archivos_y_limpia_tras_un_error(self):
        s=app()
        f=np.zeros((24,120,3),np.uint8)
        rutas=[]
        def ejecutar(*args,**kw):
            ruta=Path(kw["env"]["IDLEON_OCR_RUTA"])
            rutas.append(ruta)
            if not ruta.is_file():
                raise RuntimeError("El OCR no tiene imagen")
            if len(rutas)==2:
                raise OSError("lectura interrumpida")
            return SimpleNamespace(stdout="7 mph",returncode=0)
        with tempfile.TemporaryDirectory() as carpeta,patch.object(m,"DATA_DIR",carpeta), \
                patch.object(m,"os",SimpleNamespace(name="nt",environ=os.environ,unlink=os.unlink)), \
                patch.object(m.subprocess,"run",side_effect=ejecutar),patch.object(m,"log"):
            self.assertEqual(s._ocr_windows(f,forzar=True),"7 mph")
            self.assertIsNone(s._ocr_windows(f,forzar=True))
            self.assertEqual(len(set(rutas)),2)
            self.assertFalse(any(ruta.exists() for ruta in rutas))

    def test_oro_antes_del_juego_da_tiempo_para_confirmar_y_no_duplica(self):
        for modo in ("darts","hoops"):
            s,base=self.mapa()
            f=self.poner_oro(base)
            buscar(s,base,1000)
            s._buscar_plantilla=lambda *a:None
            s._actualizar_avisos=s._contexto_actualizar=Mock()
            for i in range(5):
                with patch.object(m.time,"time",return_value=1001+i*.1):
                    self.assertTrue(s._recoger_ores_antes_minijuego(f,modo))
                    if i<3:
                        s._click.assert_not_called()
            self.assertEqual(s._click.call_count,1)
            s._ultimo_recurso=(1002,"GOLD ORE","mina")
            s._impacto_xp=(1002,"mina")
            with patch.object(m.time,"time",return_value=1003):
                self.assertFalse(s._recoger_ores_antes_minijuego(base,modo))
            self.assertEqual(s._mineria_recogidos,1)

    def test_un_oro_oscilando_no_cuenta_como_dos_puntos_fallidos(self):
        s,f=self.mapa()
        def candidato(y):
            return [dict(clicable=True,x=235,y=y,tipo="oro",fuente="icono_oro",confianza=.85)]
        self.assertTrue(paso(s,f,1001,candidato(559)))
        s._impacto_xp=(1004,"mina")
        paso(s,f,1005,candidato(561))
        self.assertEqual(s._mineria_no_recogidos,1)
        self.assertFalse(paso(s,f,1009,candidato(561)))
        self.assertEqual(s._click.call_count,1)
        self.assertTrue(paso(s,f,1111,candidato(561)))
        s._impacto_xp=(1112,"mina")
        paso(s,f,1115,candidato(558))
        self.assertEqual(len(s._mineria_sitios_no_recogidos),1)
        self.assertLess(s._mineria_recogida_pausa_hasta,1115)


class EnsenanzaPorClic(unittest.TestCase):
    def setUp(self):
        self.e=m.ensenanza
        self.s=app()
        self.s._buscar_plantilla=lambda *a:None
        self.s._minijuego_en_pantalla=lambda f:(None,{})
        self.s._leer_avisos=lambda f:([],[],[])
        self.base,self.con=escena(self.s)
        self.huella=self.s._ultima_huella
        self.pos=(428,362)

    def marca(self):
        return self.e.marcar(self.s,self.huella,"talar","OAK LOG",(390,311))

    def ejemplo(self,p):
        return self.e.comparar(self.s,m,p,(self.con,self.base,self.base),self.pos)[0]

    def dos(self):
        p=self.marca()
        for i in range(2):
            self.e.guardar(self.s,p,self.ejemplo(p),"OAK LOG","usuario")
        return p

    def test_aviso_visible_cambia_con_el_aprendizaje(self):
        s=self.s
        self.assertIn("árbol",self.e.aviso(s))
        s._fila_actividades=Mock()
        s._aviso_ensenanza=Mock()
        self.e.actualizar_aviso(s)
        self.e.actualizar_aviso(s)
        s._aviso_ensenanza.pack.assert_called_once()
        p=self.marca()
        self.assertIn("0/2",self.e.aviso(s))
        self.e.guardar(s,p,self.ejemplo(p),"OAK LOG","usuario")
        self.assertIn("1/2",self.e.aviso(s))
        self.e.guardar(s,p,self.ejemplo(p),"OAK LOG","usuario")
        self.assertEqual(self.e.aviso(s),"")
        self.e.actualizar_aviso(s)
        s._aviso_ensenanza.pack_forget.assert_called_once()
        self.assertEqual(self.e.resumen(s)["listos"],1)
        s._ultima_huella=[0]*432
        self.assertIn("árbol",self.e.aviso(s))

    def test_no_solicitar_clic_fuera_de_mineria(self):
        s=self.s
        for campo,valor in (("running",False),("estado","jugando"),("_mineria_inv_abierto",True),
                           ("_talentos_abierto",True),("_contexto_candidato",{"t":1}),
                           ("_dev_enviando",True),("_mineria_activa",False)):
            with patch.object(s,campo,valor,create=True):
                self.assertFalse(self.e.aviso(s))
        s._hacer=lambda:{"minar":False}
        self.assertFalse(self.e.aviso(s))

    def test_aprender_dos_troncos_reconocer_y_revalidar(self):
        p=self.dos()
        s=self.s
        s.cfg=json.loads(json.dumps(s.cfg))
        self.assertEqual(self.e.vigente(s),p)
        for t in (1000,1001,1002):
            objetos=buscar(s,self.con,t)
            if t<1002:
                self.assertFalse(any(d["clicable"] for d in objetos))
        self.assertTrue(any(d["clicable"] for d in objetos),objetos)
        self.assertEqual(objetos[0]["fuente"],"demostracion")
        def clic(pos,**kw):
            s._grab=lambda:(self.con,None)
            self.assertTrue(recogida.comprobar_punto(s,pos))
            s._grab=lambda:(self.base,None)
            self.assertFalse(recogida.comprobar_punto(s,pos))
            return pos,pos
        s._click.side_effect=clic
        with patch.object(m.time,"time",return_value=1002):
            self.assertTrue(paso(s,self.con,1002,objetos))
        self.assertEqual(s._mineria_recogidos,0)
        s._impacto_xp=(1003,"perfil")
        s._ultimo_recurso=(1003,"OAK LOG","perfil")
        paso(s,self.base,1004)
        self.assertEqual(s._mineria_recogidos,1)

    def test_marca_o_un_solo_ejemplo_no_son_autorizacion_de_clic(self):
        p=self.marca()
        for t in range(1000,1006):
            if t==1003:
                self.e.guardar(self.s,p,self.ejemplo(p),"OAK LOG","usuario")
            paso(self.s,self.con,t)
        self.s._click.assert_not_called()

    def test_misma_mena_dos_veces_solo_una_marca(self):
        p=self.marca()
        self.marca()
        self.assertEqual(len(p["marcas"]),1)
        self.assertEqual(len(self.e.perfiles(self.s)),1)
        self.assertIsNone(self.e.ficha(self.s,self.huella,"GOLD ORE"))
        self.assertIsNone(self.e.ficha(self.s,[0]*432))
        self.assertNotIn("gris",str(self.e.resumen(self.s)))
        self.assertNotIn("huella",str(self.e.resumen(self.s)))

    def test_objeto_no_desaparecio_y_panel_no_ensenan(self):
        p=self.marca()
        for despues,tarde in ((self.con,self.con),(self.base,self.con),
                                (np.zeros_like(self.con),self.base)):
            with self.assertRaises(ValueError):
                self.e.comparar(self.s,m,p,(self.con,despues,tarde),self.pos)
        with self.assertRaises(ValueError):
            self.e.validar(self.s,m,self.con,(640,550))
        self.s._buscar_plantilla=lambda *a:(430,360)
        with self.assertRaises(ValueError):
            self.e.validar(self.s,m,self.con,self.pos)
        self.assertFalse(p["ejemplos"])

    def test_madera_confirmada_por_aviso_nuevo_no_por_xp(self):
        p=self.marca()
        for etiqueta,esperado in (("EXP",""),("OAK LOG","OAK LOG"),("GOLD ORE",None)):
            self.s._leer_avisos=lambda f:([dict(tipo=etiqueta,cantidad=1)] if f is self.base else [],[],[])
            if esperado is None:
                with self.assertRaises(ValueError):
                    self.e.comparar(self.s,m,p,(self.con,self.base,self.base),self.pos)
            else:
                self.assertEqual(self.e.comparar(self.s,m,p,(self.con,self.base,self.base),self.pos)[1],esperado)
        self.s._leer_avisos=lambda f:([dict(tipo="OAK LOG",cantidad=1)],[],[])
        self.assertEqual(self.e.aviso_nuevo(self.s,m,self.con,self.base,self.base,"talar","OAK LOG"),"")

    def test_nombre_de_ore_o_log_normalizado(self):
        self.assertEqual(self.e.nombre("oak logs","talar",m),"OAK LOG")
        self.assertEqual(self.e.nombre("gold","minar",m),"GOLD ORE")
        with self.assertRaises(ValueError):
            self.e.nombre("GOLD ORE","talar",m)

    def test_el_aviso_se_detiene_si_se_pierde_foco_o_se_cancela(self):
        s=self.s
        s.running=False
        a=self.e.Sesion.__new__(self.e.Sesion)
        s._ensenando=a
        a.app,a.gen=s,entrada.token(s)
        a.vista,a.panel,a.confirmar=Mock(),Mock(),Mock()
        a.vista.click.side_effect=ValueError("foco perdido")
        a.limite=float("inf")
        a.indicar=Mock()
        a.paso()
        self.assertIsNone(a.vista)
        self.assertIsNone(a.tarea)
        self.assertIsNone(a.previa)
        entrada.cancelar(s,True)
        self.assertFalse(a.activa())
        a.paso()
        a.panel.destroy.assert_called_once()
        s._click.assert_not_called()

    def test_clic_real_simulado_con_reloj_y_una_sola_confirmacion(self):
        s=self.s
        s.running=False
        a=self.e.Sesion.__new__(self.e.Sesion)
        s._ensenando=a
        a.app,a.api,a.gen=s,m,entrada.token(s)
        a.vista,a.panel,a.confirmar,a.final=Mock(),Mock(),Mock(),Mock()
        a.tarea=a.pendiente=a.previa=a.posterior=None
        a.limite=1100
        a.campo=Mock()
        a.campo.get.return_value="OAK LOG"
        a.indicar=Mock()
        a.pos=None
        a.pulsado=False
        a.ficha=self.marca()
        a.modo="objeto"
        a.previa=self.con
        a.t_previa=1000
        a.vista.foto.side_effect=[self.base,self.base]
        a.vista.click.side_effect=[self.pos,self.pos,None,None,None]
        with patch.object(self.e.time,"monotonic",side_effect=[1000.1,1000.15,1000.3,1000.75,1001.4]):
            for _ in range(5):
                a.paso()
        self.assertIsNotNone(a.pendiente,a.indicar.call_args)
        self.assertFalse(a.ficha["ejemplos"])
        a.aceptar()
        a.aceptar()
        self.assertEqual(len(a.ficha["ejemplos"]),1)
        s._click.assert_not_called()
        self.assertFalse(s.running)

    def test_la_marca_se_guarda_sin_orden_de_clic(self):
        s=self.s
        s.running=False
        a=self.e.Sesion.__new__(self.e.Sesion)
        s._ensenando=a
        a.app,a.api,a.gen=s,m,entrada.token(s)
        a.panel,a.confirmar,a.vista=Mock(),Mock(),Mock()
        a.previa=self.base
        a.pos=(390,324)
        a.modo,a.recurso="talar","OAK LOG"
        a.tarea=None
        a.indicar=Mock()
        a.anotar()
        self.assertEqual(a.ficha["marcas"],[[390,310]])
        self.assertEqual(a.ficha["ejemplos"],[])
        self.assertIsNone(a.vista)
        s._click.assert_not_called()

    def test_cambio_de_tamano_y_de_lugar(self):
        p=self.dos()
        for w in (960,1200,1440):
            f=cv2.resize(self.con,(w,round(w*600/960)))
            candidatos=self.e.detectar(self.s,f,1,1,1004,m._huella_escena,
                                     m._descriptor_drop,m._motivo_zona_prohibida_mineria)
            self.assertTrue(candidatos,w)
        self.assertIsNone(self.e.detectar(self.s,np.zeros_like(self.con),1,1,1005,
                           m._huella_escena,m._descriptor_drop,m._motivo_zona_prohibida_mineria))
        with self.assertRaises(ValueError):
            self.e.comparar(self.s,m,p,[self.con,self.base,f],self.pos)

    def test_cancelar_y_reanudar_nunca_deja_la_captura_armada(self):
        a=self.e.Sesion.__new__(self.e.Sesion)
        s=self.s
        s._ensenando=a
        a.app=s
        a.panel,a.confirmar,a.vista=Mock(),Mock(),Mock()
        vista=a.vista
        a.tarea=19
        a.previa=self.base
        self.e.cerrar(s)
        self.assertIsNone(s._ensenando)
        a.panel.after_cancel.assert_called_once_with(19)
        vista.cerrar.assert_called_once()
        self.assertIsNone(a.previa)

    def test_la_lectura_solo_acepta_el_boton_dentro_del_juego(self):
        v=self.e.VentanaJuego.__new__(self.e.VentanaJuego)
        v.comprobar=Mock()
        v.rect=(960,0,960,1040)
        v.hwnd=17
        v.u=Mock()
        def cursor(pos):
            def situar(r):
                r._obj.x,r._obj.y=pos
                return True
            return situar
        v.u.GetCursorPos.side_effect=cursor((20,300))
        self.assertIsNone(v.click())
        v.u.GetCursorPos.side_effect=cursor((1160,405))
        v.u.GetAncestor.return_value=18
        self.assertIsNone(v.click())
        v.u.GetAsyncKeyState.assert_not_called()
        v.u.GetAncestor.return_value=17
        v.u.GetAsyncKeyState.return_value=0x8000
        self.assertEqual(v.click(),(200,405))
        v.u.GetAsyncKeyState.assert_called_once_with(1)

    def test_ventana_de_ensenanza_y_espera_maxima(self):
        s=self.s
        s.running=False
        s.root=Mock()
        s.root.winfo_width.return_value=960
        s.root.winfo_rootx.return_value=0
        s.root.winfo_rooty.return_value=0
        with patch.multiple(m.tk,**{k:Mock() for k in
                ("Toplevel","Frame","Label","Entry","StringVar","Button")}):
            self.e.abrir(s,m)
            a=s._ensenando
            self.assertTrue(a.activa())
            self.assertFalse(s.running)
            a.vista=Mock()
            a.limite=0
            a.paso()
            self.assertIsNone(a.vista)
            self.assertIsNone(a.tarea)
            s._click.assert_not_called()
            a.cerrar()
            self.assertIsNone(s._ensenando)

    def test_pieza_de_oro_en_la_mena_y_movimiento_sin_recogida(self):
        aux=ProteccionDelMapa()
        s,base=aux.mapa()
        s._buscar_plantilla=lambda *args:None
        s._minijuego_en_pantalla=lambda f:(None,{})
        s._leer_avisos=lambda f:([],[],[])
        p=self.e.marcar(s,m._huella_escena(base),"minar","GOLD ORE",(305,346))
        con=aux.poner_oro(base)
        movido=aux.poner_oro(base,y=584)
        with self.assertRaises(ValueError):
            self.e.comparar(s,m,p,(con,movido,movido),(305,580))
        for im,y in ((con,580),(movido,584)):
            e,n=self.e.comparar(s,m,p,(im,base,base),(305,y))
            self.assertTrue(e["oro"])
            self.e.guardar(s,p,e,"GOLD ORE","usuario")
        for t,im in enumerate((con,movido,con)):
            objetos=buscar(s,im,1000+t)
        self.assertTrue(any(o["clicable"] for o in objetos))
        self.assertFalse(buscar(s,base,1004))


if __name__=="__main__":
    unittest.main()
