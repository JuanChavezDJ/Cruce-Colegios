"""Dirección de circulación de cada vehículo a partir de su seguimiento (tracking).

Se evita confundir "izquierda/derecha/arriba/abajo de la imagen" con la dirección real así:

1) CALIBRADO (recomendado): el administrador dibuja sobre la imagen una flecha por cada sentido de la vía
   (siguiendo la perspectiva real de la calle). El vector de movimiento del vehículo se compara con esas
   flechas (ángulo + cercanía) y se le asigna el sentido con el que mejor coincide.
2) SIN CALIBRAR: se usa la perspectiva. Un vehículo que "se acerca" crece en la imagen (su caja aumenta de
   alto) y uno que "se aleja" se achica; solo si casi no cambia de tamaño y avanza lateralmente se considera
   que cruza. El resultado es relativo a la cámara y se marca como no calibrado.
"""
import math
from collections import deque
from dataclasses import dataclass

NOMBRES = {
    "acerca": ("Se acerca a la cámara", "Se acerca"),
    "aleja": ("Se aleja de la cámara", "Se aleja"),
    "der": ("Cruza hacia la derecha", "Cruza a la derecha"),
    "izq": ("Cruza hacia la izquierda", "Cruza a la izquierda"),
    "detenido": ("Detenido", "Detenido"),
}


@dataclass
class Muestra:
    t: float
    x: float      # punto de apoyo: centro del borde inferior de la caja (donde la llanta toca el suelo)
    y: float
    w: float
    h: float


def _unidad(dx, dy):
    n = math.hypot(dx, dy)
    return (dx / n, dy / n) if n > 1e-9 else (0.0, 0.0)


def _dist_segmento(px, py, x1, y1, x2, y2):
    vx, vy = x2 - x1, y2 - y1
    L2 = vx * vx + vy * vy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - x1) * vx + (py - y1) * vy) / L2))
    return math.hypot(px - (x1 + t * vx), py - (y1 + t * vy))


def _media(xs):
    xs = list(xs)
    return sum(xs) / len(xs)


class EstimadorDireccion:
    COS_MIN = math.cos(math.radians(55))     # tolerancia angular respecto a la flecha calibrada
    CONFIRMAR = 3                            # decisiones seguidas necesarias para cambiar de etiqueta

    def __init__(self, ancho: int, alto: int, sentidos=None, historial: int = 24):
        self.ancho, self.alto, self.n = ancho, alto, historial
        self.sentidos = sentidos or []
        self.hist: dict[int, deque] = {}
        self.estado: dict[int, dict] = {}

    def configurar(self, sentidos):
        self.sentidos = sentidos or []
        self.estado.clear()

    def dimensionar(self, ancho, alto):
        if (ancho, alto) != (self.ancho, self.alto):
            self.ancho, self.alto = ancho, alto
            self.hist.clear()
            self.estado.clear()

    def actualizar(self, tid: int, m: Muestra):
        h = self.hist.setdefault(tid, deque(maxlen=self.n))
        h.append(m)
        return self._estabilizar(tid, self._decidir(h))

    def trayecto(self, tid: int, n: int = 12):
        return [(round(m.x), round(m.y)) for m in list(self.hist.get(tid, ()))[-n:]]

    def limpiar(self, activos: set):
        for tid in [t for t in self.hist if t not in activos and self.hist[t][-1].t < self._ultimo_t() - 30]:
            self.hist.pop(tid, None)
            self.estado.pop(tid, None)

    def _ultimo_t(self):
        return max((h[-1].t for h in self.hist.values()), default=0.0)

    # ------------------------------------------------------------------
    def _decidir(self, h):
        n = len(h)
        if n < 5:
            return None
        k = min(3, max(1, n // 4))
        lista = list(h)
        a, b = lista[:k], lista[-k:]
        dx, dy = _media(m.x for m in b) - _media(m.x for m in a), _media(m.y for m in b) - _media(m.y for m in a)
        if math.hypot(dx, dy) < 0.012 * max(self.ancho, self.alto):
            return {"codigo": "detenido", "vector": None, "calibrada": bool(self.sentidos), "confianza": 1.0} if n >= 10 else None
        ux, uy = _unidad(dx, dy)

        if self.sentidos:
            px, py = _media(m.x for m in lista), _media(m.y for m in lista)
            mejor, mejor_cos, mejor_punt = None, -1.0, -9.0
            for s in self.sentidos:
                x1, y1, x2, y2 = s["p1"][0] * self.ancho, s["p1"][1] * self.alto, s["p2"][0] * self.ancho, s["p2"][1] * self.alto
                sx, sy = _unidad(x2 - x1, y2 - y1)
                cos = ux * sx + uy * sy
                dist = _dist_segmento(px, py, x1, y1, x2, y2) / math.hypot(self.ancho, self.alto)
                punt = cos - 0.6 * dist                       # prefiere la flecha más cercana al vehículo
                if punt > mejor_punt:
                    mejor, mejor_cos, mejor_punt = s, cos, punt
            if mejor is None or mejor_cos < self.COS_MIN:
                return {"codigo": "indeterminado", "nombre": "Indeterminada", "corto": "?", "vector": (ux, uy),
                        "calibrada": True, "confianza": max(0.0, mejor_cos)}
            return {"codigo": mejor["id"], "nombre": mejor["nombre"], "corto": mejor["nombre"], "vector": (ux, uy),
                    "calibrada": True, "confianza": round(mejor_cos, 2)}

        ha, hb = _media(m.h for m in a), _media(m.h for m in b)
        profundidad = math.log(max(hb, 1) / max(ha, 1))                # >0: crece => se acerca
        lateral = dx / max(_media(m.w for m in lista), 1.0)            # desplazamiento en anchos de vehículo
        ps, ls = abs(profundidad) / 0.10, abs(lateral) / 1.0
        if ps < 0.5 and ls < 0.5:
            codigo = ("acerca" if dy > 0 else "aleja") if abs(dy) >= abs(dx) else ("der" if dx > 0 else "izq")
        elif ps >= ls:
            codigo = "acerca" if profundidad > 0 else "aleja"
        else:
            codigo = "der" if lateral > 0 else "izq"
        return {"codigo": codigo, "vector": (ux, uy), "calibrada": False, "confianza": round(min(1.0, max(ps, ls)), 2)}

    def _estabilizar(self, tid, d):
        """Histéresis: la etiqueta solo cambia si la nueva decisión se repite varias veces."""
        if d is None:
            e = self.estado.get(tid)
            return dict(e["actual"]) if e else None
        if d["codigo"] in NOMBRES and "nombre" not in d:
            d["nombre"], d["corto"] = NOMBRES[d["codigo"]]
        e = self.estado.get(tid)
        if e is None:
            self.estado[tid] = {"actual": d, "cand": None, "n": 0}
            return dict(d)
        if d["codigo"] == e["actual"]["codigo"]:
            e["actual"], e["cand"], e["n"] = d, None, 0
        else:
            e["n"] = e["n"] + 1 if e["cand"] == d["codigo"] else 1
            e["cand"] = d["codigo"]
            if e["n"] >= self.CONFIRMAR:
                e["actual"], e["cand"], e["n"] = d, None, 0
            elif d.get("vector") is not None:
                e["actual"] = {**e["actual"], "vector": d["vector"]}
        return dict(e["actual"])
