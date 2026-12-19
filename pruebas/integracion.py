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


if __name__=="__main__":
    unittest.main()
