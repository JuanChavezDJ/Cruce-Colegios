"""Prepara la BD para usar el sistema: roles, tipos de vehículo, cámara/zona/umbral por defecto y administrador.

Uso:
    python -m scripts.inicializar
    python -m scripts.inicializar --email admin@colegio.bo --password MiClave123 --nombre "Administrador"
Es seguro ejecutarlo varias veces.
"""
import argparse
import getpass

from sqlalchemy import select

from app.config import DATABASE_URL
from app.database import Base, SessionLocal, engine
from app.models import Camara, Rol, TipoVehiculo, UmbralAlerta, Usuario, ZonaInteres
from app.security import DESCRIPCION_ROLES, hash_password

TIPOS = ["auto", "motocicleta", "minibus", "bus", "camion", "otro"]


def inicializar(email: str, password: str, nombre: str = "Administrador") -> None:
    if DATABASE_URL.startswith("sqlite"):          # solo para pruebas locales sin MySQL
        Base.metadata.create_all(engine)
    with SessionLocal() as db:
        # Compatibilidad con el script SQL inicial (rol 'direccion' -> 'director')
        viejo = db.scalar(select(Rol).where(Rol.nombre == "direccion"))
        if viejo and not db.scalar(select(Rol).where(Rol.nombre == "director")):
            viejo.nombre = "director"
            db.flush()   # aplicar el cambio antes de buscar/crear los demás roles
        for nombre_rol, desc in DESCRIPCION_ROLES.items():
            rol = db.scalar(select(Rol).where(Rol.nombre == nombre_rol))
            if rol:
                rol.descripcion = desc
            else:
                db.add(Rol(nombre=nombre_rol, descripcion=desc))
        for t in TIPOS:
            if not db.scalar(select(TipoVehiculo).where(TipoVehiculo.nombre == t)):
                db.add(TipoVehiculo(nombre=t))
        db.commit()

        cam = db.scalar(select(Camara).limit(1))
        if not cam:
            cam = Camara(nombre="CAM-01 Carretera a Viacha",
                         ubicacion="Frente al colegio, carretera a Viacha esq. calle Naturaleza")
            db.add(cam)
            db.commit()
        zona = db.scalar(select(ZonaInteres).where(ZonaInteres.camara_id == cam.id))
        if not zona:
            zona = ZonaInteres(camara_id=cam.id, nombre="Cruce principal", tipo="vehicular",
                               poligono=[[0, 0], [1280, 0], [1280, 720], [0, 720]])
            db.add(zona)
            db.commit()
        if not db.scalar(select(UmbralAlerta).where(UmbralAlerta.camara_id == cam.id)):
            db.add(UmbralAlerta(camara_id=cam.id, nombre="Flujo alto en 5 min", ventana_minutos=5,
                                max_vehiculos=60, severidad="media"))
            db.commit()

        email = email.strip().lower()
        if not db.scalar(select(Usuario).where(Usuario.email == email)):
            rol_admin = db.scalar(select(Rol).where(Rol.nombre == "administrador"))
            db.add(Usuario(nombre=nombre, email=email, rol_id=rol_admin.id,
                           password_hash=hash_password(password)))
            db.commit()
            print(f"Administrador creado: {email}")
        else:
            print(f"El usuario {email} ya existe (no se modificó).")
        print(f"Cámara id={cam.id}, zona id={zona.id} listas. Roles, tipos y umbral por defecto verificados.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--email")
    ap.add_argument("--password")
    ap.add_argument("--nombre", default="Administrador")
    a = ap.parse_args()
    email = a.email or input("Correo del administrador: ")
    password = a.password or getpass.getpass("Contraseña (mín. 6): ")
    inicializar(email, password, a.nombre)