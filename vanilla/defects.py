"""Detección de defectos superficiales por anomalía de color respecto a la propia vaina."""
from dataclasses import dataclass, field
from typing import List

import cv2
import numpy as np

from .config import Config


@dataclass
class DefectResult:
    mask: np.ndarray                 # bool: píxeles defectuosos
    delta_e: np.ndarray              # float32: mapa ΔE vs. color local esperado
    threshold: float                 # umbral de ΔE aplicado a esta vaina
    blobs: List[dict] = field(default_factory=list)  # una entrada por mancha
    # --- intermedios (solo para visualizar los pasos) ---
    candidates: np.ndarray = None    # bool: píxeles con ΔE > umbral, antes de filtrar
    glare: np.ndarray = None         # bool: manchas descartadas como reflejo de borde


def _masked_gauss(channel: np.ndarray, mask01: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussiano que ignora el exterior de la máscara (evita contaminar bordes)."""
    num = cv2.GaussianBlur(channel * mask01, (0, 0), sigma)
    den = cv2.GaussianBlur(mask01, (0, 0), sigma)
    return num / np.maximum(den, 1e-3)


def _profile_by_distance(ch, dbin, det_mask, max_bin):
    """Devuelve una imagen con el valor mediano del canal para el bin de distancia de cada píxel."""
    prof = np.zeros(max_bin + 1, np.float32)
    last = float(np.median(ch[det_mask])) if det_mask.any() else 0.0
    for d in range(max_bin + 1):
        sel = det_mask & (dbin == d)
        if sel.sum() >= 50:
            last = float(np.median(ch[sel]))
        prof[d] = last
    return prof[dbin]


def detect_defects(lab: np.ndarray, pod_mask: np.ndarray, analysis_mask: np.ndarray,
                   cfg: Config) -> DefectResult:
    # Zona evaluada: análisis sin la franja de borde (píxeles mezclados con el fondo)
    k = 2 * cfg.edge_px + 1
    inner = cv2.erode(pod_mask.astype(np.uint8), np.ones((k, k), np.uint8)).astype(bool)
    det_mask = analysis_mask & inner
    m01 = det_mask.astype(np.float32)

    # Perfil transversal esperado: color mediano de la vaina según la distancia al borde.
    # Elimina el degradado de sombreado del flanco (que no es un defecto).
    dist = cv2.distanceTransform(pod_mask.astype(np.uint8), cv2.DIST_L2, 5)
    dbin = np.minimum(np.round(dist).astype(np.int32), cfg.profile_max_dist)

    resid_sq = np.zeros(det_mask.shape, np.float32)
    resid = []
    for c in range(3):
        ch = lab[..., c].astype(np.float32)
        ch = ch - _profile_by_distance(ch, dbin, det_mask, cfg.profile_max_dist)
        smooth = _masked_gauss(ch, m01, cfg.texture_sigma)     # sin arrugas finas
        base = _masked_gauss(ch, m01, cfg.baseline_sigma)      # color local esperado
        r = smooth - base
        resid.append(r)
        resid_sq += r * r
    de = np.sqrt(resid_sq)

    vals = de[det_mask]
    if vals.size == 0:
        z = np.zeros_like(det_mask)
        return DefectResult(z, de, float("nan"), [], z.copy(), z.copy())
    med = float(np.median(vals))
    mad = float(np.median(np.abs(vals - med)))
    thr = max(cfg.delta_e_floor, med + cfg.mad_k * 1.4826 * mad)

    cand = ((de > thr) & det_mask).astype(np.uint8)
    raw_cand = cand.astype(bool)
    cand = cv2.morphologyEx(cand, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    cand = cv2.morphologyEx(cand, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    cand &= det_mask.astype(np.uint8)

    n, lbl, st, cen = cv2.connectedComponentsWithStats(cand, connectivity=8)
    out = np.zeros_like(det_mask)
    glare = np.zeros_like(det_mask)
    blobs = []
    for i in range(1, n):
        area = int(st[i, cv2.CC_STAT_AREA])
        if area < cfg.min_blob_px:
            continue
        sel = lbl == i
        # Reflejo de borde: mancha alargada, pegada al borde de la vaina (cilindro con luz lateral)
        ys_, xs_ = np.where(sel)
        (_, _), (rw, rh), _ = cv2.minAreaRect(np.column_stack([xs_, ys_]).astype(np.float32))
        elong = max(rw, rh) / max(min(rw, rh), 1.0)
        if np.median(dist[sel]) <= cfg.glare_edge_dist and elong >= cfg.glare_elongation:
            glare |= sel
            continue
        out |= sel
        dL, dA, dB = (float(r[sel].mean()) for r in resid)
        if abs(dL) >= max(abs(dA), abs(dB)):
            tipo = "claro" if dL > 0 else "oscuro"
        else:
            tipo = "cromatico"
        blobs.append({
            "area_px": area,
            "cx": float(cen[i][0]), "cy": float(cen[i][1]),
            "dL": dL, "da": dA, "db": dB,
            "tipo": tipo,
        })
    return DefectResult(out, de, thr, blobs, raw_cand, glare)
