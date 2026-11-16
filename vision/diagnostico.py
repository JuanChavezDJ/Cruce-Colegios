"""Diagnóstico del módulo de visión: revisa paso a paso por qué no se detectan vehículos.

  python -m vision.diagnostico --fuente http://192.168.0.14:8080/video
  python -m vision.diagnostico --fuente mi_video.mp4 --guardar prueba.jpg

Ejecutar desde la carpeta raíz del proyecto, con el entorno virtual activado.
"""
import argparse
import os
import sys

CLASES = {2: "auto", 3: "motocicleta", 5: "bus", 7: "camion"}


def paso(ok, texto):
    print(("  [OK]    " if ok else "  [FALLA] ") + texto)
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fuente", default="http://192.168.0.14:8080/video", help="URL de la cámara o archivo de video")
    ap.add_argument("--modelo", default="yolov8n.pt")
    ap.add_argument("--conf", type=float, default=0.25, help="Confianza mínima (más baja = detecta más)")
    ap.add_argument("--guardar", help="Guardar una imagen con las detecciones (solo para revisar)")
    a = ap.parse_args()

    print("1) Paquetes")
    try:
        import cv2
        paso(True, f"opencv {cv2.__version__}")
    except ImportError:
        paso(False, "OpenCV no está instalado  ->  pip install opencv-python")
        return sys.exit(1)
    try:
        import ultralytics
        paso(True, f"ultralytics (YOLO) {ultralytics.__version__}")
    except ImportError:
        paso(False, "ultralytics (YOLO) no está instalado  ->  pip install ultralytics")
        return sys.exit(1)

    print("2) Modelo")
    if not paso(os.path.exists(a.modelo), f"archivo {a.modelo} {'encontrado' if os.path.exists(a.modelo) else 'NO está en esta carpeta (ejecuta desde la raíz del proyecto)'}"):
        print("     Si no existe, ultralytics intentará descargarlo (requiere internet).")
    from ultralytics import YOLO
    model = YOLO(a.modelo)
    paso(True, "modelo cargado")

    print("3) Cámara / video")
    cap = cv2.VideoCapture(a.fuente)
    if not paso(cap.isOpened(), f"abrir {a.fuente}"):
        print("     Revisa: celular y PC en la misma WiFi, IP Webcam con el servidor iniciado, y la URL (termina en /video).")
        return sys.exit(1)
    ok, frame = cap.read()
    cap.release()
    if not paso(ok and frame is not None, "leer un fotograma"):
        return sys.exit(1)
    alto, ancho = frame.shape[:2]
    print(f"     resolución recibida: {ancho}x{alto}")

    print("4) Detección sobre ese fotograma")
    r = model(frame, conf=a.conf, verbose=False)[0]
    todas = [model.names[int(c)] for c in r.boxes.cls.tolist()] if r.boxes is not None else []
    vehiculos = [CLASES[int(c)] for c in r.boxes.cls.tolist() if int(c) in CLASES] if r.boxes is not None else []
    print(f"     objetos detectados (cualquier clase): {todas or 'ninguno'}")
    paso(bool(vehiculos), f"vehículos que cuenta el sistema: {vehiculos or 'ninguno en este fotograma'}")
    if a.guardar:
        cv2.imwrite(a.guardar, r.plot())
        print(f"     imagen guardada en {a.guardar}")

    print("\nSi aquí detecta vehículos pero el dashboard muestra 0, revisa:")
    print("  - El contador debe estar corriendo con --enviar:  python -m vision.contador --enviar --sin-ventana")
    print("  - El sistema cuenta cuando el vehículo CRUZA la línea horizontal amarilla (--linea 0.5 = mitad de la imagen).")
    print("    Si los autos pasan de lado a lado, nunca la cruzan; apunta la cámara para que avancen hacia/desde ella.")
    print("  - El servidor web debe estar encendido y --camara/--zona deben existir en el sistema.")


if __name__ == "__main__":
    main()
