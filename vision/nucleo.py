"""Piezas puras compartidas por el contador independiente y el motor de visión integrado."""
import os
from dataclasses import dataclass
from datetime import datetime

# Clases de COCO que nos interesan -> nombre en la tabla tipos_vehiculo
CLASES = {2: "auto", 3: "motocicleta", 5: "bus", 7: "camion"}
CLASE_PERSONA = 0


def inicio_intervalo(t: datetime, minutos: int) -> datetime:
    return t.replace(minute=t.minute - t.minute % minutos, second=0, microsecond=0)


@dataclass
class ConfigVision:
    fps_max: float = 5.0           # DETECCIONES de IA por segundo y por cámara (lo que más CPU consume)
    fps_video: float = 15.0        # fotogramas por segundo del video mostrado (independiente de la IA)
    imgsz: int = 480               # tamaño de entrada de YOLO: menor = más rápido (640 detecta mejor lo lejano)
    hilos_ia: int = 0              # hilos de PyTorch (0 = automático)
    ancho_max: int = 800           # los fotogramas se reducen a este ancho (menos CPU y menos memoria)
    buffer_s: int = 60             # segundos de video que se conservan en memoria (DVR)
    intervalo_min: int = 5         # minutos por intervalo de conteo
    guardar_cada_s: float = 1.0    # cada cuántos segundos se guardan los conteos nuevos (la BD los acumula en el intervalo)
    confianza: float = 0.30
    calidad_jpeg: int = 72
    metricas_cada: float = 10.0
    placas_zona_segura: bool = True


class LineaConteo:
    """Línea (en coordenadas normalizadas 0..1) que, al cruzarse, cuenta un vehículo.
    Por defecto es horizontal a media altura; la calibración permite inclinarla o ponerla vertical."""

    def __init__(self, p1=(0.0, 0.5), p2=(1.0, 0.5)):
        self.p1, self.p2 = tuple(p1), tuple(p2)

    def lado(self, x: float, y: float, ancho: int, alto: int) -> bool:
        x1, y1, x2, y2 = self.p1[0] * ancho, self.p1[1] * alto, self.p2[0] * ancho, self.p2[1] * alto
        return (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1) >= 0

    def pixeles(self, ancho: int, alto: int):
        return (int(self.p1[0] * ancho), int(self.p1[1] * alto)), (int(self.p2[0] * ancho), int(self.p2[1] * alto))


def entero_env(nombre: str, defecto: int) -> int:
    try:
        return int(os.getenv(nombre, defecto))
    except ValueError:
        return defecto