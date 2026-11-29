"""La IA (YOLO) corre en un PROCESO APARTE y de prioridad baja.

Por qué: PyTorch consume todos los núcleos y compite por el GIL de Python con el servidor web y con la
captura/codificación del video. En un proceso separado y con prioridad menor, el video y el dashboard siempre
tienen CPU primero y la IA usa lo que sobre. Un solo proceso atiende a todas las cámaras (un modelo por cámara
para que cada una tenga su propio seguimiento), y los fotogramas se reducen al tamaño de YOLO antes de enviarse.
"""
import importlib
import multiprocessing as mp
import os
import threading
import time

import cv2

from vision.detector import Det

ESPERA_ARRANQUE_S = 300       # la primera vez puede descargar el modelo
ESPERA_RESPUESTA_S = 60


def _bajar_prioridad():
    try:
        import psutil
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 10)
    except Exception:
        try:
            os.nice(10)
        except Exception:
            pass


def _importar(ruta: str):
    modulo, clase = ruta.split(":")
    return getattr(importlib.import_module(modulo), clase)


def _principal(conn, spec):
    """Función del proceso hijo."""
    _bajar_prioridad()
    try:
        fabrica = _importar(spec["clase"])
        if spec["clase"].endswith(":DetectorYOLO"):
            import ultralytics  # noqa: F401  (falla pronto y con un mensaje claro si no está instalado)
        conn.send(("listo", None, 0.0))
    except Exception as e:
        conn.send(("error", f"{type(e).__name__}: {e}", 0.0))
        return
    detectores = {}
    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):
            break                                   # el servidor web terminó
        if msg is None:
            break
        cam, frame = msg
        try:
            t0 = time.time()
            det = detectores.get(cam) or detectores.setdefault(cam, fabrica(**spec["args"]))
            res = [(d.tid, d.cls, tuple(d.caja), d.conf) for d in det.detectar(frame)]
            conn.send(("ok", res, time.time() - t0))
        except Exception as e:
            conn.send(("error", f"{type(e).__name__}: {e}", 0.0))


class ServidorIA:
    def __init__(self, spec: dict):
        self.imgsz = int(spec.get("imgsz", 0))
        ctx = mp.get_context("spawn")               # igual en Windows, Linux y macOS
        self._conn, hijo = ctx.Pipe()
        self._proc = ctx.Process(target=_principal, args=(hijo, spec), daemon=True, name="ia-vision")
        self._proc.start()
        hijo.close()
        self._lock = threading.Lock()
        if not self._conn.poll(ESPERA_ARRANQUE_S):
            self.cerrar()
            raise RuntimeError("El proceso de IA no respondió al iniciar")
        estado, detalle, _ = self._conn.recv()
        if estado != "listo":
            self.cerrar()
            raise RuntimeError(detalle)

    def vivo(self) -> bool:
        return self._proc.is_alive()

    def detectar(self, cam, frame):
        alto, ancho = frame.shape[:2]
        esc = min(1.0, self.imgsz / max(alto, ancho)) if self.imgsz else 1.0
        chico = cv2.resize(frame, (max(1, int(ancho * esc)), max(1, int(alto * esc))), interpolation=cv2.INTER_AREA) if esc < 1 else frame
        with self._lock:                            # una petición a la vez (la IA es el cuello de botella de todos modos)
            self._conn.send((cam, chico))
            if not self._conn.poll(ESPERA_RESPUESTA_S):
                raise TimeoutError("La IA no respondió a tiempo")
            estado, datos, _ = self._conn.recv()
        if estado != "ok":
            raise RuntimeError(datos)
        inv = 1.0 / esc
        return [Det(t, c, (b[0] * inv, b[1] * inv, b[2] * inv, b[3] * inv), p) for t, c, b, p in datos]

    def cliente(self, cam):
        return ClienteIA(self, cam)

    def cerrar(self):
        try:
            with self._lock:
                self._conn.send(None)
        except Exception:
            pass
        try:
            self._proc.join(timeout=3)
            if self._proc.is_alive():
                self._proc.terminate()
        except Exception:
            pass


class ClienteIA:
    """Lo que ve cada cámara: misma interfaz que un detector local."""

    def __init__(self, servidor: ServidorIA, cam):
        self.servidor, self.cam = servidor, cam

    def detectar(self, frame):
        return self.servidor.detectar(self.cam, frame)
