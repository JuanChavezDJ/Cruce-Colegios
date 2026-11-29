"""Modelos ORM. Reflejan las tablas de database/schema.sql (solo datos agregados)."""
from datetime import datetime

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Enum, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base

BigPK = BigInteger().with_variant(Integer, "sqlite")
SEVERIDAD = Enum("baja", "media", "alta", name="severidad")
ESTADO_ALERTA = Enum("activa", "reconocida", "resuelta", name="estado_alerta")
TIPO_ZONA = Enum("vehicular", "peatonal", name="tipo_zona")


class Rol(Base):
    __tablename__ = "roles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nombre: Mapped[str] = mapped_column(String(30), unique=True)
    descripcion: Mapped[str | None] = mapped_column(String(200))


class Usuario(Base):
    __tablename__ = "usuarios"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rol_id: Mapped[int] = mapped_column(ForeignKey("roles.id"))
    nombre: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(150), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    ultimo_acceso: Mapped[datetime | None] = mapped_column(DateTime)
    rol: Mapped[Rol] = relationship(lazy="joined")


class Camara(Base):
    __tablename__ = "camaras"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nombre: Mapped[str] = mapped_column(String(80), unique=True)
    ubicacion: Mapped[str | None] = mapped_column(String(200))
    url_stream: Mapped[str | None] = mapped_column(String(255))
    activa: Mapped[bool] = mapped_column(Boolean, default=True)
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    # {"linea": {"p1":[x,y],"p2":[x,y]}, "sentidos": [{"id","nombre","p1","p2"}]}, coordenadas normalizadas 0..1
    calibracion: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class ZonaInteres(Base):
    __tablename__ = "zonas_interes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camara_id: Mapped[int] = mapped_column(ForeignKey("camaras.id"))
    nombre: Mapped[str] = mapped_column(String(80))
    tipo: Mapped[str] = mapped_column(TIPO_ZONA, default="vehicular")
    poligono: Mapped[list] = mapped_column(JSON)
    activa: Mapped[bool] = mapped_column(Boolean, default=True)
    camara: Mapped[Camara] = relationship(lazy="joined")


class TipoVehiculo(Base):
    __tablename__ = "tipos_vehiculo"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nombre: Mapped[str] = mapped_column(String(40), unique=True)


class ConteoVehicular(Base):
    __tablename__ = "conteos_vehiculares"
    id: Mapped[int] = mapped_column(BigPK, primary_key=True)
    camara_id: Mapped[int] = mapped_column(ForeignKey("camaras.id"))
    zona_id: Mapped[int] = mapped_column(ForeignKey("zonas_interes.id"))
    tipo_vehiculo_id: Mapped[int] = mapped_column(ForeignKey("tipos_vehiculo.id"))
    intervalo_inicio: Mapped[datetime] = mapped_column(DateTime)
    intervalo_fin: Mapped[datetime] = mapped_column(DateTime)
    cantidad: Mapped[int] = mapped_column(Integer, default=0)
    tipo: Mapped[TipoVehiculo] = relationship(lazy="joined")
    camara: Mapped[Camara] = relationship(lazy="joined")


class ConteoPeatonal(Base):
    __tablename__ = "conteos_peatonales"
    id: Mapped[int] = mapped_column(BigPK, primary_key=True)
    camara_id: Mapped[int] = mapped_column(ForeignKey("camaras.id"))
    zona_id: Mapped[int] = mapped_column(ForeignKey("zonas_interes.id"))
    intervalo_inicio: Mapped[datetime] = mapped_column(DateTime)
    intervalo_fin: Mapped[datetime] = mapped_column(DateTime)
    cantidad: Mapped[int] = mapped_column(Integer, default=0)


class UmbralAlerta(Base):
    __tablename__ = "umbrales_alerta"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camara_id: Mapped[int] = mapped_column(ForeignKey("camaras.id"))
    zona_id: Mapped[int | None] = mapped_column(ForeignKey("zonas_interes.id"))
    nombre: Mapped[str] = mapped_column(String(80))
    ventana_minutos: Mapped[int] = mapped_column(Integer, default=5)
    max_vehiculos: Mapped[int] = mapped_column(Integer)
    severidad: Mapped[str] = mapped_column(SEVERIDAD, default="media")
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    camara: Mapped[Camara] = relationship(lazy="joined")


class Alerta(Base):
    __tablename__ = "alertas"
    id: Mapped[int] = mapped_column(BigPK, primary_key=True)
    umbral_id: Mapped[int] = mapped_column(ForeignKey("umbrales_alerta.id"))
    camara_id: Mapped[int] = mapped_column(ForeignKey("camaras.id"))
    generada_en: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    valor_observado: Mapped[int] = mapped_column(Integer)
    valor_umbral: Mapped[int] = mapped_column(Integer)
    severidad: Mapped[str] = mapped_column(SEVERIDAD)
    estado: Mapped[str] = mapped_column(ESTADO_ALERTA, default="activa")
    reconocida_por: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    reconocida_en: Mapped[datetime | None] = mapped_column(DateTime)
    umbral: Mapped[UmbralAlerta] = relationship(lazy="joined")
    camara: Mapped[Camara] = relationship(lazy="joined")


class ValidacionConteo(Base):
    __tablename__ = "validaciones_conteo"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    camara_id: Mapped[int] = mapped_column(ForeignKey("camaras.id"))
    registrado_por: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    periodo_inicio: Mapped[datetime] = mapped_column(DateTime)
    periodo_fin: Mapped[datetime] = mapped_column(DateTime)
    conteo_manual: Mapped[int] = mapped_column(Integer)
    conteo_automatico: Mapped[int] = mapped_column(Integer)
    observaciones: Mapped[str | None] = mapped_column(String(300))
    camara: Mapped[Camara] = relationship(lazy="joined")

    @property
    def precision(self) -> float | None:
        """Precisión (%) = 100 * (1 - |auto - manual| / manual). En MySQL existe también como columna generada."""
        if not self.conteo_manual:
            return None
        return round(100 * (1 - abs(self.conteo_automatico - self.conteo_manual) / self.conteo_manual), 2)


class MetricaSistema(Base):
    __tablename__ = "metricas_sistema"
    id: Mapped[int] = mapped_column(BigPK, primary_key=True)
    camara_id: Mapped[int] = mapped_column(ForeignKey("camaras.id"))
    registrado_en: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    latencia_ms: Mapped[int | None] = mapped_column(Integer)
    fps: Mapped[float | None] = mapped_column()
    en_linea: Mapped[bool] = mapped_column(Boolean, default=True)
