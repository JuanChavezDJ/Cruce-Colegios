# Módulo de visión artificial (siguiente etapa)

Aquí irá el detector de vehículos (Python + OpenCV + modelo preentrenado tipo YOLO).

Contrato con el sistema web — el módulo **solo envía conteos agregados**:

```python
from vision.cliente_api import enviar_conteos, enviar_metricas

enviar_conteos([{
    "camara_id": 1, "zona_id": 1, "tipo_vehiculo": "auto",
    "intervalo_inicio": inicio, "intervalo_fin": fin, "cantidad": 12,
}])
```

- Los fotogramas se procesan en memoria y se descartan; nunca se envían ni se guardan.
- Cada intervalo cerrado de 5 minutos se envía una vez (la API acumula si el intervalo ya existe).
- Para probar el dashboard antes de tener el detector: `python -m vision.simulador --dias 3`.
