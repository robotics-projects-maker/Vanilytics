"""Lectura/escritura de imágenes robusta a rutas con tildes/ñ (cv2.imread/imwrite fallan en Windows)."""
import cv2
import numpy as np


def imread(path, flags=cv2.IMREAD_COLOR):
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError:
        return None
    return cv2.imdecode(data, flags) if data.size else None


def imwrite(path, img, params=None):
    ext = str(path).rsplit(".", 1)[-1]
    ok, enc = cv2.imencode("." + ext, img, params or [])
    if ok:
        enc.tofile(str(path))
    return bool(ok)
