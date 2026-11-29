from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import DATABASE_URL

_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, pool_pre_ping=True, connect_args=_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def asegurar_esquema() -> None:
    """Migración mínima: agrega camaras.calibracion si la BD fue creada con una versión anterior."""
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    if "camaras" in insp.get_table_names() and "calibracion" not in {c["name"] for c in insp.get_columns("camaras")}:
        with engine.begin() as con:
            con.execute(text("ALTER TABLE camaras ADD COLUMN calibracion JSON NULL"))
