"""Trabajador por cámara: captura -> (video fluido) + (detección de IA) -> búfer DVR.

Tres hilos por cámara, desacoplados para que el video sea fluido aunque la IA sea lenta:
  * lector:     lee el stream a la velocidad de la cámara y guarda solo el fotograma más reciente;
  * video:      a `fps_video` (≈15) toma ese fotograma, le pone las últimas detecciones y lo guarda en el búfer DVR;
  * detección:  a `fps_max` (≈5) o lo que dé la CPU, ejecuta YOLO + seguimiento, dirección y conteo.
Entre dos detecciones, las cajas (y las zonas censuradas) se desplazan según la velocidad de cada objeto
(extrapolación), para que sigan al vehículo en el video. La web solo lee del búfer: ver 1, 2 o 4 cámaras,
pausar o retroceder no afecta la captura ni el conteo.
"""
import logging
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta

import cv2
import numpy as np

from vision import mjpeg
from vision.bufer import BuferDVR, Cuadro
from vision.censura import regiones_placas, regiones_rostros
from vision.direccion import EstimadorDireccion, Muestra
from vision.metricas import MedidorMetricas
from vision.nucleo import CLASE_PERSONA, CLASES, ConfigVision, LineaConteo, inicio_intervalo

log = logging.getLogger("vision")
EDAD_MAX_EXTRAPOLACION = 1.2      # s: más allá no se sigue desplazando la última detección
EDAD_MAX_CAJAS = 3.0              # s: si la IA se detuvo más tiempo, se dejan de dibujar vehículos


def _abrir_defecto(url):
    cap = cv2.VideoCapture(url)
    try:
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)        # menos retraso acumulado en RTSP
    except Exception:
        pass
    return cap


def _union(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


class TrabajadorCamara:
    def __init__(self, cid, nombre, url, zona_id, cfg: ConfigVision, *, detector_factory=None, placas_factory=None,
                 captura_factory=None, al_conteo=None, al_metricas=None, calibracion=None):
        self.cid, self.nombre, self.url, self.zona_id, self.cfg = cid, nombre, url, zona_id, cfg
        self._detector_factory, self._placas_factory = detector_factory, placas_factory
        self._abrir = captura_factory or _abrir_defecto
        self._usar_mjpeg = captura_factory is None            # con una fábrica propia (pruebas) se usa tal cual
        cfg.fps_max = min(max(cfg.fps_max, 0.5), 10.0)         # tope de seguridad: más detecciones/s solo satura la CPU
        self.al_conteo, self.al_metricas = al_conteo, al_metricas
        self.bufer = BuferDVR(cfg.buffer_s)
        self.detector = self.detector_placas = None
        self.estado, self.ia, self.ia_error = "iniciando", "pendiente", None
        self.dir = EstimadorDireccion(640, 360)
        self.linea = LineaConteo()
        self.calibrada = False
        self.configurar(calibracion)
        self._lock = threading.Lock()
        self._ultimo = None                         # (frame, t_captura, id_captura)
        self._capturados = 0
        self._stop = threading.Event()
        self._hilos = []
        self._seq = 0
        self._snap = None                           # última detección (con velocidades) para el video
        self._pos = {}                              # tid -> (t, cx, cy, vx, vy, tiene_v)
        self._n_det = 0
        self._vistos, self._lado, self._contados, self._primera = {}, {}, set(), {}
        self._bucket = defaultdict(int)
        self.sesion = defaultdict(int)
        self._lock_cnt = threading.Lock()           # protege _bucket/sesion (lo escribe la IA, lo vacía el guardado)
        self._lock_flush = threading.Lock()         # un solo guardado a la vez (hilo de conteo y cierre de intervalo)
        self._inicio_int = inicio_intervalo(datetime.now(), cfg.intervalo_min)
        self._medidor = MedidorMetricas(cfg.metricas_cada)
        self.fps = self.latencia_ms = self.descartados = None
        self.fps_ia, self._t_det_ant, self._ema_inf = None, None, 0.0
        self.vehiculos_actuales, self.resolucion = [], None
        self._cache_vivo = (-1, {})
        self.fps_camara, self.res_origen = None, None            # lo que realmente envía la cámara
        self._cam_n0, self._cam_t0 = 0, time.time()
        self._lock_dec, self._dec = threading.Lock(), None
        self._reduccion, self._flag_dec = 0, cv2.IMREAD_COLOR

    # ------------------------------------------------------------------ configuración
    def configurar(self, calibracion):
        cal = calibracion or {}
        ln = cal.get("linea")
        self.linea = LineaConteo(ln["p1"], ln["p2"]) if ln else LineaConteo()
        self.dir.configurar(cal.get("sentidos") or [])
        self.calibrada = bool(cal.get("sentidos"))

    # ------------------------------------------------------------------ ciclo de vida
    def iniciar(self):
        self._hilos = [threading.Thread(target=f, name=f"{n}-{self.cid}", daemon=True)
                       for n, f in (("lector", self._bucle_lector), ("video", self._bucle_video),
                                    ("ia", self._bucle_deteccion), ("conteo", self._bucle_conteo))]
        for h in self._hilos:
            h.start()

    def detener(self):
        self._stop.set()
        for h in self._hilos:
            h.join(timeout=5)
        self._vaciar_intervalo(final=True)
        if self.al_metricas:
            self.al_metricas(self.cid, {}, False)
        self.estado = "detenido"

    # ------------------------------------------------------------------ hilo lector
    def _contar_camara(self):
        self._capturados += 1
        ahora = time.time()
        if ahora - self._cam_t0 >= 1.0:
            f = (self._capturados - self._cam_n0) / (ahora - self._cam_t0)
            self.fps_camara = round(f if self.fps_camara is None else 0.6 * self.fps_camara + 0.4 * f, 1)
            self._cam_n0, self._cam_t0 = self._capturados, ahora

    def _bucle_lector(self):
        espera = 2
        while not self._stop.is_set():
            self.estado = "conectando"
            conecto = False
            try:
                conecto = self._leer_fuente()
            except Exception as e:
                log.warning("Cámara %s: %s", self.nombre, e)
            if self._stop.is_set():
                break
            self.estado = "sin_senal"
            if conecto:
                log.warning("Cámara %s: se perdió la señal; reintentando", self.nombre)
                espera = 2
            self._stop.wait(espera)
            espera = min(30, espera * 2)

    def _leer_fuente(self):
        """Lee la fuente hasta que falle. Devuelve True si llegó a conectarse."""
        if self._usar_mjpeg and self.url.lower().startswith(("http://", "https://")):
            try:
                resp = mjpeg.abrir(self.url)
            except mjpeg.NoEsMJPEG:
                pass                                          # no es MJPEG: se abre con OpenCV
            else:
                return self._leer_mjpeg(resp)
        return self._leer_opencv()

    def _leer_mjpeg(self, resp):
        self.estado = "activo"
        log.info("Cámara %s conectada (MJPEG directo)", self.nombre)
        try:
            for jpg in mjpeg.jpegs(resp, self._stop):        # solo se guardan los bytes: se decodifica a demanda
                self._contar_camara()
                with self._lock:
                    self._ultimo = (jpg, time.time(), self._capturados)
        finally:
            resp.close()
        return True

    def _leer_opencv(self):
        cap = self._abrir(self.url)
        if cap is None or not cap.isOpened():
            return False
        self.estado = "activo"
        log.info("Cámara %s conectada (OpenCV)", self.nombre)
        separar = hasattr(cap, "grab") and hasattr(cap, "retrieve")
        paso, ultimo_ret = 1.0 / max(self.cfg.fps_video * 1.2, 1.0), 0.0
        try:
            while not self._stop.is_set():
                if separar:                                   # grab() avanza el flujo; solo se convierte lo que se va a usar
                    if not cap.grab():
                        break
                    self._contar_camara()
                    ahora = time.time()
                    if ahora - ultimo_ret < paso:
                        continue
                    ok, frame = cap.retrieve()
                    ultimo_ret = ahora
                else:
                    ok, frame = cap.read()
                    if ok:
                        self._contar_camara()
                    ahora = time.time()
                if not ok or frame is None:
                    break
                self.res_origen = (frame.shape[1], frame.shape[0])
                with self._lock:
                    self._ultimo = (frame, ahora, self._capturados)
        finally:
            cap.release()
        return True

    def _decodificar(self, jpg, fid):
        """Decodifica el JPEG más reciente una sola vez (el video y la IA lo comparten) y a tamaño reducido si conviene."""
        with self._lock_dec:
            if self._dec and self._dec[0] == fid:
                return self._dec[1]
            img = cv2.imdecode(np.frombuffer(jpg, np.uint8), self._flag_dec)
            if img is None:
                return None
            if self._reduccion == 0:                           # primer cuadro: se mide el origen y se elige la reducción
                self.res_origen = (img.shape[1], img.shape[0])
                k = next((f for f in (8, 4, 2) if img.shape[1] // f >= self.cfg.ancho_max), 1)
                self._reduccion = k
                self._flag_dec = {1: cv2.IMREAD_COLOR, 2: cv2.IMREAD_REDUCED_COLOR_2,
                                  4: cv2.IMREAD_REDUCED_COLOR_4, 8: cv2.IMREAD_REDUCED_COLOR_8}[k]
                if k > 1:                                      # decodificación por escalado DCT: 3-4 veces más rápida
                    img = cv2.imdecode(np.frombuffer(jpg, np.uint8), self._flag_dec)
            self._dec = (fid, img)
            return img

    def _tomar(self, ultimo_id):
        with self._lock:
            item = self._ultimo
        if item is None or item[2] == ultimo_id:
            return None
        payload, t, fid = item
        if isinstance(payload, bytes):
            payload = self._decodificar(payload, fid)
            if payload is None:
                return None
        return payload, t, fid

    def _redimensionar(self, frame):
        alto, ancho = frame.shape[:2]
        if ancho > self.cfg.ancho_max:
            return cv2.resize(frame, (self.cfg.ancho_max, int(alto * self.cfg.ancho_max / ancho)), interpolation=cv2.INTER_AREA)
        return frame

    # ------------------------------------------------------------------ hilo de video (fluido)
    def _bucle_video(self):
        intervalo, ultimo_id, proximo = 1.0 / max(self.cfg.fps_video, 1.0), 0, time.time()
        while not self._stop.is_set():
            espera = proximo - time.time()
            if espera > 0:
                self._stop.wait(min(espera, 0.05))
                continue
            item = self._tomar(ultimo_id)
            self._tick()
            if item is None:
                self._stop.wait(0.005)
                continue
            frame, t_cap, ultimo_id = item
            try:
                self._componer(self._redimensionar(frame), t_cap)
            except Exception:
                log.exception("Cámara %s: error al componer el video", self.nombre)
            proximo = max(proximo + intervalo, time.time() - intervalo)

    # ------------------------------------------------------------------ hilo de IA
    def _cargar_ia(self):
        if self._detector_factory is None:
            self.ia = "no_disponible"
            return
        self.ia = "cargando"
        try:
            self.detector = self._detector_factory()
            if self._placas_factory:
                self.detector_placas = self._placas_factory()
            self.ia = "activa"
            log.info("Cámara %s: modelo de IA cargado", self.nombre)
        except Exception as e:                       # sin YOLO el video, el DVR y la censura heurística siguen funcionando
            self.ia, self.ia_error = "no_disponible", f"{type(e).__name__}: {e}"[:200]
            log.error("Cámara %s: IA no disponible (%s)", self.nombre, self.ia_error)

    def _bucle_deteccion(self):
        self._cargar_ia()
        ultimo_id, ultima, fallos = 0, 0.0, 0
        while not self._stop.is_set():
            if self.detector is None:                # sin IA no hay nada que detectar
                self._stop.wait(1.0)
                continue
            # Ritmo: lo pedido, pero nunca más rápido que 1,5× lo que tarda la IA (deja CPU libre para el video)
            intervalo = max(1.0 / max(self.cfg.fps_max, 0.5), 1.5 * self._ema_inf)
            espera = intervalo - (time.time() - ultima)
            if espera > 0:
                self._stop.wait(min(espera, 0.03))
                continue
            item = self._tomar(ultimo_id)
            if item is None:
                self._stop.wait(0.01)
                continue
            frame, t_cap, ultimo_id = item
            ultima = time.time()                      # el ritmo se mide desde el INICIO de cada detección
            try:
                self._detectar(self._redimensionar(frame), t_cap)
                fallos = 0
            except Exception as e:
                fallos += 1
                if fallos == 1:
                    log.exception("Cámara %s: error en la detección", self.nombre)
                if fallos >= 3:                       # la IA (o su proceso) dejó de responder: se vuelve a cargar
                    self.detector, self.ia, fallos = None, "reiniciando", 0
                    log.warning("Cámara %s: reiniciando la IA (%s)", self.nombre, e)
                    self._stop.wait(5)
                    self._cargar_ia()

    def _tick(self):
        if self.al_metricas and (d := self._medidor.cortar(self._capturados)):
            self.fps, self.latencia_ms, self.descartados = d["fps"], d["latencia_ms"], d["buffer_pct"]
            d["buffer_pct"] = round(self.carga_ia() or 0.0, 1)     # "búfer" = carga de la IA (ver resumen)
            self.al_metricas(self.cid, d, self.estado == "activo")
        if datetime.now() >= self._inicio_int + timedelta(minutes=self.cfg.intervalo_min):
            self._vaciar_intervalo()

    def carga_ia(self):
        """% del tiempo disponible que consume la IA (100 % = no alcanza la tasa de detección objetivo)."""
        return None if not self.detector else min(100.0, self._ema_inf * self.cfg.fps_max * 100)

    def _bucle_conteo(self):
        """Guarda los conteos nuevos cada `guardar_cada_s` (≈1 s) SIN esperar a que cierre el intervalo, para que el
        dashboard los vea casi al instante. Solo escribe si hay algo nuevo; la BD acumula (UPSERT) dentro del intervalo."""
        while not self._stop.wait(max(self.cfg.guardar_cada_s, 0.5)):
            if self._bucket:
                try:
                    self._vaciar_intervalo()
                except Exception:
                    log.exception("Cámara %s: error al guardar el conteo", self.nombre)

    def _vaciar_intervalo(self, final=False):
        """Guarda lo contado desde el último guardado. Si el intervalo ya terminó (o es el cierre final) el siguiente
        empieza ahora; si no, sigue siendo el mismo y los guardados parciales se acumulan en la misma fila de la BD."""
        with self._lock_flush:
            ahora = datetime.now()
            inicio = self._inicio_int
            fin = inicio + timedelta(minutes=self.cfg.intervalo_min)
            terminado = final or ahora >= fin
            if final:
                fin = max(ahora, inicio + timedelta(seconds=1))
            with self._lock_cnt:
                bucket, self._bucket = {k: v for k, v in self._bucket.items() if v > 0}, defaultdict(int)
            if terminado:
                self._inicio_int = inicio_intervalo(ahora, self.cfg.intervalo_min)
            if bucket and self.al_conteo:
                try:
                    self.al_conteo(self.cid, self.zona_id, inicio, fin, bucket)
                except Exception:
                    log.exception("Cámara %s: no se pudo guardar el conteo", self.nombre)

    # ------------------------------------------------------------------ detección (IA + seguimiento + conteo)
    def _velocidad(self, tid, caja, t):
        cx, cy = (caja[0] + caja[2]) / 2, (caja[1] + caja[3]) / 2
        if tid is None:
            return 0.0, 0.0
        previo = self._pos.get(tid)
        vx = vy = 0.0
        tiene = False
        if previo and t > previo[0]:
            dt = t - previo[0]
            rx, ry = (cx - previo[1]) / dt, (cy - previo[2]) / dt
            if previo[5]:
                vx, vy = 0.3 * previo[3] + 0.7 * rx, 0.3 * previo[4] + 0.7 * ry
            else:
                vx, vy = rx, ry
            tiene = True
        self._pos[tid] = (t, cx, cy, vx, vy, tiene)
        return vx, vy

    def _detectar(self, frame, t_captura):
        alto, ancho = frame.shape[:2]
        self.resolucion = (ancho, alto)
        self.dir.dimensionar(ancho, alto)
        t0 = time.time()
        dets = self.detector.detectar(frame) if self.detector else []
        if self.detector:
            inf = time.time() - t0
            self._ema_inf = inf if not self._ema_inf else 0.8 * self._ema_inf + 0.2 * inf
        ahora = time.time()
        if self._t_det_ant:
            f = 1.0 / max(ahora - self._t_det_ant, 1e-3)
            self.fps_ia = round(f if self.fps_ia is None else 0.7 * self.fps_ia + 0.3 * f, 1)
        self._t_det_ant = ahora

        objetos, personas, vehiculos = [], [], []
        for d in dets:
            caja = tuple(float(v) for v in d.caja)
            if d.cls == CLASE_PERSONA:
                vx, vy = self._velocidad(d.tid, caja, t_captura)
                objetos.append({"caja": caja, "vx": vx, "vy": vy})
                personas.append((len(objetos) - 1, caja))
                continue
            if d.cls not in CLASES or d.tid is None:
                continue
            x1, y1, x2, y2 = (int(round(v)) for v in caja)
            tid = d.tid
            self._primera.setdefault(tid, t_captura)
            vx, vy = self._velocidad(tid, caja, t_captura)
            objetos.append({"caja": caja, "vx": vx, "vy": vy})
            direccion = self.dir.actualizar(tid, Muestra(t_captura, (x1 + x2) / 2, y2, x2 - x1, y2 - y1))
            lado = self.linea.lado((x1 + x2) / 2, (y1 + y2) / 2, ancho, alto)
            if tid in self._lado and tid not in self._contados and self._lado[tid] != lado:
                self._contados.add(tid)
                with self._lock_cnt:
                    self._bucket[CLASES[d.cls]] += 1
                    self.sesion[CLASES[d.cls]] += 1
            self._lado[tid] = lado
            self._vistos[tid] = t_captura
            vehiculos.append({"id": tid, "clase": d.cls, "tipo": CLASES[d.cls], "caja": [x1, y1, x2, y2],
                              "conf": round(d.conf, 2), "dir": direccion, "trayecto": self.dir.trayecto(tid),
                              "segundos": round(t_captura - self._primera[tid], 1), "o": len(objetos) - 1})
        self._n_det += 1
        if self._n_det % 30 == 0:
            self._olvidar(t_captura)

        rostros = [{"caja": c, "obj": idx} for idx, caja in personas for c in regiones_rostros(frame, [caja])]
        if self.detector_placas is not None:
            placas = [{"caja": c, "obj": None} for c in regiones_placas(frame, [], self.detector_placas)]
        else:
            placas = [{"caja": c, "obj": v["o"]} for v in vehiculos
                      for c in regiones_placas(frame, [tuple(v["caja"])], None, self.cfg.placas_zona_segura)]
        self._snap = {"t": t_captura, "objetos": objetos, "vehiculos": vehiculos, "rostros": rostros, "placas": placas}
        self.vehiculos_actuales = [{k: val for k, val in v.items() if k != "o"} for v in vehiculos]

    def _olvidar(self, ahora):
        for t in [t for t, v in self._vistos.items() if ahora - v > 30]:
            for d in (self._vistos, self._lado, self._primera, self._pos):
                d.pop(t, None)
            self._contados.discard(t)
        for t in [t for t, p in self._pos.items() if ahora - p[0] > 30]:
            self._pos.pop(t, None)
        self.dir.limpiar(set(self._vistos))

    # ------------------------------------------------------------------ video (cajas extrapoladas + búfer)
    @staticmethod
    def _desplazar(caja, dx, dy):
        return (caja[0] + dx, caja[1] + dy, caja[2] + dx, caja[3] + dy)

    def _region(self, r, objetos, dt, ancho, alto):
        """Región censurada: unión de su posición original y la desplazada, para no dejar nada sin cubrir."""
        caja = r["caja"]
        o = objetos[r["obj"]] if r["obj"] is not None else None
        if o is not None:
            union = _union(caja, self._desplazar(caja, o["vx"] * dt, o["vy"] * dt))
        else:                                           # sin velocidad conocida: margen extra proporcional a la edad
            m = 1 + 0.5 * dt
            cx, cy, w, h = (caja[0] + caja[2]) / 2, (caja[1] + caja[3]) / 2, (caja[2] - caja[0]) * m, (caja[3] - caja[1]) * m
            union = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
        x1, y1, x2, y2 = (int(round(v)) for v in union)
        return (max(0, x1), max(0, y1), min(ancho, x2), min(alto, y2))

    def _componer(self, frame, t_captura):
        alto, ancho = frame.shape[:2]
        self.resolucion = (ancho, alto)
        snap = self._snap
        vehs, rostros, placas = [], [], []
        if snap is not None:
            edad = t_captura - snap["t"]
            dt = max(0.0, min(edad, EDAD_MAX_EXTRAPOLACION))
            objetos = snap["objetos"]
            if edad <= EDAD_MAX_CAJAS:
                for v in snap["vehiculos"]:
                    o = objetos[v["o"]]
                    x1, y1, x2, y2 = (int(round(c)) for c in self._desplazar(v["caja"], o["vx"] * dt, o["vy"] * dt))
                    vehs.append({**{k: val for k, val in v.items() if k != "o"}, "caja": [x1, y1, x2, y2]})
            rostros = [self._region(r, objetos, dt, ancho, alto) for r in snap["rostros"]]
            placas = [self._region(r, objetos, dt, ancho, alto) for r in snap["placas"]]
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, self.cfg.calidad_jpeg])
        if not ok:
            return None
        self._seq += 1
        cuadro = Cuadro(self._seq, t_captura, buf.tobytes(), ancho, alto, vehs, rostros, placas, img=frame)
        self.bufer.agregar(cuadro)
        self._medidor.fotograma(time.time() - t_captura)
        return cuadro

    def procesar_cuadro(self, frame, t_captura):
        """Detección + video en un solo paso (sin hilos): lo usan las pruebas y se puede usar con archivos."""
        frame = self._redimensionar(frame)
        self._detectar(frame, t_captura)
        cuadro = self._componer(frame, t_captura)
        self._tick()
        return cuadro

    # ------------------------------------------------------------------ consulta
    def render_vivo(self, cuadro, rostros, placas, renderizar):
        """Cuadro en vivo ya renderizado; se reutiliza entre espectadores con los mismos permisos."""
        seq, cache = self._cache_vivo
        if seq != cuadro.seq:
            cache = {}
            self._cache_vivo = (cuadro.seq, cache)
        clave = (rostros, placas)
        if clave not in cache:
            cache[clave] = renderizar(cuadro, rostros, placas, self.linea)
        return cache[clave]

    def resumen(self):
        rango = self.bufer.rango()
        return {
            "id": self.cid, "nombre": self.nombre, "estado": self.estado, "ia": self.ia, "ia_error": self.ia_error,
            "fps": self.fps, "fps_ia": self.fps_ia, "fps_camara": self.fps_camara,
            "res_origen": list(self.res_origen) if self.res_origen else None, "carga_ia": self.carga_ia(),
            "latencia_ms": self.latencia_ms, "descartados_pct": self.descartados,
            "buffer": {"desde": rango[0], "hasta": rango[1]} if rango else None,
            "resolucion": list(self.resolucion) if self.resolucion else None,
            "calibrada": self.calibrada, "conteo_sesion": dict(self.sesion),
            "vehiculos": [{"id": v["id"], "tipo": v["tipo"], "segundos": v["segundos"],
                           "direccion": (v["dir"] or {}).get("nombre"), "codigo_dir": (v["dir"] or {}).get("codigo"),
                           "calibrada": (v["dir"] or {}).get("calibrada", False),
                           "vector": [round(c, 2) for c in (v["dir"] or {}).get("vector") or ()] or None}
                          for v in self.vehiculos_actuales],
        }