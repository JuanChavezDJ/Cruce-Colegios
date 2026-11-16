"""Cliente que usará el módulo de visión para enviar conteos agregados al sistema web."""
import os
from datetime import datetime

import requests

URL = os.getenv("API_URL", "http://127.0.0.1:8000")
CLAVE = os.getenv("INGEST_API_KEY", "dev-clave-vision")
_H = {"X-API-Key": CLAVE}


def _fmt(d: datetime) -> str:
    return d.replace(microsecond=0).isoformat()


def enviar_conteos(items: list[dict]) -> dict:
    """items: [{camara_id, zona_id, tipo_vehiculo, intervalo_inicio, intervalo_fin, cantidad}, ...]"""
    cuerpo = [{**i, "intervalo_inicio": _fmt(i["intervalo_inicio"]),
               "intervalo_fin": _fmt(i["intervalo_fin"])} for i in items]
    r = requests.post(f"{URL}/api/ingest/conteos", json=cuerpo, headers=_H, timeout=15)
    r.raise_for_status()
    return r.json()


def enviar_metricas(camara_id: int, latencia_ms: int | None, fps: float | None, en_linea: bool = True,
                    buffer_pct: float | None = None):
    r = requests.post(f"{URL}/api/ingest/metricas", headers=_H, timeout=10,
                      json={"camara_id": camara_id, "latencia_ms": latencia_ms, "fps": fps, "en_linea": en_linea,
                            "buffer_pct": buffer_pct})
    r.raise_for_status()


def listar_camaras() -> list[dict]:
    """Cámaras activas con stream: [{id, nombre, url_stream, zona_id}, ...]"""
    r = requests.get(f"{URL}/api/ingest/camaras", headers=_H, timeout=10)
    r.raise_for_status()
    return r.json()
