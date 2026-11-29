"""Evaluación de umbrales: genera alertas cuando se supera el flujo permitido."""
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..models import Alerta, ConteoVehicular, UmbralAlerta


def evaluar_umbrales(db: Session, camara_id: int, zona_id: int, referencia: datetime) -> int:
    """Revisa los umbrales aplicables y crea alertas nuevas. Devuelve cuántas generó.

    Mientras exista una alerta 'activa' para un umbral, no se crea otra (evita spam).
    """
    umbrales = db.scalars(
        select(UmbralAlerta).where(
            UmbralAlerta.activo.is_(True),
            UmbralAlerta.camara_id == camara_id,
            or_(UmbralAlerta.zona_id.is_(None), UmbralAlerta.zona_id == zona_id),
        )
    ).all()

    generadas = 0
    for u in umbrales:
        desde = referencia - timedelta(minutes=u.ventana_minutos)
        q = select(func.coalesce(func.sum(ConteoVehicular.cantidad), 0)).where(
            ConteoVehicular.camara_id == camara_id,
            ConteoVehicular.intervalo_fin > desde,
            ConteoVehicular.intervalo_fin <= referencia,
        )
        if u.zona_id:
            q = q.where(ConteoVehicular.zona_id == u.zona_id)
        total = int(db.scalar(q) or 0)
        if total <= u.max_vehiculos:
            continue
        pendiente = db.scalar(
            select(Alerta.id).where(Alerta.umbral_id == u.id, Alerta.estado == "activa")
        )
        if pendiente:
            continue
        db.add(Alerta(
            umbral_id=u.id, camara_id=camara_id, generada_en=min(referencia, datetime.now()),
            valor_observado=total, valor_umbral=u.max_vehiculos, severidad=u.severidad,
        ))
        generadas += 1
    db.commit()
    return generadas