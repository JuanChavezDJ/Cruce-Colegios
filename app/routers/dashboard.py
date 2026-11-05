from collections import defaultdict
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..deps import get_db, requiere
from ..models import Alerta, Camara, ConteoPeatonal, ConteoVehicular, Usuario
from ..templating import templates

router = APIRouter()


@router.get("/")
def raiz():
    return RedirectResponse("/dashboard", 303)


@router.get("/dashboard")
def dashboard(request: Request, user: Usuario = Depends(requiere("dashboard.ver")),
              db: Session = Depends(get_db)):
    camaras = db.scalars(select(Camara).where(Camara.activa.is_(True))).all()
    return templates.TemplateResponse(request, "dashboard.html", {
        "user": user, "activo": "dashboard", "camaras": camaras, "hoy": date.today().isoformat()})


@router.get("/api/dashboard/datos")
def datos(camara_id: int | None = None, fecha: date | None = None,
          user: Usuario = Depends(requiere("dashboard.ver")), db: Session = Depends(get_db)):
    fecha = fecha or date.today()
    ini = datetime.combine(fecha, time.min)
    fin = ini + timedelta(days=1)

    q = select(ConteoVehicular).where(
        ConteoVehicular.intervalo_inicio >= ini, ConteoVehicular.intervalo_inicio < fin)
    if camara_id:
        q = q.where(ConteoVehicular.camara_id == camara_id)

    por_hora, por_tipo = defaultdict(int), defaultdict(int)
    hace_1h = datetime.now() - timedelta(hours=1)
    ultima_hora = 0
    for f in db.scalars(q).all():
        por_hora[f.intervalo_inicio.hour] += f.cantidad
        por_tipo[f.tipo.nombre] += f.cantidad
        if f.intervalo_fin >= hace_1h:
            ultima_hora += f.cantidad

    horas = list(por_hora)
    lo, hi = min([6] + horas), max([20] + horas)
    rango = range(lo, hi + 1)

    qp = select(func.coalesce(func.sum(ConteoPeatonal.cantidad), 0)).where(
        ConteoPeatonal.intervalo_inicio >= ini, ConteoPeatonal.intervalo_inicio < fin)
    qa = select(Alerta).where(Alerta.estado == "activa").order_by(Alerta.generada_en.desc())
    if camara_id:
        qp = qp.where(ConteoPeatonal.camara_id == camara_id)
        qa = qa.where(Alerta.camara_id == camara_id)
    alertas = db.scalars(qa).all()

    return {
        "labels": [f"{h:02d}:00" for h in rango],
        "totales": [por_hora.get(h, 0) for h in rango],
        "por_tipo": dict(por_tipo),
        "kpis": {
            "total": sum(por_hora.values()),
            "ultima_hora": ultima_hora if fecha == date.today() else None,
            "hora_pico": f"{max(por_hora, key=por_hora.get):02d}:00" if por_hora else None,
            "peatones": int(db.scalar(qp) or 0),
            "alertas_activas": len(alertas),
        },
        "alertas": [{
            "id": a.id, "hora": a.generada_en.strftime("%d/%m %H:%M"), "camara": a.camara.nombre,
            "regla": a.umbral.nombre, "valor": a.valor_observado, "umbral": a.valor_umbral,
            "severidad": a.severidad} for a in alertas[:5]],
    }
