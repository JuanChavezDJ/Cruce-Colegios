"""Regiones de rostros y placas a censurar, y el pixelado.

ROSTROS: (a) zona de la cabeza de cada persona detectada por YOLO (funciona de frente, de lado o de espaldas)
         y (b) detector de rostros frontales de OpenCV (Haar) dentro del tercio superior de cada persona.
PLACAS:  (a) modelo YOLO de placas si se configura PLACAS_MODELO (lo más preciso); si no, (b) heurística de
         bordes verticales con forma de placa dentro de cada vehículo y, si no encuentra ninguna, (c) una
         "zona segura" (franja baja y central del vehículo) para no dejar placas sin cubrir.
Limitación honesta: sin un modelo específico de placas la detección es aproximada.
"""
import cv2
import numpy as np

_HAAR = None


def _haar():
    global _HAAR
    if _HAAR is None:
        try:
            _HAAR = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
            if _HAAR.empty():
                _HAAR = False
        except Exception:
            _HAAR = False
    return _HAAR


def _recortar(x1, y1, x2, y2, ancho, alto):
    x1, y1, x2, y2 = max(0, int(x1)), max(0, int(y1)), min(ancho, int(x2)), min(alto, int(y2))
    return (x1, y1, x2, y2) if x2 - x1 >= 4 and y2 - y1 >= 4 else None


def regiones_rostros(frame, personas):
    """personas: lista de cajas (x1, y1, x2, y2). Devuelve cajas a pixelar."""
    alto, ancho = frame.shape[:2]
    salida = []
    cascada = _haar()
    for x1, y1, x2, y2 in personas:
        h, w = y2 - y1, x2 - x1
        if h < 14:
            continue
        cx, ancho_c = (x1 + x2) / 2, max(w * 0.8, h * 0.2)
        c = _recortar(cx - ancho_c / 2, y1 - 0.03 * h, cx + ancho_c / 2, y1 + 0.26 * h, ancho, alto)
        if c:
            salida.append(c)
        if cascada and h >= 70:
            roi = frame[max(0, int(y1)):int(y1 + 0.45 * h), max(0, int(x1)):int(x2)]
            if roi.size:
                gris = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
                for fx, fy, fw, fh in cascada.detectMultiScale(gris, 1.1, 4, minSize=(14, 14)):
                    c = _recortar(max(0, x1) + fx, max(0, y1) + fy, max(0, x1) + fx + fw, max(0, y1) + fy + fh, ancho, alto)
                    if c:
                        salida.append(c)
    return salida


def _candidatas_placa(gris):
    """Rectángulos horizontales con muchos bordes verticales (los caracteres) dentro de un recorte en gris."""
    h, w = gris.shape[:2]
    if w < 40 or h < 24:
        return []
    g = cv2.GaussianBlur(gris, (5, 5), 0)
    sx = cv2.convertScaleAbs(cv2.Sobel(g, cv2.CV_16S, 1, 0, ksize=3))
    _, bw = cv2.threshold(sx, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    bw = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (max(9, w // 10), 3)))
    bw = cv2.dilate(cv2.erode(bw, None, iterations=1), None, iterations=2)
    contornos, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cand = []
    for c in contornos:
        x, y, cw, ch = cv2.boundingRect(c)
        if ch < 6 or cw < 18:
            continue
        aspecto = cw / ch
        if not (2.0 <= aspecto <= 6.5) or not (0.10 * w <= cw <= 0.75 * w) or y < 0.25 * h:
            continue
        densidad = float(sx[y:y + ch, x:x + cw].mean())
        cand.append((densidad, (x, y, x + cw, y + ch)))
    cand.sort(reverse=True)
    return [b for _, b in cand[:2]]


def regiones_placas(frame, vehiculos, detector_placas=None, zona_segura=True):
    """vehiculos: lista de cajas (x1, y1, x2, y2)."""
    alto, ancho = frame.shape[:2]
    salida = []
    if detector_placas is not None:
        for caja in detector_placas.detectar(frame):
            c = _recortar(*caja, ancho, alto)
            if c:
                salida.append(c)
        return salida
    gris = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    for x1, y1, x2, y2 in vehiculos:
        x1, y1, x2, y2 = max(0, int(x1)), max(0, int(y1)), min(ancho, int(x2)), min(alto, int(y2))
        w, h = x2 - x1, y2 - y1
        if w < 40 or h < 30:
            continue
        encontradas = _candidatas_placa(gris[y1:y2, x1:x2])
        if encontradas:
            for bx1, by1, bx2, by2 in encontradas:
                c = _recortar(x1 + bx1, y1 + by1, x1 + bx2, y1 + by2, ancho, alto)
                if c:
                    salida.append(c)
        elif zona_segura:
            c = _recortar(x1 + 0.28 * w, y1 + 0.66 * h, x1 + 0.72 * w, y1 + 0.92 * h, ancho, alto)
            if c:
                salida.append(c)
    return salida


def pixelar(img, x1, y1, x2, y2, margen=0.15):
    """Mosaico fuerte sobre la región (con margen). Modifica img en el sitio."""
    alto, ancho = img.shape[:2]
    mx, my = int((x2 - x1) * margen), int((y2 - y1) * margen)
    x1, y1, x2, y2 = max(0, x1 - mx), max(0, y1 - my), min(ancho, x2 + mx), min(alto, y2 + my)
    roi = img[y1:y2, x1:x2]
    if roi.size == 0:
        return
    h, w = roi.shape[:2]
    celda = max(6, min(w, h) // 5)
    peq = cv2.resize(roi, (max(1, w // celda), max(1, h // celda)), interpolation=cv2.INTER_AREA)
    img[y1:y2, x1:x2] = cv2.resize(peq, (w, h), interpolation=cv2.INTER_NEAREST)
