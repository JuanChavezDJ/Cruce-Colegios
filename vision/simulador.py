"""Genera conteos FALSOS pero realistas para probar el dashboard sin cámara ni video.

Uso (con el servidor corriendo):
    python -m vision.simulador --dias 3
"""
import argparse
import math
import random
from datetime import datetime, timedelta

from .cliente_api import enviar_conteos

TIPOS = {"auto": .55, "motocicleta": .12, "minibus": .20, "bus": .03, "camion": .05, "otro": .05}
PICOS = [(7.5, 1.0), (12.5, .8), (13.5, .9), (18.0, 1.0)]   # horas de entrada/salida escolar


def intensidad(hora: float) -> float:
    """Vehículos esperados cada 5 min a esa hora del día."""
    return 6 + 70 * sum(a * math.exp(-((hora - h) ** 2) / 0.5) for h, a in PICOS)


def generar(camara: int, zona: int, dias: int):
    ahora = datetime.now()
    for d in range(dias - 1, -1, -1):
        base = (ahora - timedelta(days=d)).replace(hour=6, minute=0, second=0, microsecond=0)
        lote, t = [], base
        while t < base.replace(hour=20) and t + timedelta(minutes=5) <= ahora:
            mu = intensidad(t.hour + t.minute / 60)
            for tipo, peso in TIPOS.items():
                n = max(0, round(random.gauss(mu * peso, math.sqrt(mu * peso))))
                if n:
                    lote.append({"camara_id": camara, "zona_id": zona, "tipo_vehiculo": tipo,
                                 "intervalo_inicio": t, "intervalo_fin": t + timedelta(minutes=5), "cantidad": n})
            t += timedelta(minutes=5)
        for i in range(0, len(lote), 200):
            r = enviar_conteos(lote[i:i + 200])
            print(f"Día -{d}: enviados {r['recibidos']} registros, alertas nuevas: {r['alertas_generadas']}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--camara", type=int, default=1)
    ap.add_argument("--zona", type=int, default=1)
    ap.add_argument("--dias", type=int, default=1)
    a = ap.parse_args()
    generar(a.camara, a.zona, a.dias)
