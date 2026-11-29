"""Detectores basados en YOLO (ultralytics). Se importan de forma perezosa para que el servidor
arranque aunque la librería no esté instalada."""
from typing import NamedTuple

from vision.nucleo import CLASE_PERSONA, CLASES


class Det(NamedTuple):
    tid: int | None
    cls: int
    caja: tuple
    conf: float


class DetectorYOLO:
    """Detección + seguimiento (ByteTrack). Una instancia por cámara: el seguimiento guarda estado."""

    def __init__(self, modelo: str, confianza: float = 0.30, imgsz: int = 480, hilos: int = 0):
        from ultralytics import YOLO
        if hilos > 0:
            try:
                import torch
                torch.set_num_threads(hilos)        # evita que varias cámaras se peleen por todos los núcleos
            except Exception:
                pass
        self.model, self.conf, self.imgsz = YOLO(modelo), confianza, imgsz

    def detectar(self, frame):
        r = self.model.track(frame, persist=True, classes=[CLASE_PERSONA, *CLASES], tracker="bytetrack.yaml",
                             conf=self.conf, imgsz=self.imgsz, verbose=False)[0]
        if r.boxes is None or len(r.boxes) == 0:
            return []
        cajas, clases, confs = r.boxes.xyxy.tolist(), r.boxes.cls.int().tolist(), r.boxes.conf.tolist()
        ids = r.boxes.id.int().tolist() if r.boxes.id is not None else [None] * len(cajas)
        return [Det(t, c, tuple(b), p) for b, c, t, p in zip(cajas, clases, ids, confs)]


class DetectorPlacasYOLO:
    """Modelo opcional de placas (PLACAS_MODELO=ruta/al/modelo.pt, formato YOLO)."""

    def __init__(self, modelo: str, confianza: float = 0.35):
        from ultralytics import YOLO
        self.model, self.conf = YOLO(modelo), confianza

    def detectar(self, frame):
        r = self.model.predict(frame, conf=self.conf, verbose=False)[0]
        return [tuple(b) for b in r.boxes.xyxy.tolist()] if r.boxes is not None else []
