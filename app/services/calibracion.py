"""Validación de la calibración de una cámara (línea de conteo y sentidos de circulación)."""
import math

MAX_SENTIDOS = 8


def _punto(p, nombre):
    try:
        x, y = float(p[0]), float(p[1])
    except (TypeError, ValueError, IndexError, KeyError):
        raise ValueError(f"{nombre}: punto inválido")
    if not (0 <= x <= 1 and 0 <= y <= 1):
        raise ValueError(f"{nombre}: el punto debe estar dentro de la imagen")
    return [round(x, 4), round(y, 4)]


def _segmento(d, nombre, minimo=0.03):
    if not isinstance(d, dict):
        raise ValueError(f"{nombre}: formato inválido")
    p1, p2 = _punto(d.get("p1"), nombre), _punto(d.get("p2"), nombre)
    if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) < minimo:
        raise ValueError(f"{nombre}: la flecha o línea es demasiado corta")
    return p1, p2


def validar(datos) -> dict:
    if not isinstance(datos, dict):
        raise ValueError("Formato de calibración inválido")
    salida = {}
    if datos.get("linea"):
        p1, p2 = _segmento(datos["linea"], "Línea de conteo")
        salida["linea"] = {"p1": p1, "p2": p2}
    sentidos = datos.get("sentidos") or []
    if not isinstance(sentidos, list) or len(sentidos) > MAX_SENTIDOS:
        raise ValueError(f"Máximo {MAX_SENTIDOS} sentidos de circulación")
    lista = []
    for i, s in enumerate(sentidos, 1):
        nombre = str((s or {}).get("nombre", "")).strip()
        if not nombre or len(nombre) > 40:
            raise ValueError(f"Sentido {i}: el nombre es obligatorio (máx. 40 caracteres)")
        p1, p2 = _segmento(s, f"Sentido {i}")
        lista.append({"id": f"s{i}", "nombre": nombre, "p1": p1, "p2": p2})
    salida["sentidos"] = lista
    return salida
