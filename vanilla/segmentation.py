"""Segmentación de la vaina y exclusión de elementos ajenos (cinta, pedúnculo)."""
from dataclasses import dataclass

import cv2
import numpy as np
from scipy import ndimage as ndi

from .config import Config


@dataclass
class SegResult:
    lab: np.ndarray            # imagen CIELAB float32 (L 0-100, a/b con signo)
    pod_mask: np.ndarray       # bool: vaina completa (sin cinta, con lesiones pálidas rellenas)
    tape_zone: np.ndarray      # bool: zona excluida por cinta
    foreign_zone: np.ndarray   # bool: zona excluida por pedúnculo/restos
    analysis_mask: np.ndarray  # bool: pod_mask - exclusiones (base de cálculo del %)
    bridged_mask: np.ndarray   # bool: pod_mask + puente bajo la cinta (para longitud)
    # --- intermedios (solo para visualizar los pasos) ---
    otsu_threshold: float = 0.0          # umbral de Otsu expresado en L* (0-100)
    L_smooth: np.ndarray = None          # L* suavizado (entrada de Otsu)
    otsu_mask: np.ndarray = None         # bool: máscara tras Otsu + apertura
    pieces: np.ndarray = None            # int: etiqueta de cada fragmento conservado
    holes_filled: np.ndarray = None      # bool: huecos pequeños rellenados (lesiones pálidas)


def to_lab(img_bgr: np.ndarray) -> np.ndarray:
    """BGR uint8 -> CIELAB float32 (sRGB, D65). Sin ecualizar: el color no se altera."""
    rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)


def _ellipse(size: int) -> np.ndarray:
    size = int(size) | 1
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


class OtsuSegmenter:
    """Segmentador clásico (Otsu sobre L*). Se puede reemplazar por YOLO manteniendo
    la misma interfaz: segment(img_bgr) -> SegResult."""

    def __init__(self, cfg: Config):
        self.cfg = cfg

    def segment(self, img_bgr: np.ndarray) -> SegResult:
        cfg = self.cfg
        lab = to_lab(img_bgr)
        L, a, b = lab[..., 0], lab[..., 1], lab[..., 2]

        # --- 1. Umbral de Otsu sobre L* (la vaina es más oscura que el fondo) ---
        Lb = cv2.GaussianBlur(L, (cfg.blur_ksize, cfg.blur_ksize), 0)
        L8 = np.clip(Lb * 2.55, 0, 255).astype(np.uint8)
        thr8, m = cv2.threshold(L8, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        otsu_mask = m > 0

        n, cc, stats, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
        if n <= 1:
            raise ValueError("No se detectó ninguna región oscura (vaina).")
        areas = stats[1:, cv2.CC_STAT_AREA]
        main_id = 1 + int(np.argmax(areas))

        # --- 2. Conservar fragmentos cercanos a la vaina principal (separados por la cinta) ---
        dist_to_main = cv2.distanceTransform(
            (cc != main_id).astype(np.uint8), cv2.DIST_L2, 5
        )
        pieces = np.zeros(cc.shape, np.int32)   # etiqueta por fragmento conservado
        next_id = 1
        for cid in range(1, n):
            if stats[cid, cv2.CC_STAT_AREA] < cfg.min_piece_area:
                continue
            comp = cc == cid
            if cid == main_id or dist_to_main[comp].min() <= cfg.link_distance:
                pieces[comp] = next_id
                next_id += 1
        pod = pieces > 0

        # --- 3. Rellenar huecos internos pequeños (lesiones pálidas rodeadas de vaina) ---
        filled = ndi.binary_fill_holes(pod)
        holes = filled & ~pod
        hl, hn = ndi.label(holes)
        holes_filled = np.zeros_like(pod)
        tape_holes = np.zeros_like(pod)       # huecos medianos = etiqueta/cinta rodeada por vaina
        if hn:
            sizes = ndi.sum(holes, hl, range(1, hn + 1))
            for i, sz in enumerate(sizes, start=1):
                if sz <= cfg.hole_max_area:
                    pod |= hl == i            # lesión pálida rodeada de vaina: cuenta como vaina
                    holes_filled |= hl == i
                elif sz <= cfg.tape_hole_max_area:
                    tape_holes |= hl == i     # (los huecos mayores son bucles de la vaina)

        # --- 4. Cinta: puentes entre fragmentos distintos de la vaina ---
        closed = cv2.morphologyEx(
            pod.astype(np.uint8), cv2.MORPH_CLOSE, _ellipse(cfg.tape_close_ksize)
        ).astype(bool)
        bridge = closed & ~pod
        bl, bn = ndi.label(bridge, structure=np.ones((3, 3)))
        tape_core = np.zeros_like(pod)
        open_k = _ellipse(cfg.tape_open_ksize)
        for i in range(1, bn + 1):
            comp = bl == i
            if comp.sum() > cfg.tape_max_area:       # relleno de un bucle/concavidad, no cinta
                continue
            # La cinta es un puente "grueso"; las cuñas delgadas (concavidades) se descartan
            comp = cv2.morphologyEx(comp.astype(np.uint8), cv2.MORPH_OPEN, open_k).astype(bool)
            if not comp.any():
                continue
            touch = cv2.dilate(comp.astype(np.uint8), np.ones((17, 17), np.uint8)).astype(bool)  # la apertura redondea los extremos
            ids = np.unique(pieces[touch & (pieces > 0)])
            if len(ids) < 2:
                continue
            # Las bandas grises de la cinta son fragmentos pequeños: el puente se limita a la
            # caja que forman (evita que la cinta "invada" un bucle de la vaina cercano)
            small = [i for i in ids if (pieces == i).sum() < cfg.tape_band_max_area]
            if len(small) >= 2:
                ys_, xs_ = np.where(np.isin(pieces, small))
                box = np.zeros_like(comp)
                e = cfg.tape_box_pad
                box[max(ys_.min() - e, 0):ys_.max() + e, max(xs_.min() - e, 0):xs_.max() + e] = True
                comp = comp & box
            tape_core |= comp
        tape_core |= tape_holes
        if tape_core.any():
            tape_zone = cv2.dilate(
                tape_core.astype(np.uint8), _ellipse(2 * cfg.tape_margin_px + 1)
            ).astype(bool)
        else:
            tape_zone = np.zeros_like(pod)

        # --- 5. Pedúnculo / restos: pixeles claros y cromáticos junto a la vaina ---
        Ls = cv2.GaussianBlur(L, (0, 0), 3)
        chroma = np.hypot(cv2.GaussianBlur(a, (0, 0), 3), cv2.GaussianBlur(b, (0, 0), 3))
        near = cv2.dilate(
            pod.astype(np.uint8), _ellipse(2 * cfg.foreign_search_px + 1)
        ).astype(bool)
        # (la piel de la vaina es oscura y poco cromática; el pedúnculo seco es claro y anaranjado;
        #  puede quedar dentro de la máscara de Otsu, por eso no se exige estar fuera de ella)
        foreign_raw = near & (chroma > cfg.foreign_chroma_min) & (Ls > cfg.foreign_l_min)
        foreign_raw = cv2.morphologyEx(
            foreign_raw.astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)
        )
        fn, fl, fst, _ = cv2.connectedComponentsWithStats(foreign_raw, connectivity=8)
        foreign = np.zeros_like(pod)
        for i in range(1, fn):
            if fst[i, cv2.CC_STAT_AREA] < cfg.foreign_min_area:
                continue
            if fst[i, cv2.CC_STAT_AREA] > cfg.foreign_max_pod_frac * pod.sum():
                continue        # vaina verde (clara y cromática): la zona es el cuerpo de la vaina, no un resto
            comp = fl == i
            # El pedúnculo sobresale de la vaina (su contorno limita con el fondo); una lesión
            # anaranjada queda rodeada de piel. Solo lo primero se excluye como "resto ajeno".
            ring = cv2.dilate(comp.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool) & ~comp
            frac_bg = float((~pod)[ring].mean()) if ring.any() else 0.0
            if frac_bg >= cfg.foreign_bg_frac:
                foreign |= comp
        if foreign.any():
            foreign_zone = cv2.dilate(
                foreign.astype(np.uint8), _ellipse(2 * cfg.foreign_margin_px + 1)
            ).astype(bool)
        else:
            foreign_zone = np.zeros_like(pod)

        analysis = pod & ~tape_zone & ~foreign_zone
        return SegResult(
            lab=lab,
            pod_mask=pod,
            tape_zone=tape_zone,
            foreign_zone=foreign_zone,
            analysis_mask=analysis,
            bridged_mask=pod | tape_core,
            otsu_threshold=float(thr8) / 2.55,
            L_smooth=Lb,
            otsu_mask=otsu_mask,
            pieces=pieces,
            holes_filled=holes_filled,
        )
