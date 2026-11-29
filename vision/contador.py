"""Detecta y cuenta vehículos (YOLO + seguimiento) y, opcionalmente, envía los conteos al sistema.

Ejecutar SIEMPRE desde la carpeta raíz del proyecto, con -m:

  Solo probar la detección (no necesita el servidor):
      python -m vision.contador
      python -m vision.contador --fuente mi_video.mp4

  Probar y enviar conteos al sistema (el servidor debe estar corriendo):
      python -m vision.contador --enviar

Teclas: 'q' o ESC para salir.
Privacidad: solo se cuentan vehículos por tipo; los fotogramas se procesan en memoria y se descartan.
"""
import argparse
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta

import cv2

from vision.metricas import MedidorMetricas
from vision.nucleo import CLASES, inicio_intervalo

URL_CELULAR = "http://197.0.0.1:8080/video"

ENVIO_CADA_SEG = 10        # cada cuántos segundos se envían los conteos nuevos
ENVIAR_ACUMULADO = False   # False: envía solo lo nuevo (delta). True: envía el total del intervalo actual.
                           # Si el panel muestra números raros, prueba cambiando este valor.


class Lector:
    """Lee video. En transmisión en vivo (celular) siempre entrega el fotograma MÁS RECIENTE,
    así no se acumula retraso aunque la detección sea lenta (reemplaza el 'saltar 1 de cada 4')."""

    def __init__(self, fuente):
        self.cap = cv2.VideoCapture(fuente)
        self.en_vivo = str(fuente).startswith(("http", "rtsp"))
        self.ok = self.cap.isOpened()
        self.ultimo = None
        self.activo = True
        self.capturados = 0                # fotogramas recibidos de la cámara
        self.t_frame = time.time()         # instante de captura del último fotograma entregado
        self._t_cap = time.time()
        if self.en_vivo and self.ok:
            threading.Thread(target=self._bucle, daemon=True).start()

    def _bucle(self):
        while self.activo:
            ok, frame = self.cap.read()
            if not ok:
                self.ok = False
                break
            self.capturados += 1
            self._t_cap = time.time()
            self.ultimo = frame

    def leer(self):
        """Devuelve (ok, frame). frame=None significa 'aún no hay fotograma nuevo'."""
        if not self.ok:
            return False, None
        if not self.en_vivo:
            ok, frame = self.cap.read()
            self.t_frame = time.time()
            self.capturados += 1 if ok else 0
            return ok, frame
        frame, self.ultimo = self.ultimo, None
        if frame is not None:
            self.t_frame = self._t_cap
        return True, frame

    def cerrar(self):
        self.activo = False
        self.cap.release()


def enviar_intervalo(a, inicio, fin, bucket):
    items = [{"camara_id": a.camara, "zona_id": a.zona, "tipo_vehiculo": tipo,
              "intervalo_inicio": inicio, "intervalo_fin": fin, "cantidad": n}
             for tipo, n in bucket.items() if n > 0]
    resumen = ", ".join(f"{t}={n}" for t, n in bucket.items() if n > 0) or "sin vehículos"
    print(f"[{inicio:%H:%M}-{fin:%H:%M}] {resumen}")
    if a.enviar and items:
        try:
            from vision.cliente_api import enviar_conteos
            r = enviar_conteos(items)
            print(f"   -> enviado al sistema (alertas nuevas: {r['alertas_generadas']})")
        except Exception as e:  # el contador no debe caerse si el servidor no responde
            print(f"   -> NO se pudo enviar: {e}")


def enviar_metricas_camara(a, datos, en_linea=True):
    """Envía métricas técnicas; nunca debe interrumpir el conteo."""
    try:
        from vision.cliente_api import enviar_metricas
        enviar_metricas(a.camara, datos.get("latencia_ms"), datos.get("fps"), en_linea, datos.get("buffer_pct"))
    except Exception as e:
        print(f"   -> métricas no enviadas: {e}")


def procesar(a, model, lector):
    """Bucle principal. Separado de main() para poder probarlo sin cámara."""
    ultimo_y, contados = {}, set()
    total = defaultdict(int)       # acumulado de toda la sesión
    bucket = defaultdict(int)      # total del intervalo actual (5 min)
    pendiente = defaultdict(int)   # contado desde el último envío
    inicio = inicio_intervalo(datetime.now(), a.intervalo)
    t_envio = time.time()
    medidor = MedidorMetricas(a.metricas_cada) if a.enviar and a.metricas_cada > 0 else None

    def reportar():
        if medidor and (datos := medidor.cortar(lector.capturados)):
            enviar_metricas_camara(a, datos)

    def enviar_pendiente(fin_i):
        """Envía solo si hubo vehículos nuevos desde el último envío."""
        if any(pendiente.values()):
            enviar_intervalo(a, inicio, fin_i, bucket if ENVIAR_ACUMULADO else pendiente)
        pendiente.clear()

    print("Procesando... 'q' o ESC para salir." if not a.sin_ventana else "Procesando... Ctrl+C para salir.")

    try:
        while True:
            ok, frame = lector.leer()
            if not ok:
                print("Fin del video o la cámara dejó de responder.")
                break
            if frame is None:
                reportar()
                time.sleep(0.005)
                continue

            # Reducir a 640 px de ancho manteniendo proporción (menos uso de CPU)
            alto, ancho = frame.shape[:2]
            if ancho > 640:
                frame = cv2.resize(frame, (640, int(alto * 640 / ancho)))
            alto, ancho = frame.shape[:2]
            y_linea = int(alto * a.linea)

            r = model.track(frame, persist=True, classes=list(CLASES), tracker="bytetrack.yaml",
                            verbose=False)[0]

            if r.boxes is not None and r.boxes.id is not None:
                cajas = r.boxes.xyxy.tolist()
                clases = r.boxes.cls.int().tolist()
                ids = r.boxes.id.int().tolist()
                for (x1, y1, x2, y2), cls, tid in zip(cajas, clases, ids):
                    cy = (y1 + y2) / 2
                    previo = ultimo_y.get(tid)
                    ultimo_y[tid] = cy
                    # Cruzó la línea (en cualquier sentido) y todavía no se había contado
                    if previo is not None and tid not in contados and (previo < y_linea) != (cy < y_linea):
                        contados.add(tid)
                        tipo = CLASES[cls]
                        total[tipo] += 1
                        bucket[tipo] += 1
                        pendiente[tipo] += 1

            if medidor:
                medidor.fotograma(time.time() - lector.t_frame)
                reportar()

            ahora = datetime.now()
            fin_intervalo = inicio + timedelta(minutes=a.intervalo)
            if ahora >= fin_intervalo:
                enviar_pendiente(fin_intervalo)          # cierra el intervalo con lo que faltaba
                bucket.clear()
                inicio = inicio_intervalo(ahora, a.intervalo)
                t_envio = time.time()
            elif time.time() - t_envio >= ENVIO_CADA_SEG:
                enviar_pendiente(fin_intervalo)          # envío casi en tiempo real
                t_envio = time.time()

            if not a.sin_ventana:
                vista = r.plot()
                cv2.line(vista, (0, y_linea), (ancho, y_linea), (0, 255, 255), 2)
                texto = "  ".join(f"{t}:{n}" for t, n in total.items()) or "sin conteos"
                cv2.putText(vista, f"Total {sum(total.values())} | {texto}", (8, 22),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 0), 2)
                cv2.imshow("Contador de vehiculos", vista)
                if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                    break
    except KeyboardInterrupt:
        pass
    finally:
        fin = max(datetime.now(), inicio + timedelta(seconds=1))
        enviar_pendiente(fin)                             # enviar lo que quedó pendiente
        if medidor:
            enviar_metricas_camara(a, {}, en_linea=False)
        print(f"Total de la sesión: {dict(total) or 'ninguno'}")
        lector.cerrar()
        if not a.sin_ventana:
            cv2.destroyAllWindows()
            cv2.waitKey(1)
    return dict(total)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fuente", default=URL_CELULAR, help="URL de IP Webcam o ruta de un video (.mp4)")
    ap.add_argument("--modelo", default="yolov8n.pt")
    ap.add_argument("--linea", type=float, default=0.5, help="Altura de la línea de conteo (0=arriba, 1=abajo)")
    ap.add_argument("--enviar", action="store_true", help="Enviar los conteos al sistema web")
    ap.add_argument("--camara", type=int, default=1)
    ap.add_argument("--zona", type=int, default=1)
    ap.add_argument("--intervalo", type=int, default=5, help="Minutos por intervalo de conteo")
    ap.add_argument("--metricas-cada", type=float, default=10,
                    help="Segundos entre envíos de métricas técnicas (0 = no enviar; requiere --enviar)")
    ap.add_argument("--sin-ventana", action="store_true", help="No mostrar la ventana de video")
    a = ap.parse_args()

    from ultralytics import YOLO          # import aquí para que el módulo cargue rápido
    print(f"Cargando modelo {a.modelo} ...")
    model = YOLO(a.modelo)
    print(f"Conectando a {a.fuente} ...")
    lector = Lector(a.fuente)
    if not lector.ok:
        raise SystemExit("No se pudo abrir la fuente de video. Revisa la URL o la ruta del archivo.")
    procesar(a, model, lector)


if __name__ == "__main__":
    main()