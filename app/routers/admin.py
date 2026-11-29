"""Administración: CRUD de usuarios, cámaras y umbrales de alerta."""
import json
import re
from urllib.parse import quote, urlparse

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..deps import get_db, requiere
from ..models import (Alerta, Camara, ConteoPeatonal, ConteoVehicular, MetricaSistema, Rol, UmbralAlerta,
                      Usuario, ValidacionConteo, ZonaInteres)
from ..security import (DESCRIPCION_ROLES, ETIQUETAS_PERMISOS, MIN_PASSWORD, PERMISOS, TODOS, hash_password)
from ..services.motor_vision import motor
from ..templating import templates

router = APIRouter(prefix="/admin")

SEVERIDADES = ("baja", "media", "alta")
ESQUEMAS_STREAM = ("http", "https", "rtsp", "rtsps")
POLIGONO_COMPLETO = [[0, 0], [1280, 0], [1280, 720], [0, 720]]
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _volver(ruta: str, msg: str | None = None):
    return RedirectResponse(ruta + (f"?msg={quote(msg)}" if msg else ""), 303)


def _ocultar(url: str | None) -> str:
    """Muestra la URL sin usuario ni contraseña (rtsp://user:clave@host -> rtsp://***@host)."""
    if not url:
        return "—"
    try:
        p = urlparse(url)
        if p.username or p.password:
            host = p.hostname or ""
            return p._replace(netloc="***@" + host + (f":{p.port}" if p.port else "")).geturl()
    except ValueError:
        return "(URL inválida)"
    return url


def _sincronizar():
    """Aplica de inmediato los cambios de cámaras al motor de visión (inicia/detiene/reconfigura)."""
    try:
        motor.sincronizar()
    except Exception:
        pass


def _entero(valor: str, nombre: str, minimo: int, maximo: int) -> int:
    try:
        n = int(str(valor).strip())
    except ValueError:
        raise ValueError(f"{nombre} debe ser un número entero")
    if not minimo <= n <= maximo:
        raise ValueError(f"{nombre} debe estar entre {minimo} y {maximo}")
    return n


# =============================== Usuarios ===============================
def _admins_activos(db: Session, excluir_id: int) -> int:
    return db.scalar(select(func.count()).select_from(Usuario).join(Rol).where(
        Rol.nombre == "administrador", Usuario.activo.is_(True), Usuario.id != excluir_id)) or 0


def _validar_usuario(db: Session, nombre: str, email: str, rol_id: int, excluir_id: int | None = None):
    nombre, email = nombre.strip(), email.strip().lower()
    if not nombre or len(nombre) > 100:
        raise ValueError("El nombre es obligatorio (máx. 100 caracteres)")
    if len(email) > 150 or not EMAIL_RE.match(email):
        raise ValueError("El correo no es válido")
    q = select(Usuario.id).where(Usuario.email == email)
    if excluir_id:
        q = q.where(Usuario.id != excluir_id)
    if db.scalar(q):
        raise ValueError("Ese correo ya está registrado")
    rol = db.get(Rol, rol_id)
    if not rol:
        raise ValueError("El rol seleccionado no existe")
    return nombre, email, rol


def _validar_password(password: str):
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"La contraseña debe tener al menos {MIN_PASSWORD} caracteres")


@router.get("/usuarios")
def usuarios(request: Request, msg: str | None = None,
             user: Usuario = Depends(requiere("admin.usuarios")), db: Session = Depends(get_db)):
    roles = db.scalars(select(Rol).order_by(Rol.id)).all()
    return templates.TemplateResponse(request, "admin_usuarios.html", {
        "user": user, "activo": "usuarios", "msg": msg, "min_password": MIN_PASSWORD,
        "usuarios": db.scalars(select(Usuario).order_by(Usuario.nombre)).all(), "roles": roles,
        "matriz": [(k, ETIQUETAS_PERMISOS.get(k, k)) for k in sorted(TODOS)],
        "permisos": PERMISOS, "descripcion_roles": DESCRIPCION_ROLES})


@router.post("/usuarios")
def crear_usuario(nombre: str = Form(...), email: str = Form(...), password: str = Form(...),
                  rol_id: int = Form(...),
                  user: Usuario = Depends(requiere("admin.usuarios")), db: Session = Depends(get_db)):
    try:
        nombre, email, _ = _validar_usuario(db, nombre, email, rol_id)
        _validar_password(password)
    except ValueError as e:
        return _volver("/admin/usuarios", str(e))
    db.add(Usuario(nombre=nombre, email=email, rol_id=rol_id, password_hash=hash_password(password)))
    db.commit()
    return _volver("/admin/usuarios", "Usuario creado")


@router.post("/usuarios/{uid}/editar")
def editar_usuario(uid: int, nombre: str = Form(...), email: str = Form(...), rol_id: int = Form(...),
                   user: Usuario = Depends(requiere("admin.usuarios")), db: Session = Depends(get_db)):
    objetivo = db.get(Usuario, uid)
    if not objetivo:
        raise HTTPException(404)
    try:
        nombre, email, rol = _validar_usuario(db, nombre, email, rol_id, excluir_id=uid)
    except ValueError as e:
        return _volver("/admin/usuarios", str(e))
    if rol.nombre != objetivo.rol.nombre:
        if objetivo.id == user.id:
            return _volver("/admin/usuarios", "No puedes cambiar tu propio rol")
        if objetivo.rol.nombre == "administrador" and _admins_activos(db, uid) == 0:
            return _volver("/admin/usuarios", "Debe quedar al menos un administrador activo")
    objetivo.nombre, objetivo.email, objetivo.rol_id = nombre, email, rol.id
    db.commit()
    return _volver("/admin/usuarios", "Usuario actualizado")


@router.post("/usuarios/{uid}/password")
def restablecer_password(uid: int, nueva: str = Form(...),
                         user: Usuario = Depends(requiere("admin.usuarios")), db: Session = Depends(get_db)):
    objetivo = db.get(Usuario, uid)
    if not objetivo:
        raise HTTPException(404)
    try:
        _validar_password(nueva)
    except ValueError as e:
        return _volver("/admin/usuarios", str(e))
    objetivo.password_hash = hash_password(nueva)
    db.commit()
    return _volver("/admin/usuarios", f"Contraseña de {objetivo.nombre} actualizada")


@router.post("/usuarios/{uid}/toggle")
def activar_usuario(uid: int, user: Usuario = Depends(requiere("admin.usuarios")),
                    db: Session = Depends(get_db)):
    objetivo = db.get(Usuario, uid)
    if not objetivo:
        raise HTTPException(404)
    if objetivo.id == user.id:
        return _volver("/admin/usuarios", "No puedes desactivar tu propia cuenta")
    if objetivo.activo and objetivo.rol.nombre == "administrador" and _admins_activos(db, uid) == 0:
        return _volver("/admin/usuarios", "Debe quedar al menos un administrador activo")
    objetivo.activo = not objetivo.activo
    db.commit()
    return _volver("/admin/usuarios", "Usuario activado" if objetivo.activo else "Usuario desactivado")


@router.post("/usuarios/{uid}/eliminar")
def eliminar_usuario(uid: int, user: Usuario = Depends(requiere("admin.usuarios")),
                     db: Session = Depends(get_db)):
    objetivo = db.get(Usuario, uid)
    if not objetivo:
        raise HTTPException(404)
    if objetivo.id == user.id:
        return _volver("/admin/usuarios", "No puedes eliminar tu propia cuenta")
    if objetivo.rol.nombre == "administrador" and objetivo.activo and _admins_activos(db, uid) == 0:
        return _volver("/admin/usuarios", "Debe quedar al menos un administrador activo")
    usos = (db.scalar(select(func.count()).select_from(Alerta).where(Alerta.reconocida_por == uid)) or 0) + \
           (db.scalar(select(func.count()).select_from(ValidacionConteo).where(ValidacionConteo.registrado_por == uid)) or 0)
    if usos:
        return _volver("/admin/usuarios", "Este usuario tiene alertas o validaciones registradas; desactívalo para conservar el historial")
    db.delete(objetivo)
    db.commit()
    return _volver("/admin/usuarios", "Usuario eliminado")


# =============================== Cámaras ===============================
def _validar_camara(db: Session, nombre: str, ubicacion: str, url: str, excluir_id: int | None = None):
    nombre, ubicacion, url = nombre.strip(), ubicacion.strip() or None, url.strip() or None
    if not nombre or len(nombre) > 80:
        raise ValueError("El nombre es obligatorio (máx. 80 caracteres)")
    if ubicacion and len(ubicacion) > 200:
        raise ValueError("La ubicación no puede superar 200 caracteres")
    if url:
        try:
            p = urlparse(url)
            valida = p.scheme in ESQUEMAS_STREAM and bool(p.hostname)
        except ValueError:
            valida = False
        if not valida or len(url) > 255:
            raise ValueError("La URL del stream debe comenzar con http://, https:// o rtsp:// e incluir el servidor (máx. 255 caracteres)")
    q = select(Camara.id).where(func.lower(Camara.nombre) == nombre.lower())
    if excluir_id:
        q = q.where(Camara.id != excluir_id)
    if db.scalar(q):
        raise ValueError("Ya existe una cámara con ese nombre")
    return nombre, ubicacion, url


@router.get("/configuracion")
def configuracion(request: Request, msg: str | None = None,
                  user: Usuario = Depends(requiere("admin.configuracion")),
                  db: Session = Depends(get_db)):
    return templates.TemplateResponse(request, "admin_config.html", {
        "user": user, "activo": "config", "msg": msg, "ocultar": _ocultar,
        "camaras": db.scalars(select(Camara).order_by(Camara.id)).all(),
        "zonas": db.scalars(select(ZonaInteres).order_by(ZonaInteres.id)).all(),
        "umbrales": db.scalars(select(UmbralAlerta).order_by(UmbralAlerta.id)).all()})


@router.post("/camaras")
def crear_camara(nombre: str = Form(...), ubicacion: str = Form(""), url_stream: str = Form(""),
                 user: Usuario = Depends(requiere("admin.configuracion")), db: Session = Depends(get_db)):
    try:
        nombre, ubicacion, url = _validar_camara(db, nombre, ubicacion, url_stream)
    except ValueError as e:
        return _volver("/admin/configuracion", str(e))
    cam = Camara(nombre=nombre, ubicacion=ubicacion, url_stream=url)
    db.add(cam)
    db.flush()
    # Zona por defecto (cuadro completo) para que el contador pueda registrar conteos desde el primer momento
    db.add(ZonaInteres(camara_id=cam.id, nombre="Cruce principal", tipo="vehicular", poligono=POLIGONO_COMPLETO))
    db.commit()
    _sincronizar()
    return _volver("/admin/configuracion", "Cámara creada con una zona de conteo por defecto")


@router.post("/camaras/{cid}/editar")
def editar_camara(cid: int, nombre: str = Form(...), ubicacion: str = Form(""), url_stream: str = Form(""),
                  activa: str = Form("1"),
                  user: Usuario = Depends(requiere("admin.configuracion")), db: Session = Depends(get_db)):
    cam = db.get(Camara, cid)
    if not cam:
        raise HTTPException(404)
    try:
        cam.nombre, cam.ubicacion, cam.url_stream = _validar_camara(db, nombre, ubicacion, url_stream, excluir_id=cid)
    except ValueError as e:
        db.rollback()
        return _volver("/admin/configuracion", str(e))
    cam.activa = activa == "1"
    db.commit()
    _sincronizar()
    return _volver("/admin/configuracion", "Cámara actualizada")


@router.post("/camaras/{cid}/toggle")
def activar_camara(cid: int, user: Usuario = Depends(requiere("admin.configuracion")),
                   db: Session = Depends(get_db)):
    cam = db.get(Camara, cid)
    if not cam:
        raise HTTPException(404)
    cam.activa = not cam.activa
    db.commit()
    _sincronizar()
    return _volver("/admin/configuracion", "Cámara activada" if cam.activa else "Cámara desactivada")


@router.post("/camaras/{cid}/eliminar")
def eliminar_camara(cid: int, user: Usuario = Depends(requiere("admin.configuracion")),
                    db: Session = Depends(get_db)):
    cam = db.get(Camara, cid)
    if not cam:
        raise HTTPException(404)
    historial = {
        "conteos": db.scalar(select(func.count()).select_from(ConteoVehicular).where(ConteoVehicular.camara_id == cid)) or 0,
        "conteos de peatones": db.scalar(select(func.count()).select_from(ConteoPeatonal).where(ConteoPeatonal.camara_id == cid)) or 0,
        "alertas": db.scalar(select(func.count()).select_from(Alerta).where(Alerta.camara_id == cid)) or 0,
        "validaciones": db.scalar(select(func.count()).select_from(ValidacionConteo).where(ValidacionConteo.camara_id == cid)) or 0}
    con_datos = ", ".join(f"{n} {k}" for k, n in historial.items() if n)
    if con_datos:
        return _volver("/admin/configuracion", f"No se puede eliminar: la cámara tiene historial ({con_datos}). Desactívala para conservar los datos")
    db.execute(delete(MetricaSistema).where(MetricaSistema.camara_id == cid))
    db.execute(delete(UmbralAlerta).where(UmbralAlerta.camara_id == cid))
    db.execute(delete(ZonaInteres).where(ZonaInteres.camara_id == cid))
    db.delete(cam)
    db.commit()
    _sincronizar()
    return _volver("/admin/configuracion", "Cámara eliminada")


# =============================== Zonas ===============================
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
    if tipo not in ("vehicular", "peatonal") or not db.get(Camara, camara_id) or not nombre.strip():
        return _volver("/admin/configuracion", "Datos de zona inválidos")
    db.add(ZonaInteres(camara_id=camara_id, nombre=nombre.strip()[:80], tipo=tipo, poligono=puntos))
    db.commit()
    return _volver("/admin/configuracion", "Zona creada")


# =============================== Umbrales ===============================
def _validar_umbral(db: Session, camara_id: int, zona_id: str, nombre: str, ventana: str, maximo: str,
                    severidad: str):
    if not db.get(Camara, camara_id):
        raise ValueError("La cámara seleccionada no existe")
    zid = None
    if str(zona_id).strip():
        zid = _entero(zona_id, "La zona", 1, 2**31 - 1)
        z = db.get(ZonaInteres, zid)
        if not z or z.camara_id != camara_id:
            raise ValueError("La zona no pertenece a la cámara seleccionada")
    nombre = nombre.strip()
    if not nombre or len(nombre) > 80:
        raise ValueError("El nombre es obligatorio (máx. 80 caracteres)")
    if severidad not in SEVERIDADES:
        raise ValueError("Severidad inválida")
    return (zid, nombre, _entero(ventana, "La ventana", 1, 1440),
            _entero(maximo, "El máximo de vehículos", 1, 100000), severidad)


@router.post("/umbrales")
def crear_umbral(camara_id: int = Form(...), zona_id: str = Form(""), nombre: str = Form(...),
                 ventana_minutos: str = Form("5"), max_vehiculos: str = Form(...), severidad: str = Form("media"),
                 user: Usuario = Depends(requiere("admin.configuracion")), db: Session = Depends(get_db)):
    try:
        zid, nombre, vent, maxv, sev = _validar_umbral(db, camara_id, zona_id, nombre, ventana_minutos,
                                                       max_vehiculos, severidad)
    except ValueError as e:
        return _volver("/admin/configuracion", str(e))
    db.add(UmbralAlerta(camara_id=camara_id, zona_id=zid, nombre=nombre, ventana_minutos=vent,
                        max_vehiculos=maxv, severidad=sev))
    db.commit()
    return _volver("/admin/configuracion", "Umbral creado")


@router.post("/umbrales/{uid}/editar")
def editar_umbral(uid: int, camara_id: int = Form(...), zona_id: str = Form(""), nombre: str = Form(...),
                  ventana_minutos: str = Form(...), max_vehiculos: str = Form(...), severidad: str = Form(...),
                  activo: str = Form("1"),
                  user: Usuario = Depends(requiere("admin.configuracion")), db: Session = Depends(get_db)):
    u = db.get(UmbralAlerta, uid)
    if not u:
        raise HTTPException(404)
    try:
        zid, nombre, vent, maxv, sev = _validar_umbral(db, camara_id, zona_id, nombre, ventana_minutos,
                                                       max_vehiculos, severidad)
    except ValueError as e:
        return _volver("/admin/configuracion", str(e))
    u.camara_id, u.zona_id, u.nombre, u.ventana_minutos = camara_id, zid, nombre, vent
    u.max_vehiculos, u.severidad, u.activo = maxv, sev, activo == "1"
    db.commit()
    return _volver("/admin/configuracion", "Umbral actualizado")


@router.post("/umbrales/{uid}/toggle")
def activar_umbral(uid: int, user: Usuario = Depends(requiere("admin.configuracion")),
                   db: Session = Depends(get_db)):
    u = db.get(UmbralAlerta, uid)
    if not u:
        raise HTTPException(404)
    u.activo = not u.activo
    db.commit()
    return _volver("/admin/configuracion", "Umbral activado" if u.activo else "Umbral desactivado")


@router.post("/umbrales/{uid}/eliminar")
def eliminar_umbral(uid: int, user: Usuario = Depends(requiere("admin.configuracion")),
                    db: Session = Depends(get_db)):
    u = db.get(UmbralAlerta, uid)
    if not u:
        raise HTTPException(404)
    n = db.scalar(select(func.count()).select_from(Alerta).where(Alerta.umbral_id == uid)) or 0
    if n:
        return _volver("/admin/configuracion", f"No se puede eliminar: tiene {n} alertas registradas. Desactívalo para conservar el historial")
    db.delete(u)
    db.commit()
    return _volver("/admin/configuracion", "Umbral eliminado")
