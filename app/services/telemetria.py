"""Telemetría en caliente de las cámaras (solo en memoria, nunca imágenes).

latencia_ms, fps y en_linea se guardan en la BD (metricas_sistema). Los campos extra
(p. ej. buffer_pct) solo viven aquí: son valores instantáneos para el panel técnico.
Con varios workers de uvicorn cada proceso ve solo lo que recibió; para producción
con varios procesos conviene moverlo a Redis o a una columna nueva.
"""
from datetime import datetime

_ultimo: dict[int, dict] = {}


def registrar(camara_id: int, **extra) -> None:
    _ultimo[camara_id] = {**extra, "ts": datetime.now()}


def obtener(camara_id: int) -> dict:
    return _ultimo.get(camara_id, {})
