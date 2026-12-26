"""Imágenes anotadas, histograma y hoja de ejemplos."""
import cv2
import numpy as np

from .geometry import draw as draw_geometry

EXCLUDED_BGR = (255, 120, 0)         # azul (BGR): zonas excluidas del cálculo
EXCLUDED_BGR_ON_POD = (200, 100, 0)
GRADE_COLOR = {"A": (60, 180, 60), "B": (0, 165, 255), "C": (40, 40, 220)}  # BGR


def _render(an, geometry: bool = False):
    """Imagen completa (BGR) con zonas excluidas, cinta y pedúnculo (azul), defectos (rojo) y contorno de la
    vaina (verde). Con ``geometry`` se amplía con un borde (para la cota ℓ) y se dibuja la geometría.
    Devuelve (imagen, desplazamiento (x, y), rectángulo de la geometría o None)."""
    img = an.img_bgr.copy()
    seg, de = an.seg, an.defects
    over = img.copy()
    excluded = seg.tape_zone | seg.foreign_zone          # cinta y pedúnculo: un solo color
    over[excluded & ~seg.pod_mask] = EXCLUDED_BGR
    over[excluded & seg.pod_mask] = EXCLUDED_BGR_ON_POD
    img = cv2.addWeighted(over, 0.45, img, 0.55, 0)
    img[de.mask] = (0, 0, 255)
    cnts, _ = cv2.findContours(seg.pod_mask.astype(np.uint8), cv2.RETR_EXTERNAL,
                               cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(img, cnts, -1, (0, 200, 0), 1)
    if not geometry or getattr(an, "geometry", None) is None or an.geometry.axis is None:
        return img, (0, 0), None
    pad = int(0.25 * max(img.shape[:2]))
    img = cv2.copyMakeBorder(img, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
    rect = draw_geometry(img, an.geometry, offset=(pad, pad))
    return img, (pad, pad), rect


def render_overlay(an, geometry: bool = False) -> np.ndarray:
    """Imagen completa anotada, sin recortar ni banner (ver ``_render``)."""
    return _render(an, geometry)[0]


def _crop(an, max_side, geometry=False):
    img, (ox, oy), rect = _render(an, geometry)
    seg = an.seg
    region = seg.pod_mask | seg.tape_zone | seg.foreign_zone
    ys, xs = np.where(region)
    pad = 20
    x0, x1, y0, y1 = xs.min() + ox, xs.max() + ox, ys.min() + oy, ys.max() + oy
    if rect is not None:
        x0, y0, x1, y1 = min(x0, rect[0]), min(y0, rect[1]), max(x1, rect[2]), max(y1, rect[3])
    y0, y1 = max(int(y0) - pad, 0), min(int(y1) + pad, img.shape[0])
    x0, x1 = max(int(x0) - pad, 0), min(int(x1) + pad, img.shape[1])
    crop = img[y0:y1, x0:x1]
    if max_side:
        s = max_side / max(crop.shape[:2])
        if s < 1:
            crop = cv2.resize(crop, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    return crop


def geometry_view(an, max_side: int = None) -> np.ndarray:
    """Recorte SIN texto de la interfaz con la geometría dibujada (ℓ, w y c, ver geometry.draw).
    Sin ``max_side`` conserva la escala original: así dos caras de una vaina se pueden mostrar a la misma
    escala (ver ``equalize_scale``)."""
    return _crop(an, max_side, geometry=True)


def equalize_scale(crops, max_side: int = 900):
    """Lleva varias imágenes a UNA misma escala (la que hace caber la mayor en ``max_side``) y las deja
    en un mismo lienzo, con el fondo de su borde, para que se vean con el mismo tamaño real."""
    crops = [c for c in crops if c is not None]
    s = min(1.0, max_side / max(max(c.shape[:2]) for c in crops))
    out = [cv2.resize(c, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else c for c in crops]
    H, W = max(c.shape[0] for c in out), max(c.shape[1] for c in out)
    res = []
    for c in out:
        ring = np.concatenate([c[:4].reshape(-1, 3), c[-4:].reshape(-1, 3), c[:, :4].reshape(-1, 3), c[:, -4:].reshape(-1, 3)])
        bg = np.median(ring, axis=0).astype(np.uint8)
        canvas = np.empty((H, W, 3), np.uint8)
        canvas[:] = bg
        y, x = (H - c.shape[0]) // 2, (W - c.shape[1]) // 2
        canvas[y:y + c.shape[0], x:x + c.shape[1]] = c
        res.append(canvas)
    return res


def view_crop(an, max_side: int = 900) -> np.ndarray:
    """Recorte anotado SIN texto (para que la interfaz ponga el texto nítido con sus propias etiquetas)."""
    return _crop(an, max_side)


def _stack(banner, body):
    w = max(body.shape[1], banner.shape[1])
    canvas = np.full((banner.shape[0] + body.shape[0], w, 3), 255, np.uint8)
    canvas[:banner.shape[0], :banner.shape[1]] = banner
    x = (w - body.shape[1]) // 2                      # la imagen se centra bajo el texto
    canvas[banner.shape[0]:, x:x + body.shape[1]] = body
    return canvas


def annotate(an, max_side: int = 900, label: str = None) -> np.ndarray:
    """Recorte de UNA cara con contorno verde, zonas excluidas (azul), defectos (rojo) y banner con
    % de daño y n.º de defectos de esa cara (el grado solo se muestra en la vista combinada)."""
    m = an.metrics
    crop = _crop(an, max_side)
    lines = ([(label, (30, 30, 30))] if label else []) + [
        (an.name, (30, 30, 30)),
        (f"Daño {m['pct_dano']:.2f} %", (30, 30, 30)),
        (f"{m['n_defectos']} defectos", (30, 30, 30)),
    ]
    return _stack(_banner(lines, min_width=crop.shape[1]), crop)


def annotate_pod(pod, max_h: int = 760) -> np.ndarray:
    """Toma combinada de una vaina: código y grado arriba, y debajo 'Vista Frontal' y
    'Vista Posterior' lado a lado, cada una con su propio % de daño y n.º de defectos."""
    panels = []
    for label, an in pod.faces:
        crop = _crop(an, max_side=10 ** 6)
        s = max_h / crop.shape[0]
        crop = cv2.resize(crop, None, fx=s, fy=s,
                          interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
        m = an.metrics
        lines = [(label, (30, 30, 30)), (an.name, (90, 90, 90)),
                 (f"Daño {m['pct_dano']:.2f} %", (30, 30, 30)),
                 (f"{m['n_defectos']} defectos", (30, 30, 30))]
        panels.append(_stack(_banner(lines, min_width=crop.shape[1], size=18), crop))
    h = max(p.shape[0] for p in panels)
    gap = np.full((h, 12, 3), 255, np.uint8)
    cols = []
    for i, pn in enumerate(panels):
        if pn.shape[0] < h:
            pn = np.pad(pn, ((0, h - pn.shape[0]), (0, 0), (0, 0)), constant_values=255)
        cols += ([gap] if i else []) + [pn]
    body = np.hstack(cols)

    m = pod.metrics
    grade_rgb = GRADE_COLOR[m["grado"]][::-1]
    lines = [
        (f"Vaina {pod.code}   |   Grado {m['grado']}", grade_rgb),
        (f"Combinado: daño {m['pct_dano_combinado']:.2f} %   |   {m['n_defectos_total']} defectos", (30, 30, 30)),
    ]
    if m["nota_grado"]:
        lines.append((m["nota_grado"], (120, 120, 120)))
    return _stack(_banner(lines, min_width=body.shape[1], size=22), body)


def _banner(lines, min_width, size=19, margin=8):
    """Imagen BGR con varias líneas de texto (PIL + DejaVu: admite ñ y tildes)."""
    from PIL import Image, ImageDraw, ImageFont
    import matplotlib.font_manager as fm

    font = ImageFont.truetype(fm.findfont("DejaVu Sans", fallback_to_default=True), size)
    dummy = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    text_w = max(int(dummy.textlength(t, font=font)) for t, _ in lines)
    w = max(min_width, text_w + 2 * margin)
    line_h = size + 8
    img = Image.new("RGB", (w, line_h * len(lines) + 8), (255, 255, 255))
    d = ImageDraw.Draw(img)
    for i, (t, color) in enumerate(lines):
        tw = int(d.textlength(t, font=font))
        d.text((max(margin, (w - tw) // 2), 4 + i * line_h), t, font=font, fill=color)
    return cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)


def examples_sheet(items, tile_h: int = 520) -> np.ndarray:
    """items: lista de imágenes anotadas (ya con banner). Las alinea en una fila."""
    tiles = []
    for im in items:
        s = tile_h / im.shape[0]
        tiles.append(cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA))
    return np.hstack(tiles)


def _draw_hist(ax, pcts, cuts):
    ax.hist(pcts, bins=30, color="#4c78a8")
    for c in cuts:
        ax.axvline(c, color="#d62728", ls="--", lw=1)
    ax.set_xlabel("% de daño combinado (frontal + posterior)")
    ax.set_ylabel("N.º de vainas")
    ax.set_title("Distribución del % de daño por vaina (líneas = cortes provisionales)")


def histogram_png(pcts, cuts, path):
    from matplotlib.figure import Figure

    fig = Figure(figsize=(8, 4))
    _draw_hist(fig.add_subplot(111), pcts, cuts)
    fig.tight_layout()
    fig.savefig(path, dpi=130)


GRADE_HEX = {"A": "#c8e6c9", "B": "#ffe0b2", "C": "#ffcdd2"}


def _fmt(v, nd=2):
    return "—" if v in ("", None) else (f"{float(v):.{nd}f}" if nd else str(v))


def summary_figure(pod_rows, cuts, use_pyplot=False, rows_per_table=20):
    """Histograma del % combinado y tabla por vaina (ordenada por % combinado, mayor a menor):
    % y defectos de cada vista, % y defectos combinados y grado (solo en el combinado)."""
    from matplotlib.figure import Figure

    if use_pyplot:
        import matplotlib.pyplot as plt
        fig = plt.figure(figsize=(17, 11))
    else:
        fig = Figure(figsize=(17, 11))

    ordered = sorted(pod_rows, key=lambda r: float(r["pct_dano_combinado"]), reverse=True)
    chunks = [ordered[i:i + rows_per_table] for i in range(0, len(ordered), rows_per_table)] or [[]]
    gs = fig.add_gridspec(2, len(chunks), height_ratios=[1, 3.2], hspace=0.12, wspace=0.06)

    ax = fig.add_subplot(gs[0, :])
    _draw_hist(ax, [float(r["pct_dano_combinado"]) for r in pod_rows], cuts)

    header = ["Vaina", "% Front.", "Def. F", "% Post.", "Def. P", "% Comb.", "Def. total", "Grado"]
    for k, chunk in enumerate(chunks):
        axt = fig.add_subplot(gs[1, k])
        axt.axis("off")
        if not chunk:
            continue
        cells = [[r["codigo"], _fmt(r["pct_dano_frontal"]), _fmt(r["defectos_frontal"], 0),
                  _fmt(r["pct_dano_posterior"]), _fmt(r["defectos_posterior"], 0),
                  _fmt(r["pct_dano_combinado"]), str(r["n_defectos_total"]), r["grado"]]
                 for r in chunk]
        tb = axt.table(cellText=cells, colLabels=header, loc="upper center", cellLoc="center",
                       colWidths=[0.16, 0.13, 0.11, 0.13, 0.11, 0.14, 0.12, 0.10])
        tb.auto_set_font_size(False)
        tb.set_fontsize(9)
        tb.scale(1, 1.45)
        for j in range(len(header)):
            tb[0, j].set_facecolor("#dddddd")
            tb[0, j].set_text_props(fontweight="bold")
        for i, r in enumerate(chunk, start=1):
            tb[i, 7].set_facecolor(GRADE_HEX[r["grado"]])
            tb[i, 5].set_text_props(fontweight="bold")
    fig.suptitle("Resultados por vaina (ordenados por % de daño combinado)", fontsize=11)
    return fig
