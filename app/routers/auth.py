from datetime import datetime

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import get_db, usuario_actual
from ..models import Usuario
from ..security import INICIO, MIN_PASSWORD, hash_password, verify_password
from ..templating import templates

router = APIRouter()


@router.get("/login")
def login_form(request: Request):
    if request.session.get("uid"):
        return RedirectResponse("/dashboard", 303)
    return templates.TemplateResponse(request, "login.html", {"error": None})


@router.post("/login")
def login(request: Request, email: str = Form(...), password: str = Form(...),
          db: Session = Depends(get_db)):
    user = db.scalar(select(Usuario).where(Usuario.email == email.strip().lower()))
    if not user or not user.activo or not verify_password(password, user.password_hash):
        return templates.TemplateResponse(
            request, "login.html", {"error": "Correo o contraseña incorrectos"}, status_code=401)
    request.session["uid"] = user.id
    user.ultimo_acceso = datetime.now()
    db.commit()
    return RedirectResponse(INICIO.get(user.rol.nombre, "/dashboard"), 303)


@router.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", 303)


@router.get("/perfil")
def perfil(request: Request, msg: str | None = None, user: Usuario = Depends(usuario_actual)):
    return templates.TemplateResponse(request, "perfil.html", {"user": user, "activo": "perfil", "msg": msg})


@router.post("/perfil/password")
def cambiar_password(actual: str = Form(...), nueva: str = Form(..., min_length=MIN_PASSWORD),
                     user: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    if not verify_password(actual, user.password_hash):
        return RedirectResponse("/perfil?msg=La contraseña actual no es correcta", 303)
    user.password_hash = hash_password(nueva)
    db.commit()
    return RedirectResponse("/perfil?msg=Contraseña actualizada", 303)
