"""Dibujo sobre el video: censura, cajas con etiqueta, seguimiento y flecha de dirección."""
import unicodedata

import cv2
import numpy as np

from vision.censura import pixelar

COLORES = {  # BGR
    "auto": (248, 189, 56), "motocicleta": (11, 158, 245), "bus": (94, 197, 34),
    "camion": (68, 68, 239), "minibus": (200, 120, 240), "otro": (200, 200, 200),
}


def ascii_fold(texto: str) -> str:
    """Las fuentes de OpenCV no dibujan tildes ni ñ: se quitan solo en el texto sobre el video."""
    return unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()


def _etiqueta(img, texto, x, y, color, escala, texto_color=(15, 15, 15)):
    (tw, th), base = cv2.getTextSize(texto, cv2.FONT_HERSHEY_SIMPLEX, escala, 1)
    alto, ancho = img.shape[:2]
    x = max(0, min(x, ancho - tw - 6))
    y = max(th + 6, min(y, alto - 4))
    cv2.rectangle(img, (x, y - th - 6), (x + tw + 6, y + base - 2), color, -1)
    cv2.putText(img, texto, (x + 3, y - 4), cv2.FONT_HERSHEY_SIMPLEX, escala, texto_color, 1, cv2.LINE_AA)


def dibujar_vehiculos(img, vehiculos):
    escala = max(0.4, img.shape[1] / 1600)
    for v in vehiculos:
        x1, y1, x2, y2 = v["caja"]
        color = COLORES.get(v["tipo"], COLORES["otro"])
        tray = v.get("trayecto") or []
        if len(tray) > 1:
            cv2.polylines(img, [np.array(tray, np.int32)], False, color, 1, cv2.LINE_AA)
        cv2.rectangle(img, (x1, y1), (x2, y2), color, 2)
        _etiqueta(img, f"{ascii_fold(v['tipo']).capitalize()} #{v['id']}", x1, y1, color, escala)
        d = v.get("dir")
        if d:
            if d.get("corto"):
                _etiqueta(img, ascii_fold(d["corto"]), x1, y2 + int(32 * escala), (40, 40, 40), escala * 0.95, (255, 255, 255))
            vec = d.get("vector")
            if vec:
                cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
                largo = int(min(70, max(26, 0.5 * max(x2 - x1, y2 - y1))))
                fin = (int(cx + vec[0] * largo), int(cy + vec[1] * largo))
                cv2.arrowedLine(img, (cx, cy), fin, (0, 0, 0), 5, cv2.LINE_AA, tipLength=0.35)
                cv2.arrowedLine(img, (cx, cy), fin, (255, 255, 255), 2, cv2.LINE_AA, tipLength=0.35)


def renderizar(cuadro, rostros: bool, placas: bool, linea=None, calidad: int = 75) -> bytes:
    """Devuelve el JPEG final: censura primero, anotaciones encima."""
    base = cuadro.img
    img = base.copy() if base is not None else cv2.imdecode(np.frombuffer(cuadro.jpeg, np.uint8), cv2.IMREAD_COLOR)
    if rostros:
        for caja in cuadro.rostros:
            pixelar(img, *caja)
    if placas:
        for caja in cuadro.placas:
            pixelar(img, *caja)
    if linea is not None:
        a, b = linea.pixeles(cuadro.ancho, cuadro.alto)
        cv2.line(img, a, b, (0, 255, 255), 1, cv2.LINE_AA)
    dibujar_vehiculos(img, cuadro.vehiculos)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, calidad])
    return buf.tobytes()
