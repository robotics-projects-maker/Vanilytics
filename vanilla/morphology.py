"""Medidas morfológicas básicas (informativas; no intervienen en el grado)."""
import numpy as np
from skimage.morphology import skeletonize


def length_and_width(bridged_mask: np.ndarray, pod_area_px: int) -> dict:
    """Longitud aproximada (px) = píxeles del esqueleto de la vaina (incluye el tramo bajo
    la cinta); ancho medio = área / longitud."""
    skel = skeletonize(bridged_mask)
    length = int(skel.sum())
    width = float(pod_area_px / length) if length else float("nan")
    return {"longitud_px": length, "ancho_medio_px": width}
