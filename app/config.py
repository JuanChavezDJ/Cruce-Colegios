import os
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "mysql+pymysql://root:@localhost:3306/seguridad_vial")
SECRET_KEY = os.getenv("SECRET_KEY", "grand batle124")
INGEST_API_KEY = os.getenv("INGEST_API_KEY", "dev-clave-vision")
NOMBRE_COLEGIO = "U.E. Nuevo Amanecer de Fe y Alegría"

# Telemetría / centro de control (opcional). Definir en .env para mostrar la ubicación real.
INTERSECCION_ID = os.getenv("INTERSECCION_ID", "INT-01")
INTERSECCION_LAT = os.getenv("INTERSECCION_LAT", "")      # ej. -16.5000
INTERSECCION_LON = os.getenv("INTERSECCION_LON", "")      # ej. -68.1500
TELEMETRIA_VENTANA_S = int(os.getenv("TELEMETRIA_VENTANA_S", "120"))  # sin métricas en este tiempo => fuera de línea

# Motor de visión integrado (se inicia junto con el servidor)
VISION_AUTOSTART = os.getenv("VISION_AUTOSTART", "1") == "1"
VISION_MODELO = os.getenv("VISION_MODELO", "yolov8n.pt")
VISION_FPS_MAX_PEDIDO = float(os.getenv("VISION_FPS_MAX", "5"))
VISION_FPS_MAX = min(max(VISION_FPS_MAX_PEDIDO, 0.5), 10.0)         # detecciones de IA por segundo y por cámara (tope 10)
VISION_IA_PROCESO = os.getenv("VISION_IA_PROCESO", "1") == "1"     # IA en un proceso aparte de baja prioridad
VISION_FPS_VIDEO = float(os.getenv("VISION_FPS_VIDEO", "15"))      # fps del video mostrado (independiente de la IA)
VISION_IMGSZ = int(os.getenv("VISION_IMGSZ", "480"))               # entrada de YOLO: menor = más rápido
VISION_HILOS_IA = int(os.getenv("VISION_HILOS_IA", "0"))           # hilos de PyTorch (0 = automático)
VISION_ANCHO_MAX = int(os.getenv("VISION_ANCHO_MAX", "800"))        # ancho máximo de procesamiento y de búfer
VISION_BUFFER_S = int(os.getenv("VISION_BUFFER_S", "60"))           # segundos de video en memoria (DVR)
VISION_INTERVALO_MIN = int(os.getenv("VISION_INTERVALO_MIN", "5"))  # minutos por intervalo de conteo
VISION_GUARDAR_CADA_S = min(max(float(os.getenv("VISION_GUARDAR_CADA_S", "1")), 0.5), 60.0)  # guardado de conteos nuevos (tiempo casi real)
VISION_CONFIANZA = float(os.getenv("VISION_CONFIANZA", "0.30"))
PLACAS_MODELO = os.getenv("PLACAS_MODELO", "")                      # opcional: modelo YOLO de placas (.pt)