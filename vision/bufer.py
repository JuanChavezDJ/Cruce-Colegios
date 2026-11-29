"""Búfer DVR en memoria: conserva los últimos segundos de cada cámara (nunca se escribe a disco)."""
import threading
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field


@dataclass
class Cuadro:
    seq: int
    t: float                    # hora de captura (epoch, segundos)
    jpeg: bytes                 # fotograma SIN censura (se censura al servirlo, según permisos)
    ancho: int
    alto: int
    vehiculos: list = field(default_factory=list)
    rostros: list = field(default_factory=list)     # cajas (x1, y1, x2, y2)
    placas: list = field(default_factory=list)
    img: object = None          # imagen decodificada, solo mientras es el cuadro más reciente


class BuferDVR:
    def __init__(self, segundos: int):
        self.segundos = segundos
        self._items: list[Cuadro] = []
        self._ts: list[float] = []
        self._lock = threading.Lock()
        self.seq = 0

    def agregar(self, c: Cuadro):
        with self._lock:
            self.seq = c.seq
            if self._items:
                self._items[-1].img = None
            self._items.append(c)
            self._ts.append(c.t)
            k = bisect_left(self._ts, c.t - self.segundos)
            if k:
                del self._items[:k], self._ts[:k]

    def ultimo(self):
        with self._lock:
            return self._items[-1] if self._items else None

    def en(self, t):
        """Cuadro más cercano a t sin pasarse (o el más antiguo si t es anterior al búfer)."""
        with self._lock:
            if not self._items:
                return None
            return self._items[max(0, bisect_right(self._ts, t) - 1)]

    def siguiente(self, t):
        """Primer cuadro posterior a t (para reproducir hacia adelante)."""
        with self._lock:
            i = bisect_right(self._ts, t)
            return self._items[i] if i < len(self._items) else None

    def rango(self):
        with self._lock:
            return (self._ts[0], self._ts[-1]) if self._ts else None

    def __len__(self):
        return len(self._items)
