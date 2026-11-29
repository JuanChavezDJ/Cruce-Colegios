"""Pruebas del núcleo de visión (sin servidor ni cámara): dirección, DVR, censura y trabajador."""
import time

import cv2
import numpy as np

from vision.bufer import BuferDVR, Cuadro
from vision.censura import pixelar, regiones_placas, regiones_rostros
from vision.detector import Det
from vision.direccion import EstimadorDireccion, Muestra
from vision.dibujo import ascii_fold, renderizar
from vision.nucleo import ConfigVision, LineaConteo
from vision.trabajador import TrabajadorCamara

W, H = 640, 360


def _recorrido(est, tid, puntos):
    r = None
    for i, (x, y, w, h) in enumerate(puntos):
        r = est.actualizar(tid, Muestra(i * 0.2, x, y, w, h))
    return r


def test_direccion_sin_calibrar_usa_perspectiva():
    est = EstimadorDireccion(W, H)
    acerca = _recorrido(est, 1, [(300 + i, 100 + 6 * i, 60 + 3 * i, 40 + 3 * i) for i in range(12)])
    aleja = _recorrido(est, 2, [(300, 300 - 6 * i, 120 - 3 * i, 80 - 3 * i) for i in range(12)])
    cruza = _recorrido(est, 3, [(100 + 12 * i, 200, 80, 50) for i in range(12)])
    assert acerca["codigo"] == "acerca" and not acerca["calibrada"]
    assert aleja["codigo"] == "aleja"
    assert cruza["codigo"] == "der"
    parado = _recorrido(est, 4, [(200, 200, 80, 50)] * 12)
    assert parado["codigo"] == "detenido"


def test_direccion_calibrada_por_flechas():
    sentidos = [{"id": "s1", "nombre": "Hacia el norte", "p1": [0.3, 0.9], "p2": [0.5, 0.2]},
                {"id": "s2", "nombre": "Hacia el sur", "p1": [0.55, 0.2], "p2": [0.7, 0.9]}]
    est = EstimadorDireccion(W, H, sentidos)
    # sube por la izquierda (hacia el norte)
    norte = _recorrido(est, 1, [(200 + 3 * i, 300 - 10 * i, 60, 40) for i in range(12)])
    # baja por la derecha (hacia el sur)
    sur = _recorrido(est, 2, [(400 + 4 * i, 100 + 10 * i, 60, 40) for i in range(12)])
    # cruza en horizontal: no coincide con ningún sentido
    lateral = _recorrido(est, 3, [(100 + 12 * i, 200, 60, 40) for i in range(12)])
    assert (norte["nombre"], norte["calibrada"]) == ("Hacia el norte", True)
    assert sur["nombre"] == "Hacia el sur"
    assert lateral["codigo"] == "indeterminado"


def test_direccion_no_cambia_por_un_dato_atipico():
    est = EstimadorDireccion(W, H)
    _recorrido(est, 1, [(300, 100 + 6 * i, 60 + 3 * i, 40 + 3 * i) for i in range(12)])
    r = est.actualizar(1, Muestra(2.6, 300, 175, 60, 52))          # una muestra rara
    assert r["codigo"] == "acerca"


def test_bufer_dvr_busqueda_y_descarte():
    b = BuferDVR(segundos=10)
    for i in range(40):                                              # 4 fps durante 10 s
        b.agregar(Cuadro(i + 1, 1000 + i * 0.25, b"x", 10, 10))
    desde, hasta = b.rango()
    assert hasta - desde <= 10.01 and len(b) <= 41
    assert b.en(hasta).seq == 40 and b.en(desde - 100).seq == b.en(desde).seq   # antes del inicio -> el más antiguo
    c = b.en(hasta - 5)
    assert abs(c.t - (hasta - 5)) <= 0.25
    assert b.siguiente(c.t).seq == c.seq + 1 and b.siguiente(hasta) is None


def test_linea_de_conteo_vertical():
    ln = LineaConteo((0.5, 0.0), (0.5, 1.0))
    assert ln.lado(100, 50, W, H) != ln.lado(500, 50, W, H)


def test_pixelar_destruye_el_detalle():
    img = np.random.randint(0, 255, (100, 100, 3), np.uint8)
    orig = img.copy()
    pixelar(img, 30, 30, 70, 70)
    assert np.abs(img[30:70, 30:70].astype(int) - orig[30:70, 30:70].astype(int)).mean() > 10
    assert (img[:20] == orig[:20]).all()                              # fuera de la región no cambia


def test_regiones_de_rostro_y_placa():
    f = np.full((H, W, 3), 90, np.uint8)
    assert regiones_rostros(f, [(500, 150, 520, 200)])                # cabeza de la persona
    # auto con placa clara y caracteres oscuros
    cv2.rectangle(f, (200, 120), (400, 300), (40, 40, 160), -1)
    cv2.rectangle(f, (270, 235), (330, 254), (235, 235, 235), -1)
    for i in range(6):
        cv2.rectangle(f, (274 + i * 9, 238), (277 + i * 9, 251), (20, 20, 20), -1)
    placas = regiones_placas(f, [(200, 120, 400, 300)])
    assert placas and any(abs(x1 - 270) < 25 and abs(y1 - 235) < 25 for x1, y1, _, _ in placas)
    # sin placa visible: la zona segura igual cubre la franja baja del vehículo
    liso = np.full((H, W, 3), 90, np.uint8)
    cv2.rectangle(liso, (200, 120), (400, 300), (40, 40, 160), -1)
    seg = regiones_placas(liso, [(200, 120, 400, 300)], zona_segura=True)
    assert seg and regiones_placas(liso, [(200, 120, 400, 300)], zona_segura=False) == []


def _escena():
    """Auto que baja y crece cruzando la línea central + una persona."""
    dets, frames = [], []
    for i in range(30):
        y2, h = 120 + i * 6, 40 + i * 3
        w = int(h * 1.6)
        cx = 300 + i
        x1, x2, y1 = cx - w // 2, cx + w // 2, y2 - h
        f = np.full((H, W, 3), 90, np.uint8)
        cv2.rectangle(f, (x1, y1), (x2, y2), (40, 40, 160), -1)
        pw = int(w * 0.32)
        ph = max(6, int(pw / 3.2))
        py = y2 - int(h * 0.22) - ph
        cv2.rectangle(f, (cx - pw // 2, py), (cx + pw // 2, py + ph), (235, 235, 235), -1)
        for k in range(6):
            xx = cx - pw // 2 + 4 + k * (pw - 8) // 6
            cv2.rectangle(f, (xx, py + 3), (xx + max(2, pw // 16), py + ph - 3), (20, 20, 20), -1)
        frames.append(f)
        dets.append([Det(7, 2, (x1, y1, x2, y2), 0.9), Det(None, 0, (500, 150, 520, 200), 0.8)])
    return frames, dets


class _Falso:
    def __init__(self, dets):
        self.dets, self.i = dets, 0

    def detectar(self, frame):
        r = self.dets[self.i]
        self.i += 1
        return r


def test_trabajador_cuenta_detecta_direccion_y_guarda_en_el_bufer():
    frames, dets = _escena()
    guardados = []
    w = TrabajadorCamara(1, "CAM", "x", 1, ConfigVision(buffer_s=60), al_conteo=lambda *a: guardados.append(a))
    w.detector, w.ia = _Falso(dets), "activa"
    t0 = time.time()
    for i, f in enumerate(frames):
        w.procesar_cuadro(f, t0 + i * 0.2)
    assert dict(w.sesion) == {"auto": 1}                              # contó una sola vez al cruzar la línea
    v = w.vehiculos_actuales[0]
    assert v["tipo"] == "auto" and v["dir"]["codigo"] == "acerca"
    assert len(w.bufer) == 30 and w.resumen()["buffer"]["hasta"] > w.resumen()["buffer"]["desde"]
    w._vaciar_intervalo(final=True)
    assert guardados and guardados[0][4] == {"auto": 1}
    c = w.bufer.ultimo()
    assert c.rostros and c.placas
    # censura: con ella la región de la placa cambia; sin ella queda igual al original
    sin = cv2.imdecode(np.frombuffer(renderizar(c, False, False), np.uint8), 1)
    con = cv2.imdecode(np.frombuffer(renderizar(c, True, True), np.uint8), 1)
    x1, y1, x2, y2 = c.placas[0]
    assert np.abs(sin[y1:y2, x1:x2].astype(int) - con[y1:y2, x1:x2].astype(int)).mean() > 15


def test_texto_sobre_el_video_sin_tildes():
    assert ascii_fold("Se acerca a la cámara") == "Se acerca a la camara"


# ----------------------------- fluidez: el video no depende de la velocidad de la IA -----------------------------
class _CamaraFalsa:
    """Cámara a ~25 fps con un auto que avanza 110 px/s; la placa está en el centro-bajo del auto."""

    def __init__(self, t0):
        self.t0 = t0

    def isOpened(self):
        return True

    def read(self):
        time.sleep(0.04)
        return True, _cuadro_movil(time.time() - self.t0)

    def release(self):
        pass


def _cuadro_movil(t):
    f = np.full((H, W, 3), 90, np.uint8)
    x1 = int(20 + 110 * t)
    cv2.rectangle(f, (x1, 150), (x1 + 80, 200), (40, 40, 160), -1)
    cv2.rectangle(f, (x1 + 26, 180), (x1 + 54, 192), (235, 235, 235), -1)          # placa
    return f


class _DetectorLento:
    """Encuentra el auto por color, pero tarda 0.25 s por fotograma (como YOLO en una CPU modesta)."""

    def __init__(self):
        self.llamadas = 0

    def detectar(self, frame):
        time.sleep(0.25)
        self.llamadas += 1
        mask = cv2.inRange(frame, (40, 40, 160), (40, 40, 160))
        x, y, w, h = cv2.boundingRect(mask)
        return [Det(1, 2, (x, y, x + w, y + h), 0.9)] if w else []


def test_video_fluido_aunque_la_ia_sea_lenta_y_la_censura_sigue_al_vehiculo():
    t0 = time.time()
    det = _DetectorLento()
    w = TrabajadorCamara(1, "CAM", "x", 1, ConfigVision(fps_max=5, fps_video=15, buffer_s=30),
                         detector_factory=lambda: det, captura_factory=lambda u: _CamaraFalsa(t0))
    w.iniciar()
    time.sleep(4.5)
    w.detener()
    frames = list(w.bufer._items)
    video_fps = len(frames) / (frames[-1].t - frames[0].t)
    assert video_fps >= 10, f"el video debe ir ≥10 fps y fue {video_fps:.1f}"
    assert det.llamadas <= 22 and len(frames) > 2.5 * det.llamadas        # la IA va mucho más lenta que el video

    # tras el calentamiento, la caja dibujada sigue al auto real y la placa real queda dentro de la zona censurada
    buenos = tapados = total = 0
    for c in frames:
        if c.t - frames[0].t < 1.5 or not c.vehiculos:
            continue
        real = _cuadro_movil(c.t - t0)
        mask = cv2.inRange(real, (40, 40, 160), (40, 40, 160))
        x, y, ww, hh = cv2.boundingRect(mask)
        bx1, by1, bx2, by2 = c.vehiculos[0]["caja"]
        ix = max(0, min(x + ww, bx2) - max(x, bx1)) * max(0, min(y + hh, by2) - max(y, by1))
        iou = ix / (ww * hh + (bx2 - bx1) * (by2 - by1) - ix)
        px, py = x + 40, 186                                              # centro de la placa real
        total += 1
        buenos += iou > 0.55
        tapados += any(a <= px <= b and ya <= py <= yb for a, ya, b, yb in c.placas)
    assert total > 20 and buenos / total > 0.85, f"cajas bien ubicadas: {buenos}/{total}"
    assert tapados / total > 0.9, f"placa cubierta por la censura: {tapados}/{total}"


# ----------------------------- lector MJPEG directo y proceso de IA -----------------------------
import base64  # noqa: E402
import threading  # noqa: E402
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402

from vision.proceso_ia import ServidorIA  # noqa: E402


class _DetectorColor:
    """Detector de prueba (importable por el proceso de IA): busca el auto por su color."""

    def __init__(self, **kw):
        pass

    def detectar(self, frame):
        x, y, w, h = cv2.boundingRect(cv2.inRange(frame, (40, 40, 160), (40, 40, 160)))
        return [Det(1, 2, (x, y, x + w, y + h), 0.9)] if w else []


def _servidor_mjpeg(ancho=1280, alto=720, fps=25, clave=None):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if clave and self.headers.get("Authorization") != "Basic " + base64.b64encode(clave.encode()).decode():
                self.send_response(401)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.end_headers()
            t0 = time.time()
            try:
                while True:
                    f = np.full((alto, ancho, 3), 90, np.uint8)
                    x = int(40 + 220 * (time.time() - t0)) % (ancho - 200)
                    cv2.rectangle(f, (x, alto // 2), (x + 160, alto // 2 + 90), (40, 40, 160), -1)
                    d = cv2.imencode(".jpg", f)[1].tobytes()
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(d) + d + b"\r\n")
                    time.sleep(1 / fps)
            except OSError:
                pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_lector_mjpeg_directo_reduce_la_decodificacion_y_mide_la_camara():
    srv = _servidor_mjpeg(1280, 720, 25, clave="usuario:clave")
    url = f"http://usuario:clave@127.0.0.1:{srv.server_address[1]}/video"        # credenciales en la URL
    w = TrabajadorCamara(1, "CAM", url, 1, ConfigVision(buffer_s=20, fps_video=15, ancho_max=640))
    w.iniciar()
    time.sleep(3.5)
    w.detener()
    srv.shutdown()
    assert w.estado == "detenido" and w.res_origen == (1280, 720)
    assert w.fps_camara and w.fps_camara >= 15, f"la cámara simulada envía ~25 fps; se midió {w.fps_camara}"
    frames = list(w.bufer._items)
    assert frames and frames[-1].ancho <= 640                                      # se decodificó reducido, no a 1280
    assert len(frames) / (frames[-1].t - frames[0].t) >= 10


def test_mjpeg_con_clave_incorrecta_no_conecta():
    srv = _servidor_mjpeg(clave="usuario:clave")
    w = TrabajadorCamara(1, "CAM", f"http://usuario:mala@127.0.0.1:{srv.server_address[1]}/video", 1, ConfigVision(buffer_s=5))
    w.iniciar()
    time.sleep(1.5)
    w.detener()
    srv.shutdown()
    assert len(w.bufer) == 0 and w.estado == "detenido"


def test_ia_en_proceso_aparte_con_dos_camaras_y_cierre():
    srv = ServidorIA({"clase": "tests.test_vision:_DetectorColor", "imgsz": 320, "args": {}})
    try:
        f = _cuadro_movil(2.0)
        esperado = cv2.boundingRect(cv2.inRange(f, (40, 40, 160), (40, 40, 160)))
        for cam in (1, 2):
            (d,) = srv.cliente(cam).detectar(f)
            x, y, w_, h_ = esperado
            assert abs(d.caja[0] - x) <= 6 and abs(d.caja[3] - (y + h_)) <= 6   # coordenadas devueltas a la escala original
        assert srv.vivo()
    finally:
        srv.cerrar()
    assert not srv.vivo()


def test_ia_en_proceso_informa_si_no_se_puede_cargar():
    import pytest
    with pytest.raises(RuntimeError, match="ModuleNotFoundError|No module"):
        ServidorIA({"clase": "modulo_que_no_existe:Detector", "imgsz": 320, "args": {}})
