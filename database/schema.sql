-- =====================================================================
-- Sistema de monitoreo de seguridad vial en entornos escolares
-- U.E. Nuevo Amanecer de Fe y Alegría "A y B"
-- Base de datos: MySQL 8.0.16+ (también funciona en MariaDB 10.5+)
--
-- PRINCIPIO DE DISEÑO (Privacy by Design):
-- Esta BD almacena ÚNICAMENTE información agregada (conteos por
-- intervalo de tiempo). No existen campos para imágenes, video,
-- rostros, placas ni identificación de personas.
--
-- NOTA SOBRE FECHAS: se usa DATETIME en hora local (Bolivia, UTC-4).
-- El módulo de visión y el backend deben escribir siempre la misma zona.
-- =====================================================================

CREATE DATABASE IF NOT EXISTS seguridad_vial
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE seguridad_vial;

-- ---------------------------------------------------------------------
-- 1. USUARIOS Y ROLES
-- ---------------------------------------------------------------------
CREATE TABLE roles (
    id          TINYINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    nombre      VARCHAR(30)  NOT NULL UNIQUE,
    descripcion VARCHAR(200)
) ENGINE=InnoDB;

CREATE TABLE usuarios (
    id             INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    rol_id         TINYINT UNSIGNED NOT NULL,
    nombre         VARCHAR(100) NOT NULL,
    email          VARCHAR(150) NOT NULL UNIQUE,
    password_hash  VARCHAR(255) NOT NULL,          -- nunca guardar la contraseña en texto plano
    activo         BOOLEAN      NOT NULL DEFAULT TRUE,
    creado_en      DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    ultimo_acceso  DATETIME     NULL,
    CONSTRAINT fk_usuarios_rol FOREIGN KEY (rol_id) REFERENCES roles(id)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- 2. INFRAESTRUCTURA DE CAPTURA (cámaras y zonas de interés)
-- ---------------------------------------------------------------------
CREATE TABLE camaras (
    id           INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    nombre       VARCHAR(80)  NOT NULL UNIQUE,
    ubicacion    VARCHAR(200),                      -- ej. "Carretera a Viacha esq. calle Naturaleza"
    url_stream   VARCHAR(255),                      -- URL del flujo (IP Webcam / RTSP)
    activa       BOOLEAN      NOT NULL DEFAULT TRUE,
    creado_en    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- Regiones de Interés (ROI) por cámara (RF10)
CREATE TABLE zonas_interes (
    id          INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    camara_id   INT UNSIGNED NOT NULL,
    nombre      VARCHAR(80)  NOT NULL,              -- ej. "Cruce peatonal", "Carril sentido Viacha"
    tipo        ENUM('vehicular', 'peatonal') NOT NULL DEFAULT 'vehicular',
    poligono    JSON         NOT NULL,              -- [[x1,y1],[x2,y2],...] en píxeles
    activa      BOOLEAN      NOT NULL DEFAULT TRUE,
    UNIQUE KEY uq_zona_camara_nombre (camara_id, nombre),
    CONSTRAINT fk_zonas_camara FOREIGN KEY (camara_id) REFERENCES camaras(id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- 3. CATÁLOGO DE TIPOS DE VEHÍCULO (RF8)
-- ---------------------------------------------------------------------
CREATE TABLE tipos_vehiculo (
    id      TINYINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    nombre  VARCHAR(40) NOT NULL UNIQUE             -- coincide con las clases del modelo
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- 4. DATOS AGREGADOS DE TRÁNSITO (RF2, RF5, RF7)
-- ---------------------------------------------------------------------
-- Una fila = cantidad de vehículos de un tipo, en una zona, en un
-- intervalo de tiempo (ej. 5 minutos). Con esta granularidad se pueden
-- generar alertas rápidas y luego agrupar por hora en las consultas.
--
-- UPSERT desde el backend:
--   INSERT INTO conteos_vehiculares
--     (camara_id, zona_id, tipo_vehiculo_id, intervalo_inicio, intervalo_fin, cantidad)
--   VALUES (%s, %s, %s, %s, %s, %s)
--   ON DUPLICATE KEY UPDATE cantidad = cantidad + VALUES(cantidad);
CREATE TABLE conteos_vehiculares (
    id               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    camara_id        INT UNSIGNED NOT NULL,
    zona_id          INT UNSIGNED NOT NULL,
    tipo_vehiculo_id TINYINT UNSIGNED NOT NULL,
    intervalo_inicio DATETIME     NOT NULL,
    intervalo_fin    DATETIME     NOT NULL,
    cantidad         INT UNSIGNED NOT NULL DEFAULT 0,
    UNIQUE KEY uq_conteo_veh (camara_id, zona_id, tipo_vehiculo_id, intervalo_inicio),
    KEY idx_conteos_veh_tiempo (intervalo_inicio),
    CONSTRAINT fk_cveh_camara FOREIGN KEY (camara_id)        REFERENCES camaras(id),
    CONSTRAINT fk_cveh_zona   FOREIGN KEY (zona_id)          REFERENCES zonas_interes(id),
    CONSTRAINT fk_cveh_tipo   FOREIGN KEY (tipo_vehiculo_id) REFERENCES tipos_vehiculo(id),
    CONSTRAINT ck_cveh_fechas CHECK (intervalo_fin > intervalo_inicio)
) ENGINE=InnoDB;

-- Conteo estadístico de presencia de peatones (sin identificar personas)
CREATE TABLE conteos_peatonales (
    id               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    camara_id        INT UNSIGNED NOT NULL,
    zona_id          INT UNSIGNED NOT NULL,
    intervalo_inicio DATETIME     NOT NULL,
    intervalo_fin    DATETIME     NOT NULL,
    cantidad         INT UNSIGNED NOT NULL DEFAULT 0,
    UNIQUE KEY uq_conteo_peat (camara_id, zona_id, intervalo_inicio),
    KEY idx_conteos_peat_tiempo (intervalo_inicio),
    CONSTRAINT fk_cpeat_camara FOREIGN KEY (camara_id) REFERENCES camaras(id),
    CONSTRAINT fk_cpeat_zona   FOREIGN KEY (zona_id)   REFERENCES zonas_interes(id),
    CONSTRAINT ck_cpeat_fechas CHECK (intervalo_fin > intervalo_inicio)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- 5. UMBRALES Y ALERTAS (RF3)
-- ---------------------------------------------------------------------
CREATE TABLE umbrales_alerta (
    id                 INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    camara_id          INT UNSIGNED NOT NULL,
    zona_id            INT UNSIGNED NULL,           -- NULL = toda la cámara
    nombre             VARCHAR(80)  NOT NULL,
    ventana_minutos    SMALLINT UNSIGNED NOT NULL DEFAULT 5,
    max_vehiculos      INT UNSIGNED NOT NULL,       -- se dispara si se supera
    severidad          ENUM('baja', 'media', 'alta') NOT NULL DEFAULT 'media',
    activo             BOOLEAN      NOT NULL DEFAULT TRUE,
    CONSTRAINT fk_umbral_camara FOREIGN KEY (camara_id) REFERENCES camaras(id) ON DELETE CASCADE,
    CONSTRAINT fk_umbral_zona   FOREIGN KEY (zona_id)   REFERENCES zonas_interes(id) ON DELETE CASCADE,
    CONSTRAINT ck_umbral_ventana CHECK (ventana_minutos > 0),
    CONSTRAINT ck_umbral_max     CHECK (max_vehiculos > 0)
) ENGINE=InnoDB;

CREATE TABLE alertas (
    id                 BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    umbral_id          INT UNSIGNED NOT NULL,
    camara_id          INT UNSIGNED NOT NULL,
    generada_en        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    valor_observado    INT UNSIGNED NOT NULL,       -- vehículos contados en la ventana
    valor_umbral       INT UNSIGNED NOT NULL,       -- umbral vigente al momento de generarla
    severidad          ENUM('baja', 'media', 'alta') NOT NULL,
    estado             ENUM('activa', 'reconocida', 'resuelta') NOT NULL DEFAULT 'activa',
    reconocida_por     INT UNSIGNED NULL,
    reconocida_en      DATETIME     NULL,
    KEY idx_alertas_estado (estado, generada_en),
    CONSTRAINT fk_alerta_umbral  FOREIGN KEY (umbral_id)      REFERENCES umbrales_alerta(id),
    CONSTRAINT fk_alerta_camara  FOREIGN KEY (camara_id)      REFERENCES camaras(id),
    CONSTRAINT fk_alerta_usuario FOREIGN KEY (reconocida_por) REFERENCES usuarios(id)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- 6. VALIDACIÓN Y MÉTRICAS DEL SISTEMA (RNF1, RNF2, RNF3)
-- ---------------------------------------------------------------------
-- Comparación conteo manual vs. automático (método comparativo del documento)
CREATE TABLE validaciones_conteo (
    id                INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    camara_id         INT UNSIGNED NOT NULL,
    registrado_por    INT UNSIGNED NULL,
    periodo_inicio    DATETIME     NOT NULL,
    periodo_fin       DATETIME     NOT NULL,
    conteo_manual     INT UNSIGNED NOT NULL,
    conteo_automatico INT UNSIGNED NOT NULL,
    -- Precisión (%) = 100 * (1 - |auto - manual| / manual)
    precision_pct     DECIMAL(6,2) GENERATED ALWAYS AS (
                          CASE WHEN conteo_manual = 0 THEN NULL
                               ELSE ROUND(100 * (1 - ABS(CAST(conteo_automatico AS SIGNED)
                                                         - CAST(conteo_manual AS SIGNED))
                                                     / conteo_manual), 2)
                          END
                      ) STORED,
    observaciones     VARCHAR(300),
    CONSTRAINT fk_val_camara  FOREIGN KEY (camara_id)      REFERENCES camaras(id),
    CONSTRAINT fk_val_usuario FOREIGN KEY (registrado_por) REFERENCES usuarios(id),
    CONSTRAINT ck_val_fechas  CHECK (periodo_fin > periodo_inicio)
) ENGINE=InnoDB;

-- Rendimiento del sistema: latencia, FPS, disponibilidad
CREATE TABLE metricas_sistema (
    id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    camara_id     INT UNSIGNED NOT NULL,
    registrado_en DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    latencia_ms   INT UNSIGNED NULL,                -- captura -> dato disponible en tablero
    fps           DECIMAL(5,2) UNSIGNED NULL,
    en_linea      BOOLEAN      NOT NULL DEFAULT TRUE, -- para calcular disponibilidad
    KEY idx_metricas_tiempo (camara_id, registrado_en),
    CONSTRAINT fk_met_camara FOREIGN KEY (camara_id) REFERENCES camaras(id)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- 7. VISTAS PARA EL TABLERO
-- ---------------------------------------------------------------------
-- Vehículos por hora, cámara y tipo (RF4)
CREATE VIEW v_flujo_por_hora AS
SELECT  c.camara_id,
        DATE_FORMAT(c.intervalo_inicio, '%Y-%m-%d %H:00:00') AS hora,
        t.nombre                                             AS tipo_vehiculo,
        SUM(c.cantidad)                                      AS total
FROM    conteos_vehiculares c
JOIN    tipos_vehiculo t ON t.id = c.tipo_vehiculo_id
GROUP BY c.camara_id, DATE_FORMAT(c.intervalo_inicio, '%Y-%m-%d %H:00:00'), t.nombre;

-- Resumen de precisión global (RNF2: meta >= 90 %)
CREATE VIEW v_precision_global AS
SELECT  camara_id,
        COUNT(*)                     AS num_validaciones,
        ROUND(AVG(precision_pct), 2) AS precision_promedio_pct
FROM    validaciones_conteo
GROUP BY camara_id;

-- Disponibilidad (%) y latencia por cámara (RNF1: < 3000 ms, RNF3: >= 99 %)
CREATE VIEW v_disponibilidad AS
SELECT  camara_id,
        ROUND(100 * SUM(en_linea) / COUNT(*), 2) AS disponibilidad_pct,
        ROUND(AVG(latencia_ms))                  AS latencia_promedio_ms
FROM    metricas_sistema
GROUP BY camara_id;

-- ---------------------------------------------------------------------
-- 8. DATOS INICIALES
-- ---------------------------------------------------------------------
INSERT INTO roles (nombre, descripcion) VALUES
    ('administrador', 'Gestiona usuarios, cámaras, zonas y umbrales'),
    ('director',       'Consulta estadísticas, reportes y gestiona alertas'),
    ('secretaria',     'Consulta y exporta reportes'),
    ('regente',       'Supervisa el entorno y reconoce alertas');

-- Clases típicas de detección (ajustar a las que use el modelo)
INSERT INTO tipos_vehiculo (nombre) VALUES
    ('auto'), ('motocicleta'), ('minibus'), ('bus'), ('camion'), ('otro');

INSERT INTO camaras (nombre, ubicacion) VALUES
    ('CAM-01 Carretera a Viacha', 'Frente al colegio, carretera a Viacha esq. calle Naturaleza');
