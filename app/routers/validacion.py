from datetime import datetime

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..deps import get_db, requiere
from ..models import Camara, ConteoVehicular, Usuario, ValidacionConteo
from ..templating import templates

router = APIRouter()
META_PRECISION = 90.0  # RNF2


@router.get("/validacion")
def pantalla(request: Request, msg: str | None = None,
             user: Usuario = Depends(requiere("validacion.ver")), db: Session = Depends(get_db)):
    registros = db.scalars(select(ValidacionConteo).order_by(ValidacionConteo.periodo_inicio.desc())).all()
    precisiones = [r.precision for r in registros if r.precision is not None]
    return templates.TemplateResponse(request, "validacion.html", {
        "user": user, "activo": "validacion", "registros": registros, "msg": msg,
        "promedio": round(sum(precisiones) / len(precisiones), 2) if precisiones else None,
        "meta": META_PRECISION, "camaras": db.scalars(select(Camara)).all()})


@router.post("/validacion")
def registrar(camara_id: int = Form(...), periodo_inicio: datetime = Form(...),
              periodo_fin: datetime = Form(...), conteo_manual: int = Form(..., ge=0),
              observaciones: str = Form(""),
              user: Usuario = Depends(requiere("validacion.gestionar")),
              db: Session = Depends(get_db)):
    if periodo_fin <= periodo_inicio:
        return RedirectResponse("/validacion?msg=El fin debe ser posterior al inicio", 303)
    automatico = db.scalar(
        select(func.coalesce(func.sum(ConteoVehicular.cantidad), 0)).where(
            ConteoVehicular.camara_id == camara_id,
            ConteoVehicular.intervalo_inicio >= periodo_inicio,
            ConteoVehicular.intervalo_fin <= periodo_fin))
    db.add(ValidacionConteo(
        camara_id=camara_id, registrado_por=user.id, periodo_inicio=periodo_inicio,
        periodo_fin=periodo_fin, conteo_manual=conteo_manual, conteo_automatico=int(automatico or 0),
        observaciones=observaciones.strip() or None))
    db.commit()
    return RedirectResponse("/validacion?msg=Validación registrada", 303)
