"""Guardado de conteos agregados (compartido por la API de ingesta y el motor de visión integrado)."""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import ConteoVehicular, TipoVehiculo
from .alertas import evaluar_umbrales


def _naive(d: datetime) -> datetime:
    return d.replace(tzinfo=None)


def registrar_conteos(db: Session, lote: list[dict]) -> int:
    """Cada item: camara_id, zona_id, tipo_vehiculo, intervalo_inicio, intervalo_fin, cantidad.
    La cantidad se ACUMULA si el intervalo ya existe (UPSERT). Devuelve cuántas alertas generó."""
    tipos = {t.nombre: t.id for t in db.scalars(select(TipoVehiculo)).all()}
    if "otro" not in tipos:
        raise ValueError("Falta el tipo 'otro' en tipos_vehiculo")
    referencias = {}
    for c in lote:
        ini, fin = _naive(c["intervalo_inicio"]), _naive(c["intervalo_fin"])
        tipo_id = tipos.get(c["tipo_vehiculo"], tipos["otro"])
        fila = db.scalar(select(ConteoVehicular).where(
            ConteoVehicular.camara_id == c["camara_id"], ConteoVehicular.zona_id == c["zona_id"],
            ConteoVehicular.tipo_vehiculo_id == tipo_id, ConteoVehicular.intervalo_inicio == ini))
        if fila:
            fila.cantidad += c["cantidad"]
        else:
            db.add(ConteoVehicular(camara_id=c["camara_id"], zona_id=c["zona_id"], tipo_vehiculo_id=tipo_id,
                                   intervalo_inicio=ini, intervalo_fin=fin, cantidad=c["cantidad"]))
        db.flush()
        referencias[(c["camara_id"], c["zona_id"], fin)] = True
    db.commit()
    return sum(evaluar_umbrales(db, cam, zona, ref) for (cam, zona, ref) in sorted(referencias, key=lambda k: k[2]))
