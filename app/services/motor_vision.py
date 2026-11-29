"""Motor de visión integrado: se inicia con el servidor y mantiene un trabajador por cámara activa.

Una sola terminal (`python run.py` o `uvicorn app.main:app`) inicia: servidor web + interfaz + conexión con las
cámaras IP + procesamiento de video + modelo de IA + actualización de datos del dashboard.
"""
import logging
import threading
import time
from datetime import datetime

from sqlalchemy import select

from ..config import (PLACAS_MODELO, VISION_ANCHO_MAX, VISION_AUTOSTART, VISION_BUFFER_S, VISION_CONFIANZA,
                      VISION_FPS_MAX, VISION_FPS_MAX_PEDIDO, VISION_FPS_VIDEO, VISION_GUARDAR_CADA_S, VISION_HILOS_IA,
                      VISION_IA_PROCESO, VISION_IMGSZ, VISION_INTERVALO_MIN, VISION_MODELO)
from ..database import SessionLocal
from ..models import Camara, MetricaSistema, ZonaInteres
from . import telemetria
from .conteos import registrar_conteos

log = logging.getLogger("vision")
SYNC_CADA_S = 15


class MotorVision:
    def __init__(self):
        self.trabajadores: dict = {}
        self.censura = {"rostros": True, "placas": True}       # por defecto TODO censurado (privacidad)
        self.iniciado = False
        self.error: str | None = None
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._hilo = None
        self.cfg = None
        self._ia = None
        self._ia_lock = threading.Lock()

    # ------------------------------------------------------------------ ciclo de vida
    def iniciar(self):
        if not VISION_AUTOSTART:
            log.info("Motor de visión desactivado (VISION_AUTOSTART=0)")
            self.error = "Motor de visión desactivado (VISION_AUTOSTART=0)"
            return
        if self._hilo:
            return
        try:
            from vision.nucleo import ConfigVision
            import cv2  # noqa: F401
        except ImportError:
            self.error = "OpenCV no está instalado: ejecuta  pip install opencv-python ultralytics"
            log.error(self.error)
            return
        self.cfg = ConfigVision(fps_max=VISION_FPS_MAX, fps_video=VISION_FPS_VIDEO, imgsz=VISION_IMGSZ,
                                hilos_ia=VISION_HILOS_IA, ancho_max=VISION_ANCHO_MAX, buffer_s=VISION_BUFFER_S,
                                intervalo_min=VISION_INTERVALO_MIN, confianza=VISION_CONFIANZA,
                                guardar_cada_s=VISION_GUARDAR_CADA_S)
        if VISION_FPS_MAX_PEDIDO > VISION_FPS_MAX:
            log.warning("VISION_FPS_MAX=%s es demasiado alto (satura la CPU): se usará %s. Recomendado: 3.",
                        VISION_FPS_MAX_PEDIDO, VISION_FPS_MAX)
        self.iniciado = True
        self._stop.clear()
        self._hilo = threading.Thread(target=self._bucle_sync, name="motor-vision", daemon=True)
        self._hilo.start()
        log.info("Motor de visión iniciado (modelo %s, video %.0f fps, IA %.0f det/s, búfer %d s)", VISION_MODELO,
                 VISION_FPS_VIDEO, VISION_FPS_MAX, VISION_BUFFER_S)

    def detener(self):
        self._stop.set()
        with self._lock:
            trabajadores, self.trabajadores = list(self.trabajadores.values()), {}
        hilos = [threading.Thread(target=w.detener) for w in trabajadores]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join(timeout=15)
        if self._ia is not None:
            self._ia.cerrar()
            self._ia = None
        self.iniciado = False
        self._hilo = None

    def _bucle_sync(self):
        while not self._stop.is_set():
            try:
                self.sincronizar()
            except Exception:
                log.exception("Error al sincronizar las cámaras")
            self._stop.wait(SYNC_CADA_S)

    # ------------------------------------------------------------------ sincronización con la BD
    def _deseadas(self) -> dict:
        with SessionLocal() as db:
            zonas: dict[int, int] = {}
            for z in db.scalars(select(ZonaInteres).where(ZonaInteres.activa.is_(True), ZonaInteres.tipo == "vehicular")
                                .order_by(ZonaInteres.id)):
                zonas.setdefault(z.camara_id, z.id)
            return {c.id: {"nombre": c.nombre, "url": c.url_stream, "zona": zonas[c.id], "cal": c.calibracion}
                    for c in db.scalars(select(Camara).where(Camara.activa.is_(True), Camara.url_stream.is_not(None))
                                        .order_by(Camara.id)) if c.id in zonas}

    def sincronizar(self):
        """Inicia, detiene o reconfigura trabajadores según las cámaras activas. Se llama al editar cámaras."""
        if not self.iniciado:
            return
        deseadas = self._deseadas()
        with self._lock:
            for cid in list(self.trabajadores):
                w, d = self.trabajadores[cid], deseadas.get(cid)
                if d is None or (d["url"], d["zona"]) != (w.url, w.zona_id):
                    log.info("Deteniendo cámara %s", w.nombre)
                    self.trabajadores.pop(cid).detener()
                elif d["cal"] != getattr(w, "_cal", None):
                    w._cal = d["cal"]
                    w.configurar(d["cal"])
                    w.nombre = d["nombre"]
            for cid, d in deseadas.items():
                if cid not in self.trabajadores:
                    self.trabajadores[cid] = self._crear(cid, d)

    def _servidor_ia(self):
        """Proceso de IA compartido por todas las cámaras (se crea la primera vez y se recrea si se cae)."""
        from vision.proceso_ia import ServidorIA
        with self._ia_lock:
            if self._ia is None or not self._ia.vivo():
                log.info("Iniciando el proceso de IA (baja prioridad)…")
                self._ia = ServidorIA({"clase": "vision.detector:DetectorYOLO", "imgsz": self.cfg.imgsz,
                                       "args": {"modelo": VISION_MODELO, "confianza": VISION_CONFIANZA,
                                                "imgsz": self.cfg.imgsz, "hilos": self.cfg.hilos_ia}})
            return self._ia

    def _crear(self, cid, d):
        from vision.detector import DetectorPlacasYOLO, DetectorYOLO
        from vision.trabajador import TrabajadorCamara
        w = TrabajadorCamara(
            cid, d["nombre"], d["url"], d["zona"], self.cfg,
            detector_factory=((lambda: self._servidor_ia().cliente(cid)) if VISION_IA_PROCESO else
                              (lambda: DetectorYOLO(VISION_MODELO, VISION_CONFIANZA, self.cfg.imgsz, self.cfg.hilos_ia))),
            placas_factory=(lambda: DetectorPlacasYOLO(PLACAS_MODELO)) if PLACAS_MODELO else None,
            al_conteo=self._guardar_conteo, al_metricas=self._guardar_metricas, calibracion=d["cal"])
        w._cal = d["cal"]
        w.iniciar()
        log.info("Cámara %s iniciada", d["nombre"])
        return w

    # ------------------------------------------------------------------ persistencia (solo datos agregados)
    def _guardar_conteo(self, cid, zona_id, inicio, fin, bucket):
        items = [{"camara_id": cid, "zona_id": zona_id, "tipo_vehiculo": t, "intervalo_inicio": inicio,
                  "intervalo_fin": fin, "cantidad": n} for t, n in bucket.items()]
        with SessionLocal() as db:
            alertas = registrar_conteos(db, items)
        log.info("[cámara %s %s-%s] %s (alertas nuevas: %d)", cid, inicio.strftime("%H:%M"), fin.strftime("%H:%M"),
                 ", ".join(f"{t}={n}" for t, n in bucket.items()), alertas)

    def _guardar_metricas(self, cid, d, en_linea):
        with SessionLocal() as db:
            db.add(MetricaSistema(camara_id=cid, latencia_ms=d.get("latencia_ms"), fps=d.get("fps"),
                                  en_linea=en_linea, registrado_en=datetime.now()))
            db.commit()
        telemetria.registrar(cid, buffer_pct=d.get("buffer_pct"))

    # ------------------------------------------------------------------ consulta y control
    def trabajador(self, cid):
        return self.trabajadores.get(cid)

    def censura_efectiva(self, puede_descensurar: bool):
        """Sin el permiso 'video.descensurar' el usuario siempre ve rostros y placas censurados."""
        return (self.censura["rostros"] or not puede_descensurar, self.censura["placas"] or not puede_descensurar)

    def renderizar(self, cuadro, rostros, placas, linea=None):
        from vision.dibujo import renderizar
        return renderizar(cuadro, rostros, placas, linea)

    def estado(self) -> dict:
        with self._lock:
            camaras = {cid: w.resumen() for cid, w in self.trabajadores.items()}
        return {"servidor_ms": int(time.time() * 1000), "motor": {"activo": self.iniciado, "error": self.error},
                "censura": dict(self.censura), "camaras": camaras}


motor = MotorVision()