"""Medidor de métricas técnicas del contador (sin dependencias de OpenCV, fácil de probar).

- fps:          fotogramas PROCESADOS por segundo en la ventana.
- latencia_ms:  edad media del fotograma al terminar de procesarlo (captura -> detección).
- buffer_pct:   % de fotogramas capturados que se DESCARTARON porque el detector no alcanzó a procesarlos
                (el lector solo conserva el más reciente). Indica saturación del procesamiento.
"""
import time


class MedidorMetricas:
    def __init__(self, cada_s: float = 10.0, reloj=time.monotonic):
        self.cada_s, self._reloj = cada_s, reloj
        self._reiniciar(0)

    def _reiniciar(self, capturados: int):
        self._t0, self._capt0 = self._reloj(), capturados
        self._n, self._suma_lat = 0, 0.0

    def fotograma(self, latencia_s: float):
        self._n += 1
        self._suma_lat += max(0.0, latencia_s)

    def cortar(self, capturados_total: int):
        """Devuelve un dict de métricas si ya pasó la ventana; si no, None."""
        dt = self._reloj() - self._t0
        if dt < self.cada_s:
            return None
        capt = max(capturados_total - self._capt0, self._n)
        datos = {
            "fps": round(self._n / dt, 1),
            "latencia_ms": round(self._suma_lat / self._n * 1000) if self._n else None,
            "buffer_pct": round(100 * (capt - self._n) / capt, 1) if capt else 0.0,
        }
        self._reiniciar(capturados_total)
        return datos
