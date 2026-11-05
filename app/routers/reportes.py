import csv
import io
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import get_db, requiere
from ..models import Camara, ConteoVehicular, Usuario
from ..templating import templates

router = APIRouter()


def _rango(desde: date | None, hasta: date | None):
    hoy = date.today()
    return desde or hoy - timedelta(days=6), hasta or hoy


def _agregar(db: Session, desde: date, hasta: date, camara_id: int | None):
    """Devuelve filas (fecha, hora, cámara, tipo, total) agregadas por hora."""
    ini = datetime.combine(desde, time.min)
    fin = datetime.combine(hasta, time.min) + timedelta(days=1)
    q = select(ConteoVehicular).where(
        ConteoVehicular.intervalo_inicio >= ini, ConteoVehicular.intervalo_inicio < fin)
    if camara_id:
        q = q.where(ConteoVehicular.camara_id == camara_id)
    acc = defaultdict(int)
    for f in db.scalars(q).all():
        i = f.intervalo_inicio
        acc[(i.date().isoformat(), f"{i.hour:02d}:00", f.camara.nombre, f.tipo.nombre)] += f.cantidad
    return [(*k, v) for k, v in sorted(acc.items())]


@router.get("/reportes")
def reportes(request: Request, desde: date | None = None, hasta: date | None = None,
             camara_id: int | None = None, user: Usuario = Depends(requiere("reportes.ver")),
             db: Session = Depends(get_db)):
    desde, hasta = _rango(desde, hasta)
    filas = _agregar(db, desde, hasta, camara_id)
    por_dia = defaultdict(int)
    for fecha, _h, _c, _t, total in filas:
        por_dia[fecha] += total
    return templates.TemplateResponse(request, "reportes.html", {
        "user": user, "activo": "reportes", "filas": filas[:500], "truncado": len(filas) > 500,
        "por_dia": sorted(por_dia.items()), "total": sum(por_dia.values()),
        "desde": desde.isoformat(), "hasta": hasta.isoformat(), "camara_id": camara_id,
        "camaras": db.scalars(select(Camara)).all()})


@router.get("/reportes/exportar.csv")
def exportar(desde: date | None = None, hasta: date | None = None, camara_id: int | None = None,
             user: Usuario = Depends(requiere("reportes.exportar")), db: Session = Depends(get_db)):
    desde, hasta = _rango(desde, hasta)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Fecha", "Hora", "Camara", "Tipo de vehiculo", "Total"])
    w.writerows(_agregar(db, desde, hasta, camara_id))
    nombre = f"trafico_{desde.isoformat()}_{hasta.isoformat()}.csv"
    return Response(
        "\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'})
