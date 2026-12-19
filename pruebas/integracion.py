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


if __name__=="__main__":
    unittest.main()
