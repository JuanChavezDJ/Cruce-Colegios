"""Lector MJPEG sobre HTTP (IP Webcam, ESP32-CAM, cámaras con /video o /mjpg).

Ventajas frente a cv2.VideoCapture (FFmpeg):
  * baja latencia: no hay búfer interno de FFmpeg; lo que llega, se usa;
  * casi sin CPU: solo se separan los bytes JPEG del flujo; se decodifica ÚNICAMENTE el fotograma que se va a
    usar (el video a 15 fps y la IA a pocos fps), no los 30 fps que envía el celular;
  * credenciales en la URL (http://usuario:clave@host:8080/video) como autenticación básica.
"""
import base64
import threading
import urllib.parse
import urllib.request

SOI, EOI = b"\xff\xd8", b"\xff\xd9"


class NoEsMJPEG(Exception):
    """La URL responde, pero no es un flujo multipart MJPEG (se usará OpenCV)."""


def abrir(url: str, timeout: float = 10.0):
    p = urllib.parse.urlsplit(url)
    cabeceras = {"User-Agent": "CruceColegios/1.0"}
    if p.username:
        cred = f"{urllib.parse.unquote(p.username)}:{urllib.parse.unquote(p.password or '')}"
        cabeceras["Authorization"] = "Basic " + base64.b64encode(cred.encode()).decode()
        url = urllib.parse.urlunsplit((p.scheme, p.hostname + (f":{p.port}" if p.port else ""), p.path, p.query, ""))
    resp = urllib.request.urlopen(urllib.request.Request(url, headers=cabeceras), timeout=timeout)
    tipo = resp.headers.get_content_type()
    if tipo != "multipart/x-mixed-replace":
        resp.close()
        raise NoEsMJPEG(tipo)
    return resp


def jpegs(resp, parar: threading.Event):
    """Genera cada fotograma JPEG (bytes) del flujo, en cuanto llega."""
    buf = bytearray()
    while not parar.is_set():
        trozo = resp.read1(65536)                    # devuelve lo que haya disponible, sin esperar a llenar el búfer
        if not trozo:
            return
        buf += trozo
        while True:
            i = buf.find(SOI)
            if i < 0:
                del buf[:-1]                         # conserva el último byte por si el marcador quedó partido
                break
            f = buf.find(EOI, i + 2)
            if f < 0:
                if i:
                    del buf[:i]
                if len(buf) > 8_000_000:             # basura sin cierre: se descarta
                    buf.clear()
                break
            yield bytes(buf[i:f + 2])
            del buf[:f + 2]
