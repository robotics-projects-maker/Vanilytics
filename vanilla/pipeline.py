"""Pipeline por imagen: segmentación -> defectos -> % de daño de esa cara.

El grado A/B/C no se asigna aquí: se asigna por vaina (frontal + posterior), ver pairing.py."""
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .config import Config
from .fileio import imread
from .defects import DefectResult, detect_defects
from .naming import VISTA, split_name
from .geometry import Geometry, measure
from .segmentation import OtsuSegmenter, SegResult

IMG_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}


@dataclass
class Analysis:
    name: str
    img_bgr: np.ndarray
    seg: SegResult
    defects: DefectResult
    metrics: dict
    geometry: Geometry = None


CM_KEYS = {"longitud_px": "longitud_cm", "longitud_arco_px": "longitud_arco_cm", "ancho_1_px": "ancho_1_cm", "ancho_2_px": "ancho_2_cm",
           "ancho_3_px": "ancho_3_cm", "ancho_medio_px": "ancho_medio_cm"}


def to_cm(geo_metrics: dict, width: int, height: int, cfg: Config) -> dict:
    """Longitud y anchos en cm con la escala que corresponde a la resolución de la imagen (en cualquier
    orientación). Si no hay escala para esa resolución quedan en NaN en vez de dar un número falso.
    ``escala_estimada`` = 1 cuando la escala es aproximada (sin calibrar con regla)."""
    nan = float("nan")
    sc = next((s for s in cfg.scales if sorted((s[0], s[1])) == sorted((width, height))
               and (s[2] is None or s[2] == cfg.camera_height_cm)), None)
    out = {"escala_px_cm": sc[3] if sc else nan, "escala_estimada": (1 if sc[4] else 0) if sc else ""}
    for k, k_cm in CM_KEYS.items():
        v = geo_metrics.get(k, nan)
        ok = sc is not None and isinstance(v, (int, float)) and v == v
        out[k_cm] = round(v / sc[3], 2) if ok else nan
    return out


def list_images(path: Path):
    path = Path(path)
    if path.is_file():
        return [path]
    return sorted(
        (p for p in path.iterdir() if p.suffix.lower() in IMG_EXT),
        key=lambda p: (int("".join(ch for ch in p.stem if ch.isdigit()) or 0), p.stem),
    )


def analyze_image(path, cfg: Config = None, segmenter=None) -> Analysis:
    cfg = cfg or Config()
    segmenter = segmenter or OtsuSegmenter(cfg)

    path = Path(path)
    img = imread(str(path))
    if img is None:
        raise ValueError(f"No se pudo cargar la imagen: {path}")

    seg = segmenter.segment(img)
    de = detect_defects(seg.lab, seg.pod_mask, seg.analysis_mask, cfg)

    area_pod = int(seg.pod_mask.sum())
    area_eval = int(seg.analysis_mask.sum())          # denominador: vaina sin cinta ni pedúnculo
    area_def = int((de.mask & seg.analysis_mask).sum())
    pct = 100.0 * area_def / area_eval if area_eval else 0.0

    code, face = split_name(path.stem)
    metrics = {
        "imagen": path.name,
        "codigo": code,
        "vista": VISTA.get(face, ""),
        "area_vaina_px": area_pod,
        "area_evaluada_px": area_eval,
        "area_excluida_px": area_pod - area_eval,
        "resto_excluido": bool(seg.foreign_zone.any()),
        "area_defectuosa_px": area_def,
        "pct_dano": round(pct, 3),
        "n_defectos": len(de.blobs),
        "defecto_mayor_px": max((b["area_px"] for b in de.blobs), default=0),
        "umbral_dE": round(de.threshold, 2) if de.threshold == de.threshold else None,
    }
    geo = measure(seg.bridged_mask, seg.tape_zone, foreign_zone=seg.foreign_zone,
                  foreign_margin=cfg.foreign_margin_px)                  # informativo: no afecta el grado
    metrics.update(geo.metrics)
    metrics.update(to_cm(geo.metrics, img.shape[1], img.shape[0], cfg))
    return Analysis(path.stem, img, seg, de, metrics, geo)
