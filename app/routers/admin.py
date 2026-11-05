import json
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import get_db, requiere
from ..models import Camara, Rol, UmbralAlerta, Usuario, ZonaInteres
from ..security import hash_password
from ..templating import templates

router = APIRouter(prefix="/admin")


def _volver(ruta: str, msg: str | None = None):
    return RedirectResponse(ruta + (f"?msg={quote(msg)}" if msg else ""), 303)


# ---------------------------- Usuarios ----------------------------
@router.get("/usuarios")
def usuarios(request: Request, msg: str | None = None,
             user: Usuario = Depends(requiere("admin.usuarios")), db: Session = Depends(get_db)):
    return templates.TemplateResponse(request, "admin_usuarios.html", {
        "user": user, "activo": "usuarios", "msg": msg,
        "usuarios": db.scalars(select(Usuario).order_by(Usuario.nombre)).all(),
        "roles": db.scalars(select(Rol)).all()})


@router.post("/usuarios")
def crear_usuario(nombre: str = Form(...), email: str = Form(...),
                  password: str = Form(..., min_length=6), rol_id: int = Form(...),
                  user: Usuario = Depends(requiere("admin.usuarios")), db: Session = Depends(get_db)):
    email = email.strip().lower()
    if db.scalar(select(Usuario.id).where(Usuario.email == email)):
        return _volver("/admin/usuarios", "Ese correo ya está registrado")
    db.add(Usuario(nombre=nombre.strip(), email=email, rol_id=rol_id,
                   password_hash=hash_password(password)))
    db.commit()
    return _volver("/admin/usuarios", "Usuario creado")


@router.post("/usuarios/{uid}/toggle")
def activar_usuario(uid: int, user: Usuario = Depends(requiere("admin.usuarios")),
                    db: Session = Depends(get_db)):
    objetivo = db.get(Usuario, uid)
    if not objetivo:
        raise HTTPException(404)
    if objetivo.id == user.id:
        return _volver("/admin/usuarios", "No puedes desactivar tu propia cuenta")
    objetivo.activo = not objetivo.activo
    db.commit()
    return _volver("/admin/usuarios")


# ------------------- Cámaras, zonas y umbrales -------------------
@router.get("/configuracion")
def configuracion(request: Request, msg: str | None = None,
                  user: Usuario = Depends(requiere("admin.configuracion")),
                  db: Session = Depends(get_db)):
    return templates.TemplateResponse(request, "admin_config.html", {
        "user": user, "activo": "config", "msg": msg,
        "camaras": db.scalars(select(Camara)).all(),
        "zonas": db.scalars(select(ZonaInteres)).all(),
        "umbrales": db.scalars(select(UmbralAlerta)).all()})


@router.post("/camaras")
def crear_camara(nombre: str = Form(...), ubicacion: str = Form(""), url_stream: str = Form(""),
                 user: Usuario = Depends(requiere("admin.configuracion")),
                 db: Session = Depends(get_db)):
    if db.scalar(select(Camara.id).where(Camara.nombre == nombre.strip())):
        return _volver("/admin/configuracion", "Ya existe una cámara con ese nombre")
    db.add(Camara(nombre=nombre.strip(), ubicacion=ubicacion or None, url_stream=url_stream or None))
    db.commit()
    return _volver("/admin/configuracion", "Cámara creada")


@router.post("/zonas")
def crear_zona(camara_id: int = Form(...), nombre: str = Form(...), tipo: str = Form("vehicular"),
               poligono: str = Form(...),
               user: Usuario = Depends(requiere("admin.configuracion")),
               db: Session = Depends(get_db)):
    try:
        puntos = json.loads(poligono)
        assert isinstance(puntos, list) and len(puntos) >= 3
    except (ValueError, AssertionError):
        return _volver("/admin/configuracion", "Polígono inválido: use [[x,y],[x,y],[x,y],...]")
    db.add(ZonaInteres(camara_id=camara_id, nombre=nombre.strip(), tipo=tipo, poligono=puntos))
    db.commit()
    return _volver("/admin/configuracion", "Zona creada")


@router.post("/umbrales")
def crear_umbral(camara_id: int = Form(...), zona_id: str = Form(""), nombre: str = Form(...),
                 ventana_minutos: int = Form(5, ge=1), max_vehiculos: int = Form(..., ge=1),
                 severidad: str = Form("media"),
                 user: Usuario = Depends(requiere("admin.configuracion")),
                 db: Session = Depends(get_db)):
    db.add(UmbralAlerta(
        camara_id=camara_id, zona_id=int(zona_id) if zona_id else None, nombre=nombre.strip(),
        ventana_minutos=ventana_minutos, max_vehiculos=max_vehiculos, severidad=severidad))
    db.commit()
    return _volver("/admin/configuracion", "Umbral creado")


@router.post("/umbrales/{uid}/toggle")
def activar_umbral(uid: int, user: Usuario = Depends(requiere("admin.configuracion")),
                   db: Session = Depends(get_db)):
    u = db.get(UmbralAlerta, uid)
    if not u:
        raise HTTPException(404)
    u.activo = not u.activo
    db.commit()
    return _volver("/admin/configuracion")
