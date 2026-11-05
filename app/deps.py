from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .database import SessionLocal
from .models import Usuario
from .security import tiene_permiso


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def usuario_actual(request: Request, db: Session = Depends(get_db)) -> Usuario:
    uid = request.session.get("uid")
    user = db.get(Usuario, uid) if uid else None
    if not user or not user.activo:
        request.session.clear()
        raise HTTPException(status_code=303, headers={"Location": "/login"})
    return user


def requiere(permiso: str):
    """Dependencia: exige sesión iniciada y que el rol tenga el permiso."""
    def verificar(user: Usuario = Depends(usuario_actual)) -> Usuario:
        if not tiene_permiso(user.rol.nombre, permiso):
            raise HTTPException(status_code=403, detail="Sin permiso")
        return user
    return verificar
