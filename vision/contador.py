"""Detecta y cuenta vehículos (YOLO + seguimiento) y envía los conteos al sistema EN TIEMPO REAL.

Ejecutar SIEMPRE desde la carpeta raíz del proyecto, con -m:

  Solo probar la detección (no necesita el servidor):
      python -m vision.contador --fuente mi_video.mp4

  Enviar al sistema (el servidor debe estar corriendo):
      python -m vision.contador --enviar --camara 2 --zona 2 --fuente http://192.168.0.14:8080/video

  Cámara de LADO (los vehículos cruzan de izquierda a derecha): línea VERTICAL
      python -m vision.contador --fuente capturas/video_prueba_1.mp4 --orientacion vertical --linea 0.5 --guardar salida.mp4

Cómo se envía la información:
  - Cada --envio-cada segundos (5 por defecto) se manda lo contado desde el último envío. El sistema
    SUMA esos aumentos dentro del intervalo actual, así el dashboard y las alertas se actualizan en vivo.
  - El envío se hace en un hilo aparte: la detección nunca se detiene esperando al servidor.
  - Si el servidor no responde, los datos se guardan en memoria y se reintentan hasta lograrlo.

Videos grabados: por defecto se reproducen a su velocidad real (como una cámara en vivo).
Con --rapido se procesan lo más rápido posible; el reloj sigue el tiempo del video.

Teclas: 'q' o ESC para salir.
Privacidad: solo se cuentan vehículos por tipo; los fotogramas se procesan en memoria y se descartan
(salvo que uses --guardar para revisar una prueba: borra ese archivo al terminar).
"""
import argparse
import queue
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta

import cv2

from vision.metricas import MedidorMetricas

# Clases de COCO que nos interesan -> nombre en la tabla tipos_vehiculo
CLASES = {2: "auto", 3: "motocicleta", 5: "bus", 7: "camion"}
URL_CELULAR = "http://192.168.0.14:8080/video"


class Lector:
    """Lee video. En transmisión en vivo (celular) siempre entrega el fotograma MÁS RECIENTE,
    así no se acumula retraso aunque la detección sea lenta.

    También lleva el reloj: en vivo es la hora real; en un archivo es la hora de inicio + el tiempo
    del video, para que las horas de los conteos tengan sentido aunque se procese más rápido."""

    def __init__(self, fuente, rapido=False):
        self.cap = cv2.VideoCapture(fuente)
        self.en_vivo = str(fuente).startswith(("http", "rtsp"))
        self.ok = self.cap.isOpened()
        fps = self.cap.get(cv2.CAP_PROP_FPS) if self.ok else 0
        self.fps = fps if fps and fps > 1 else 25.0
        self.ritmo = not rapido and not self.en_vivo      # reproducir a velocidad real
        self.ultimo = None
        self.activo = True
        self.capturados = 0                # fotogramas recibidos de la cámara
        self.t_inicio = datetime.now()
        self._t0 = time.time()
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

    def ahora(self) -> datetime:
        if self.en_vivo:
            return datetime.now()
        return self.t_inicio + timedelta(seconds=self.capturados / self.fps)

    def leer(self):
        """Devuelve (ok, frame). frame=None significa 'aún no hay fotograma nuevo'."""
        if not self.ok:
            return False, None
        if not self.en_vivo:
            ok, frame = self.cap.read()
            if ok:
                self.capturados += 1
                if self.ritmo:
                    espera = self.capturados / self.fps - (time.time() - self._t0)
                    if espera > 0:
                        time.sleep(espera)
            self.t_frame = time.time()
            return ok, frame
        frame, self.ultimo = self.ultimo, None
        if frame is not None:
            self.t_frame = self._t_cap
        return True, frame

    def cerrar(self):
        self.activo = False
        self.cap.release()


class Enviador:
    """Envía al sistema desde un hilo aparte. Los conteos se REINTENTAN hasta lograrlos (no se pierden);
    las métricas técnicas se envían una vez y, si fallan, se omiten."""

    def __init__(self, camara):
        self.camara = camara
        self.cola = queue.Queue()
        self.activo = True
        self.limite = None
        self.hilo = threading.Thread(target=self._bucle, daemon=True)
        self.hilo.start()

    def conteos(self, items):
        if items:
            self.cola.put(("conteos", items))

    def metricas(self, datos, en_linea=True):
        self.cola.put(("metricas", (datos, en_linea)))

    def _bucle(self):
        from vision.cliente_api import enviar_conteos, enviar_metricas
        fallando = False
        while True:
            try:
                tipo, carga = self.cola.get(timeout=0.5)
            except queue.Empty:
                if not self.activo:
                    return
                continue
            if tipo == "metricas":
                datos, en_linea = carga
                try:
                    enviar_metricas(self.camara, datos.get("latencia_ms"), datos.get("fps"),
                                    en_linea, datos.get("buffer_pct"))
                except Exception:
                    pass                      # las métricas nunca deben interrumpir el conteo
                continue
            while True:                       # conteos: insistir hasta enviarlos
                try:
                    r = enviar_conteos(carga)
                    if fallando:
                        print("   -> conexión con el sistema restablecida; datos pendientes enviados")
                        fallando = False
                    if r.get("alertas_generadas"):
                        print(f"   -> ALERTA: {r['alertas_generadas']} alerta(s) nueva(s) en el sistema")
                    break
                except Exception as e:
                    if not fallando:
                        print(f"   -> sin conexión con el sistema ({type(e).__name__}); "
                              "los datos se conservan y se reintenta...")
                    fallando = True
                    if self.limite and time.time() > self.limite:
                        print("   -> NO se pudieron enviar algunos datos pendientes.")
                        break
                    time.sleep(2)

    def cerrar(self, espera=15):
        """Termina de enviar lo pendiente (hasta 'espera' segundos) y detiene el hilo."""
        self.limite = time.time() + espera
        self.activo = False
        self.hilo.join(espera + 5)


def inicio_intervalo(t: datetime, minutos: int) -> datetime:
    return t.replace(minute=t.minute - t.minute % minutos, second=0, microsecond=0)


def resumen_intervalo(inicio, fin, bucket):
    texto = ", ".join(f"{t}={n}" for t, n in bucket.items() if n > 0) or "sin vehículos"
    print(f"[{inicio:%H:%M}-{fin:%H:%M}] {texto}")


def procesar(a, model, lector):
    """Bucle principal. Separado de main() para poder probarlo sin cámara."""
    ultima_pos, contados = {}, set()
    votos = defaultdict(lambda: defaultdict(int))   # id -> {clase: veces vista}: evita que el tipo 'parpadee'
    vertical = a.orientacion == "vertical"
    imgsz = max(32, round(a.ancho / 32) * 32)       # YOLO exige múltiplos de 32
    escritor = None
    total = defaultdict(int)       # acumulado de toda la sesión
    bucket = defaultdict(int)      # total del intervalo actual (solo para mostrar en consola)
    delta = defaultdict(int)       # lo contado desde el último envío
    envio = Enviador(a.camara) if a.enviar else None
    medidor = MedidorMetricas(a.metricas_cada) if envio and a.metricas_cada > 0 else None
    inicio = inicio_intervalo(lector.ahora(), a.intervalo)
    t_envio = time.monotonic()

    def enviar_delta():
        nonlocal t_envio
        t_envio = time.monotonic()
        if envio and delta:
            fin = inicio + timedelta(minutes=a.intervalo)
            envio.conteos([{"camara_id": a.camara, "zona_id": a.zona, "tipo_vehiculo": tipo,
                            "intervalo_inicio": inicio, "intervalo_fin": fin, "cantidad": n}
                           for tipo, n in delta.items() if n > 0])
        delta.clear()

    def reportar():
        if medidor and (datos := medidor.cortar(lector.capturados)):
            envio.metricas(datos)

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

            # Reducir al ancho de procesamiento manteniendo proporción
            alto, ancho = frame.shape[:2]
            if ancho > a.ancho:
                frame = cv2.resize(frame, (a.ancho, int(alto * a.ancho / ancho)))
            alto, ancho = frame.shape[:2]
            pos_linea = int((ancho if vertical else alto) * a.linea)

            r = model.track(frame, persist=True, classes=list(CLASES), tracker="bytetrack.yaml",
                            imgsz=imgsz, conf=a.conf, verbose=False)[0]

            if r.boxes is not None and r.boxes.id is not None:
                cajas = r.boxes.xyxy.tolist()
                clases = r.boxes.cls.int().tolist()
                ids = r.boxes.id.int().tolist()
                for (x1, y1, x2, y2), cls, tid in zip(cajas, clases, ids):
                    votos[tid][cls] += 1
                    pos = (x1 + x2) / 2 if vertical else (y1 + y2) / 2
                    previo = ultima_pos.get(tid)
                    ultima_pos[tid] = pos
                    # Cruzó la línea (en cualquier sentido) y todavía no se había contado
                    if previo is not None and tid not in contados and (previo < pos_linea) != (pos < pos_linea):
                        contados.add(tid)
                        clase = max(votos[tid], key=votos[tid].get)   # clase más frecuente en su recorrido
                        tipo = CLASES[clase]
                        total[tipo] += 1
                        bucket[tipo] += 1
                        delta[tipo] += 1

            if medidor:
                medidor.fotograma(time.time() - lector.t_frame)
                reportar()

            ahora = lector.ahora()
            if ahora >= inicio + timedelta(minutes=a.intervalo):
                enviar_delta()                                   # cierra el intervalo anterior
                resumen_intervalo(inicio, inicio + timedelta(minutes=a.intervalo), bucket)
                bucket.clear()
                inicio = inicio_intervalo(ahora, a.intervalo)
            elif time.monotonic() - t_envio >= a.envio_cada:
                enviar_delta()                                   # envío periódico (tiempo real)

            if not a.sin_ventana or a.guardar:
                vista = r.plot()
                if vertical:
                    cv2.line(vista, (pos_linea, 0), (pos_linea, alto), (0, 255, 255), 2)
                else:
                    cv2.line(vista, (0, pos_linea), (ancho, pos_linea), (0, 255, 255), 2)
                texto = "  ".join(f"{t}:{n}" for t, n in total.items()) or "sin conteos"
                cv2.putText(vista, f"Total {sum(total.values())} | {texto}", (8, 22),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 0), 2)
                if a.guardar:
                    if escritor is None:
                        escritor = cv2.VideoWriter(a.guardar, cv2.VideoWriter_fourcc(*"mp4v"),
                                                   lector.fps, (ancho, alto))
                    escritor.write(vista)
                if not a.sin_ventana:
                    cv2.imshow("Contador de vehiculos", vista)
                    if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                        break
    except KeyboardInterrupt:
        pass
    finally:
        enviar_delta()                                           # lo que quedó sin enviar
        resumen_intervalo(inicio, inicio + timedelta(minutes=a.intervalo), bucket)
        if envio:
            if medidor:
                envio.metricas({}, en_linea=False)
            print("Enviando datos pendientes al sistema...")
            envio.cerrar()
        print(f"Total de la sesión: {dict(total) or 'ninguno'}")
        if escritor:
            escritor.release()
            print(f"Video anotado guardado en {a.guardar} (bórralo al terminar la validación).")
        lector.cerrar()
        if not a.sin_ventana:
            cv2.destroyAllWindows()
            cv2.waitKey(1)
    return dict(total)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fuente", default=URL_CELULAR, help="URL de IP Webcam o ruta de un video (.mp4)")
    ap.add_argument("--modelo", default="yolov8n.pt")
    ap.add_argument("--orientacion", choices=["horizontal", "vertical"], default="horizontal",
                    help="horizontal: los vehículos suben/bajan en la imagen (cámara elevada, de frente). "
                         "vertical: cruzan de lado a lado (cámara lateral)")
    ap.add_argument("--linea", type=float, default=0.5,
                    help="Posición de la línea de conteo (0 a 1): altura si es horizontal, ancho si es vertical")
    ap.add_argument("--ancho", type=int, default=960,
                    help="Ancho de procesamiento en píxeles (mayor = detecta mejor pero más lento)")
    ap.add_argument("--conf", type=float, default=0.25,
                    help="Confianza mínima de detección (0 a 1). Menor = detecta más, con más falsos")
    ap.add_argument("--guardar", default=None, help="Guardar un video anotado (ej. salida.mp4) para revisar")
    ap.add_argument("--enviar", action="store_true", help="Enviar los conteos al sistema web")
    ap.add_argument("--camara", type=int, default=1)
    ap.add_argument("--zona", type=int, default=1)
    ap.add_argument("--intervalo", type=int, default=5, help="Minutos por intervalo de conteo")
    ap.add_argument("--envio-cada", type=float, default=5,
                    help="Segundos entre envíos de lo contado (tiempo real). Menor = más actualizado")
    ap.add_argument("--rapido", action="store_true",
                    help="Videos grabados: procesar sin esperar (por defecto se reproducen a velocidad real)")
    ap.add_argument("--metricas-cada", type=float, default=10,
                    help="Segundos entre envíos de métricas técnicas (0 = no enviar; requiere --enviar)")
    ap.add_argument("--sin-ventana", action="store_true", help="No mostrar la ventana de video")
    a = ap.parse_args()

    from ultralytics import YOLO          # import aquí para que el módulo cargue rápido
    print(f"Cargando modelo {a.modelo} ...")
    model = YOLO(a.modelo)
    print(f"Conectando a {a.fuente} ...")
    lector = Lector(a.fuente, rapido=a.rapido)
    if not lector.ok:
        raise SystemExit("No se pudo abrir la fuente de video. Revisa la URL o la ruta del archivo.")
    procesar(a, model, lector)


if __name__ == "__main__":
    main()