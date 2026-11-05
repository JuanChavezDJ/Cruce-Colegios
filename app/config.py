import os
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "mysql+pymysql://root:@localhost:3306/seguridad_vial")
SECRET_KEY = os.getenv("SECRET_KEY", "grand batle124")
INGEST_API_KEY = os.getenv("INGEST_API_KEY", "dev-clave-vision")
NOMBRE_COLEGIO = "U.E. Nuevo Amanecer de Fe y Alegría"
