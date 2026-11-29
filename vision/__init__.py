import os

# Fuentes que abre OpenCV (p. ej. RTSP): TCP estable y sin búfer de entrada para minimizar el retraso.
# Debe definirse antes de importar cv2.
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|fflags;nobuffer|flags;low_delay")
