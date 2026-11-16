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
