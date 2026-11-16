"""API que usa el módulo de visión para enviar SOLO conteos agregados (sin imágenes)."""
import secrets
from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import INGEST_API_KEY
from ..deps import get_db
from ..models import Camara, ConteoPeatonal, ConteoVehicular, MetricaSistema, TipoVehiculo, ZonaInteres
from ..services import telemetria
from ..services.alertas import evaluar_umbrales

router = APIRouter(prefix="/api/ingest", tags=["ingest"])


def verificar_clave(x_api_key: str = Header(...)):
    if not secrets.compare_digest(x_api_key, INGEST_API_KEY):
        raise HTTPException(401, "Clave de API inválida")


class ConteoIn(BaseModel):
    camara_id: int
    zona_id: int
    tipo_vehiculo: str                 # nombre del catálogo: auto, motocicleta, minibus...
    intervalo_inicio: datetime         # hora local de Bolivia, sin zona horaria
    intervalo_fin: datetime
    cantidad: int = Field(ge=0)


class PeatonesIn(BaseModel):
    camara_id: int
    zona_id: int
    intervalo_inicio: datetime
    intervalo_fin: datetime
    cantidad: int = Field(ge=0)


class MetricaIn(BaseModel):
    camara_id: int
    latencia_ms: int | None = Field(default=None, ge=0)
    fps: float | None = Field(default=None, ge=0)
    en_linea: bool = True
    buffer_pct: float | None = Field(default=None, ge=0, le=100)   # ocupación del búfer de sensores/fotogramas


def _naive(d: datetime) -> datetime:
    return d.replace(tzinfo=None)


@router.post("/conteos", dependencies=[Depends(verificar_clave)])
def recibir_conteos(lote: list[ConteoIn], db: Session = Depends(get_db)):
    """Recibe un lote. La cantidad se ACUMULA si ya existe el intervalo (UPSERT)."""
    tipos = {t.nombre: t.id for t in db.scalars(select(TipoVehiculo)).all()}
    if "otro" not in tipos:
        raise HTTPException(500, "Falta el tipo 'otro' en tipos_vehiculo")
    referencias = {}
    for c in lote:
        ini, fin = _naive(c.intervalo_inicio), _naive(c.intervalo_fin)
        tipo_id = tipos.get(c.tipo_vehiculo, tipos["otro"])
        fila = db.scalar(select(ConteoVehicular).where(
            ConteoVehicular.camara_id == c.camara_id, ConteoVehicular.zona_id == c.zona_id,
            ConteoVehicular.tipo_vehiculo_id == tipo_id, ConteoVehicular.intervalo_inicio == ini))
        if fila:
            fila.cantidad += c.cantidad
        else:
            db.add(ConteoVehicular(
                camara_id=c.camara_id, zona_id=c.zona_id, tipo_vehiculo_id=tipo_id,
                intervalo_inicio=ini, intervalo_fin=fin, cantidad=c.cantidad))
        db.flush()
        referencias[(c.camara_id, c.zona_id, fin)] = True
    db.commit()
    alertas = sum(evaluar_umbrales(db, cam, zona, ref)
                  for (cam, zona, ref) in sorted(referencias, key=lambda k: k[2]))
    return {"ok": True, "recibidos": len(lote), "alertas_generadas": alertas}


@router.post("/peatones", dependencies=[Depends(verificar_clave)])
def recibir_peatones(lote: list[PeatonesIn], db: Session = Depends(get_db)):
    for c in lote:
        ini = _naive(c.intervalo_inicio)
        fila = db.scalar(select(ConteoPeatonal).where(
            ConteoPeatonal.camara_id == c.camara_id, ConteoPeatonal.zona_id == c.zona_id,
            ConteoPeatonal.intervalo_inicio == ini))
        if fila:
            fila.cantidad += c.cantidad
        else:
            db.add(ConteoPeatonal(camara_id=c.camara_id, zona_id=c.zona_id, intervalo_inicio=ini,
                                  intervalo_fin=_naive(c.intervalo_fin), cantidad=c.cantidad))
        db.flush()
    db.commit()
    return {"ok": True, "recibidos": len(lote)}


@router.post("/metricas", dependencies=[Depends(verificar_clave)])
def recibir_metricas(m: MetricaIn, db: Session = Depends(get_db)):
    db.add(MetricaSistema(camara_id=m.camara_id, latencia_ms=m.latencia_ms, fps=m.fps,
                          en_linea=m.en_linea, registrado_en=datetime.now()))
    db.commit()
    telemetria.registrar(m.camara_id, buffer_pct=m.buffer_pct)
    return {"ok": True}


@router.get("/camaras", dependencies=[Depends(verificar_clave)])
def camaras_para_vision(db: Session = Depends(get_db)):
    """Cámaras activas con stream, y su primera zona vehicular activa. Lo consume vision/multicamara.py."""
    zonas: dict[int, int] = {}
    for z in db.scalars(select(ZonaInteres).where(ZonaInteres.activa.is_(True), ZonaInteres.tipo == "vehicular")
                        .order_by(ZonaInteres.id)):
        zonas.setdefault(z.camara_id, z.id)
    cams = db.scalars(select(Camara).where(Camara.activa.is_(True), Camara.url_stream.is_not(None))
                      .order_by(Camara.id)).all()
    return [{"id": c.id, "nombre": c.nombre, "url_stream": c.url_stream, "zona_id": zonas.get(c.id)} for c in cams]
