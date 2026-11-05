from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import get_db, requiere
from ..models import Alerta, Usuario
from ..templating import templates

router = APIRouter()
ESTADOS = ("activa", "reconocida", "resuelta")


@router.get("/alertas")
def lista(request: Request, estado: str | None = None,
          user: Usuario = Depends(requiere("alertas.ver")), db: Session = Depends(get_db)):
    q = select(Alerta).order_by(Alerta.generada_en.desc()).limit(200)
    if estado in ESTADOS:
        q = q.where(Alerta.estado == estado)
    return templates.TemplateResponse(request, "alertas.html", {
        "user": user, "activo": "alertas", "alertas": db.scalars(q).all(), "estado": estado})


@router.post("/alertas/{alerta_id}/{accion}")
def cambiar_estado(alerta_id: int, accion: str,
                   user: Usuario = Depends(requiere("alertas.gestionar")),
                   db: Session = Depends(get_db)):
    alerta = db.get(Alerta, alerta_id)
    if not alerta:
        raise HTTPException(404, "Alerta no encontrada")
    if accion == "reconocer" and alerta.estado == "activa":
        alerta.estado = "reconocida"
        alerta.reconocida_por = user.id
        alerta.reconocida_en = datetime.now()
    elif accion == "resolver" and alerta.estado in ("activa", "reconocida"):
        alerta.estado = "resuelta"
    else:
        raise HTTPException(400, "Acción no válida para el estado actual")
    db.commit()
    return RedirectResponse("/alertas", 303)
