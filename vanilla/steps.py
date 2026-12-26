"""Figura con las etapas de transformación que atraviesa una imagen.

    steps_figure(an, modo="completo")      # 10 etapas
    steps_figure(an, modo="simplificado")  # 5 etapas
"""
import cv2
import numpy as np
from matplotlib.figure import Figure

import textwrap

from .visualization import render_overlay


def _box(seg, pad=20):
    region = seg.pod_mask | seg.tape_zone | seg.foreign_zone
    ys, xs = np.where(region)
    h, w = region.shape
    return (max(ys.min() - pad, 0), min(ys.max() + pad, h),
            max(xs.min() - pad, 0), min(xs.max() + pad, w))


def _dim(rgb, k=0.45):
    """Imagen atenuada para resaltar máscaras encima."""
    return (rgb.astype(np.float32) * k + 255 * (1 - k) * 0.6).clip(0, 255).astype(np.uint8)


def _panels(an):
    """Devuelve un dict {clave: (titulo, imagen RGB recortada)} con todas las etapas."""
    seg, de, m = an.seg, an.defects, an.metrics
    y0, y1, x0, x1 = _box(seg)
    sl = (slice(y0, y1), slice(x0, x1))
    rgb = cv2.cvtColor(an.img_bgr, cv2.COLOR_BGR2RGB)[sl]
    base = _dim(rgb)
    pod, ana = seg.pod_mask[sl], seg.analysis_mask[sl]
    out = {}

    out["original"] = ("Original", rgb)

    Ls = np.clip(seg.L_smooth[sl] * 2.55, 0, 255).astype(np.uint8)
    out["L"] = ("Canal L* (suavizado)", cv2.cvtColor(Ls, cv2.COLOR_GRAY2RGB))

    ot = np.full(rgb.shape, 255, np.uint8)
    ot[seg.otsu_mask[sl]] = (0, 0, 0)
    out["otsu"] = (f"Umbral de Otsu (L* = {seg.otsu_threshold:.1f})", ot)

    pc = np.full(rgb.shape, 255, np.uint8)
    pc[(seg.otsu_mask & (seg.pieces == 0))[sl]] = (190, 190, 190)       # descartado (ruido)
    palette = [(31, 119, 180), (255, 127, 14), (44, 160, 44), (214, 39, 40), (148, 103, 189),
               (140, 86, 75)]
    for i in np.unique(seg.pieces[sl]):
        if i > 0:
            pc[seg.pieces[sl] == i] = palette[(i - 1) % len(palette)]
    out["fragmentos"] = ("Fragmentos (gris = descartado)", pc)

    fm = np.full(rgb.shape, 255, np.uint8)
    fm[pod] = (40, 40, 40)
    fm[seg.holes_filled[sl]] = (0, 200, 220)
    out["mascara"] = ("Máscara de la vaina (cian = huecos rellenados)", fm)

    ex = base.copy()
    ex[ana] = (80, 190, 90)
    ex[(seg.tape_zone | seg.foreign_zone)[sl] & ~ana] = (70, 130, 230)   # cinta y pedúnculo
    pct_excl = 100 * m["area_excluida_px"] / max(m["area_vaina_px"], 1)
    out["area"] = (f"Área evaluada (verde) · excluido (azul) {pct_excl:.0f} %", ex)

    d = de.delta_e[sl].copy()
    vmax = max(2.0 * de.threshold, 1.0) if de.threshold == de.threshold else 1.0
    hm = (np.clip(d / vmax, 0, 1) * 255).astype(np.uint8)
    hm = cv2.cvtColor(cv2.applyColorMap(hm, cv2.COLORMAP_INFERNO), cv2.COLOR_BGR2RGB)
    hm[~pod] = 255
    out["de"] = (f"Mapa ΔE (umbral = {de.threshold:.1f})", hm)

    cd = base.copy()
    cd[de.candidates[sl]] = (230, 30, 30)
    out["candidatos"] = (f"Candidatos ΔE > umbral ({int(de.candidates.sum())} px)", cd)

    fd = base.copy()
    fd[de.glare[sl]] = (255, 150, 0)
    fd[de.mask[sl]] = (230, 30, 30)
    out["defectos"] = (f"Defectos finales: {m['n_defectos']} (naranja = reflejo)", fd)

    res = cv2.cvtColor(render_overlay(an), cv2.COLOR_BGR2RGB)[sl]
    out["resultado"] = (f"Resultado: daño {m['pct_dano']:.2f} %", res)

    # versión simplificada de las etapas 3 y 9: se muestran con otro rótulo
    out["otsu_s"] = (f"Máscara de Otsu (umbral L* = {seg.otsu_threshold:.1f})", ot)
    out["defectos_s"] = (f"Defectos y resultado: {m['pct_dano']:.2f} %",
                         out["resultado"][1])
    return out


ORDEN = {
    "completo": ["original", "L", "otsu", "fragmentos", "mascara",
                 "area", "de", "candidatos", "defectos", "resultado"],
    "simplificado": ["original", "otsu_s", "area", "de", "defectos_s"],
}


def stage_images(an, modo: str = "simplificado", max_side: int = 900):
    """Etapas de un análisis como lista [(título, imagen RGB)], ya reducidas a max_side
    (para mostrarlas en la interfaz con texto propio y disposición adaptable)."""
    panels = _panels(an)
    out = []
    for k in ORDEN[modo]:
        title, img = panels[k]
        s = max_side / max(img.shape[:2])
        if s < 1:
            img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        out.append((title, np.ascontiguousarray(img)))
    return out


def steps_figure(an, modo: str = "completo", panel_h: float = 5.2, labels=None) -> Figure:
    """an: un Analysis o una lista (p. ej. [frontal, posterior]); cada uno ocupa sus propias filas.
    labels: rótulos opcionales por análisis (p. ej. 'Vista Frontal')."""
    ans = an if isinstance(an, (list, tuple)) else [an]
    labels = labels or [None] * len(ans)
    keys = ORDEN[modo]
    ncols = 5
    per = int(np.ceil(len(keys) / ncols))
    h, w = _panels(ans[0])["original"][1].shape[:2]
    pw = max(2.4, panel_h * w / h)
    fig = Figure(figsize=(ncols * pw + 0.4, len(ans) * per * (panel_h + 0.5) + 0.7))
    for a_i, (a, lab) in enumerate(zip(ans, labels)):
        panels = _panels(a)
        for i, k in enumerate(keys):
            ax = fig.add_subplot(len(ans) * per, ncols, a_i * per * ncols + i + 1)
            title, img = panels[k]
            ax.imshow(img)
            t = f"{i + 1}. " + "\n".join(textwrap.wrap(title, max(16, int(pw * 8))))
            if i == 0 and lab:
                t = f"{lab} ({a.name})\n" + t
            ax.set_title(t, fontsize=11, loc="left", wrap=False)
            ax.axis("off")
    n = '10' if modo == 'completo' else '5'
    if len(ans) == 1:
        title = f"{ans[0].name}: etapas del análisis ({n} pasos) · daño {ans[0].metrics['pct_dano']:.2f} %"
    else:
        title = f"Etapas del análisis ({n} pasos) por vista"
    fig.suptitle(title, fontsize=14)
    fig.tight_layout(rect=(0, 0, 1, 0.97), w_pad=1.5, h_pad=2.5)
    return fig
