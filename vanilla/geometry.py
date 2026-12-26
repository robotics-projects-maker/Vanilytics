"""Geometría de la vaina en píxeles: longitud (ℓ), ancho (w) y curvatura (c).

Informativo: estas medidas NO intervienen todavía en el grado. Ninguna depende de la escala salvo ℓ y w
(que pasarán a cm con una calibración única de la cámara fija); la curvatura se da en grados.

Definiciones
- Eje (interno): camino más largo del esqueleto de la máscara de la vaina (incluye el tramo bajo la cinta),
  suavizado y prolongado hasta el borde de la máscara en ambos extremos. Sirve para ubicar los puntos de
  medida; ya no se dibuja ni se reporta su longitud.
- ℓ ``longitud_px``: distancia recta de punta a punta (cuerda), como la mide una regla sin enderezar la vaina.
- ``longitud_arco_px``: largo a lo largo del eje de la vaina (arco); equivale a medir con una cinta flexible.
- w ``ancho_1/2/3_px``: grosor perpendicular al eje, de borde a borde, en 1/4, 1/2 y 3/4 (corridos a la
  zona limpia más cercana si caen sobre la cinta; la posición real queda en ``ancho_pos_*``).
  Un ancho se descarta si es 0 o menor al 60 % de la mediana de 9 estaciones (máscara rota bajo una
  cinta no detectada). ``ancho_medio_px`` es el promedio de los válidos.
- c ``giro_0..4``: giro local del eje, en grados, en 5 puntos: 10 %, los tres puntos del ancho y 90 % de la
  longitud (los dos de las puntas incluyen los ganchos). Es el ángulo entre las tangentes situadas
  ±10 % de la longitud antes y después del punto. El signo es relativo a la curva principal de la vaina
  (+ la sigue, − va en sentido contrario), así que es comparable entre la cara frontal y la posterior.
  ``curvatura`` (global) = promedio de |giro_i|. ``forma_s`` = "S" si entre los 3 puntos centrales hay giros
  importantes de signo contrario (los ganchos de las puntas no cuentan).
"""
from dataclasses import dataclass, field

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter1d, label
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra
from skimage.morphology import skeletonize

# Estaciones (fracción de la longitud) donde se mide el ancho.
STATIONS_MAIN = (0.25, 0.50, 0.75)
STATIONS_ALL = tuple(np.linspace(0.1, 0.9, 9))
_NAN = float("nan")
SHIFT_STEP = 0.01      # paso (fracción de la longitud) al correr un ancho fuera de la cinta
MAX_SHIFT = 0.25       # corrimiento máximo
MIN_SEP = 0.10         # separación mínima entre estaciones de ancho
WIDTH_MIN_REL = 0.60   # un ancho menor a esta fracción de la mediana no es válido
GIRO_TIPS = (0.10, 0.90)   # estaciones del giro en las puntas (además de los 3 puntos del ancho)
GIRO_HALF = 0.10       # semiventana del giro (fracción de la longitud)
GIRO_H = 0.03          # semiancho para estimar cada tangente (fracción de la longitud)
S_MIN_DEG = 8.0        # giros de signo contrario mayores a esto => forma en S


def _r(v) -> float:
    return round(float(v), 1) if v == v else _NAN


@dataclass
class Geometry:
    axis: np.ndarray = None                                   # (N,2) puntos (x, y) con paso ~1 px
    key_points: np.ndarray = None                             # (5,2): extremo, 3 puntos del ancho, extremo
    width_segments: list = field(default_factory=list)       # [(p_a, p_b, válido)] de las 3 estaciones
    windows: list = field(default_factory=list)              # [(poly, tangente_A, tangente_B)] por giro
    station_widths: list = field(default_factory=list)       # anchos de las 9 estaciones (NaN = no válido)
    dim_side: float = 1.0                                     # lado de la cota ℓ (opuesto al arco)
    metrics: dict = field(default_factory=dict)


def _empty_metrics() -> dict:
    keys = ["longitud_px", "longitud_arco_px", "recorte_extremos_px", "curvatura", "flecha_pct"] + [f"giro_{i}" for i in range(5)] + [
        "ancho_pos_1", "ancho_pos_2", "ancho_pos_3",
        "ancho_1_px", "ancho_2_px", "ancho_3_px", "ancho_medio_px", "ancho_min_px", "ancho_max_px"]
    m = {k: _NAN for k in keys}
    m["forma_s"] = ""
    return m


def _largest_component(mask: np.ndarray) -> np.ndarray:
    lab, n = label(mask)
    if n <= 1:
        return mask
    sizes = np.bincount(lab.ravel())
    sizes[0] = 0
    return lab == sizes.argmax()


def _join_fragments(mask: np.ndarray, min_frac: float = 0.02, max_gap: int = 300):
    """Une con puentes de 5 px los fragmentos de ``mask`` (>= min_frac del área total) que quedan a
    menos de ``max_gap`` px del fragmento principal. Devuelve (máscara con puentes para trazar el eje,
    máscara con los fragmentos unidos y SIN puentes, para medir anchos)."""
    lab, n = label(mask)
    if n <= 1:
        return mask, mask
    sizes = np.bincount(lab.ravel())
    sizes[0] = 0
    keep = [i for i in range(1, n + 1) if sizes[i] >= min_frac * sizes.sum()]
    if len(keep) <= 1:
        m = _largest_component(mask)
        return m, m
    out = np.zeros(mask.shape, np.uint8)
    main = {keep[int(np.argmax(sizes[keep]))]}
    rest = [i for i in keep if i not in main]
    contours = {}
    for i in keep:
        c, _ = cv2.findContours((lab == i).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        pts = np.vstack([x.reshape(-1, 2) for x in c])
        contours[i] = pts[::3]
    bridges = []
    while rest:
        best = None
        for j in rest:
            for i in main:
                d = np.linalg.norm(contours[j][:, None, :] - contours[i][None, :, :], axis=2)
                k = np.unravel_index(d.argmin(), d.shape)
                if best is None or d[k] < best[0]:
                    best = (d[k], j, contours[j][k[0]], contours[i][k[1]])
        if best is None or best[0] > max_gap:
            break
        _, j, pa, pb = best
        bridges.append((pa, pb))
        main.add(j)
        rest.remove(j)
    frags = np.isin(lab, list(main))
    out = frags.astype(np.uint8)
    for pa, pb in bridges:
        cv2.line(out, tuple(int(v) for v in pa), tuple(int(v) for v in pb), 1, 5)
    return out > 0, frags


def _longest_skeleton_path(skel: np.ndarray) -> np.ndarray:
    """Camino geodésico más largo (dos Dijkstra) sobre los píxeles del esqueleto. Devuelve (N,2) en (x, y)."""
    ys, xs = np.nonzero(skel)
    n = len(ys)
    if n < 2:
        return np.empty((0, 2))
    idx = -np.ones(skel.shape, np.int64)
    idx[ys, xs] = np.arange(n)
    rows, cols, w = [], [], []
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        y2, x2 = ys + dy, xs + dx
        ok = (y2 >= 0) & (y2 < skel.shape[0]) & (x2 >= 0) & (x2 < skel.shape[1])
        j = np.full(n, -1, np.int64)
        j[ok] = idx[y2[ok], x2[ok]]
        sel = j >= 0
        rows.append(np.arange(n)[sel])
        cols.append(j[sel])
        w.append(np.full(sel.sum(), np.hypot(dy, dx)))
    r, c, ww = np.concatenate(rows), np.concatenate(cols), np.concatenate(w)
    g = coo_matrix((ww, (r, c)), shape=(n, n)).tocsr()
    g = g + g.T
    d0 = dijkstra(g, indices=0)
    d0[~np.isfinite(d0)] = -1
    a = int(d0.argmax())
    da, pred = dijkstra(g, indices=a, return_predecessors=True)
    da[~np.isfinite(da)] = -1
    b = int(da.argmax())
    path = [b]
    while path[-1] != a:
        path.append(int(pred[path[-1]]))
    p = np.array(path)
    return np.stack([xs[p], ys[p]], axis=1).astype(float)


def _resample(poly: np.ndarray, step: float = 1.0) -> np.ndarray:
    seg = np.hypot(*np.diff(poly, axis=0).T)
    s = np.concatenate([[0], np.cumsum(seg)])
    if s[-1] < step:
        return poly
    t = np.arange(0, s[-1], step)
    return np.stack([np.interp(t, s, poly[:, 0]), np.interp(t, s, poly[:, 1])], axis=1)


def _inside(mask, p) -> bool:
    x, y = int(round(p[0])), int(round(p[1]))
    return 0 <= y < mask.shape[0] and 0 <= x < mask.shape[1] and bool(mask[y, x])


def _extend(axis: np.ndarray, mask: np.ndarray, at_end: bool, max_px: int = 300) -> np.ndarray:
    """Prolonga el eje en la dirección de su extremo hasta salir de la máscara (el esqueleto se queda
    corto por ~medio ancho en cada punta)."""
    pts = axis if at_end else axis[::-1]
    k = min(25, len(pts) - 1)
    d = pts[-1] - pts[-1 - k]
    nrm = np.hypot(*d)
    if nrm == 0:
        return axis
    d = d / nrm
    p = pts[-1].copy()
    extra = []
    for _ in range(max_px):
        q = p + d
        if not _inside(mask, q):
            break
        p = q
        extra.append(p.copy())
    if not extra:
        return axis
    out = np.vstack([pts, np.array(extra)])
    return out if at_end else out[::-1]


def _width_at(mask, p, n, max_half: int = 400):
    """Extremos (a, b) del tramo contiguo de máscara que pasa por p a lo largo de la normal n."""
    ends = []
    for sgn in (1, -1):
        last = p
        for t in range(1, max_half):
            q = p + sgn * n * t
            if not _inside(mask, q):
                break
            last = q
        ends.append(last)
    return ends[0], ends[1]


def _trim_ends(axis: np.ndarray, zone: np.ndarray, max_frac: float = 0.3):
    """Recorta los extremos del eje que caen dentro de ``zone`` (pedúnculo/rama). Devuelve
    (eje_recortado, px_recortados). Solo recorta tramos contiguos desde la punta y nunca más de
    ``max_frac`` de la longitud por lado."""
    n = len(axis)
    lim = int(max_frac * n)
    tol = 20                                    # la punta puede quedar a pocos px de la zona

    def walk(idx):
        """Nº de puntos a recortar desde el extremo (idx recorre el eje desde la punta hacia adentro)."""
        k = 0
        while k < min(tol, lim) and not _inside(zone, axis[idx(k)]):
            k += 1
        if k == min(tol, lim):
            return 0
        while k < lim and _inside(zone, axis[idx(k)]):
            k += 1
        return k

    i0 = walk(lambda k: k)
    cut1 = walk(lambda k: n - 1 - k)
    i1 = n - cut1
    if i1 - i0 < 20:
        return axis, 0
    return axis[i0:i1], i0 + (n - i1)


def measure(mask: np.ndarray, tape_zone: np.ndarray = None, smooth_sigma: float = 12.0,
            tape_margin: int = 15, foreign_zone: np.ndarray = None, foreign_margin: int = 15) -> Geometry:
    """Mide la geometría de la vaina a partir de su máscara (incluye el tramo bajo la cinta).

    Los anchos medidos sobre la cinta (o a menos de ``tape_margin`` px de ella) no son fiables, porque
    allí la máscara es un puente: se marcan como no válidos (NaN) y no entran en promedio/mín/máx.

    ``foreign_zone`` (pedúnculo/rama/restos): si cubre una PUNTA del eje, ese tramo no es vaina y la
    longitud se mide hasta donde termina la vaina. Lo excluido a mitad de la vaina (cinta, marcador)
    no recorta nada. La zona viene dilatada ``foreign_margin`` px, que aquí se deshacen."""
    geo = Geometry(metrics=_empty_metrics())
    mask = mask.astype(bool)
    # Para el eje se unen los fragmentos de vaina separados por la cinta (la cinta transparente deja
    # huecos en la máscara): cada fragmento grande se conecta al principal por sus puntos más cercanos.
    axis_mask, mask = _join_fragments(mask)
    if axis_mask.sum() < 500:
        return geo
    skel = skeletonize(axis_mask)
    path = _longest_skeleton_path(skel)
    if len(path) < 20:
        return geo

    axis = _resample(path, 1.0)
    sig = min(smooth_sigma, len(axis) / 6)
    axis = np.stack([gaussian_filter1d(axis[:, i], sig, mode="nearest") for i in (0, 1)], axis=1)
    axis = _extend(axis, axis_mask, at_end=True)
    axis = _extend(axis, axis_mask, at_end=False)
    axis = _resample(axis, 1.0)
    trimmed = 0
    if foreign_zone is not None and foreign_zone.any():
        k = 2 * foreign_margin + 1
        core = cv2.erode(foreign_zone.astype(np.uint8),
                         cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))).astype(bool)
        core = cv2.dilate(core.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)   # tolera la punta
        if core.any():
            axis, trimmed = _trim_ends(axis, core)

    seg = np.hypot(*np.diff(axis, axis=0).T)
    s = np.concatenate([[0], np.cumsum(seg)])
    length = float(s[-1])
    p0, p1 = axis[0], axis[-1]
    chord_v = p1 - p0
    chord = float(np.hypot(*chord_v))
    if length < 10 or chord < 1:
        return geo
    unit = chord_v / chord
    norm_c = np.array([-unit[1], unit[0]])
    dev = (axis - p0) @ norm_c                         # desviación con signo respecto a la cuerda

    def pos(frac):
        t = min(max(frac, 0.0), 1.0) * length
        return np.array([np.interp(t, s, axis[:, 0]), np.interp(t, s, axis[:, 1])])

    def tangent(frac):
        h = GIRO_H
        d = pos(frac + h) - pos(frac - h)
        return d / (np.hypot(*d) or 1)

    tz = None
    if tape_zone is not None and tape_zone.any():
        k = 2 * tape_margin + 1
        tz = cv2.dilate(tape_zone.astype(np.uint8), np.ones((k, k), np.uint8)).astype(bool)

    def width_raw(frac):
        p = pos(frac)
        tang = tangent(frac)
        n = np.array([-tang[1], tang[0]])
        a, b = _width_at(mask, p, n)
        w = float(np.hypot(*(b - a)))
        if tz is not None and any(_inside(tz, q) for q in (p, a, b, (a + b) / 2)):
            w = _NAN                                   # sobre la cinta: no fiable
        return w, (a, b)

    # Umbral de validez: una máscara rota (cinta no detectada) da anchos 0 o muy pequeños.
    base = [w for w, _ in (width_raw(f) for f in STATIONS_ALL) if w == w and w > 0]
    wmin = WIDTH_MIN_REL * float(np.median(base)) if base else 0.0

    def width(frac):
        w, ab = width_raw(frac)
        if w == w and (w <= 0 or w < wmin):
            w = _NAN
        return w, ab

    # Anchos: cada estación (1/4, 1/2, 3/4) se corre hacia antes o después si no es válida (cinta o máscara
    # rota), hasta la zona limpia más cercana; si es válida no se mueve. Las estaciones quedan separadas.
    main, fracs = [], []
    for f in STATIONS_MAIN:
        pick = None
        for k in range(0, int(MAX_SHIFT / SHIFT_STEP) + 1):
            for d in ((0.0,) if k == 0 else (k * SHIFT_STEP, -k * SHIFT_STEP)):
                ff = f + d
                if not (0.06 <= ff <= 0.94) or any(abs(ff - g) < MIN_SEP for g in fracs):
                    continue
                w = width(ff)
                if w[0] == w[0]:
                    pick = (ff, w)
                    break
            if pick:
                break
        if pick is None:
            pick = (f, width(f))                       # sin zona limpia cercana: queda no válido
        fracs.append(pick[0])
        main.append(pick[1])
    key = [p0] + [pos(f) for f in fracs] + [p1]
    wall = [width(f)[0] for f in STATIONS_ALL]
    wvals = [w for w in wall if w == w]
    wmain = [w for w, _ in main if w == w]

    # Giro local en 5 puntos: 10 %, los tres del ancho y 90 %.
    gstations = [GIRO_TIPS[0]] + list(fracs) + [GIRO_TIPS[1]]
    raw, windows = [], []
    for f in gstations:
        fa, fb = max(f - GIRO_HALF, 0.0), min(f + GIRO_HALF, 1.0)
        ta, tb = tangent(fa), tangent(fb)
        ang = np.degrees(np.arctan2(tb[1], tb[0]) - np.arctan2(ta[1], ta[0]))
        raw.append((ang + 180.0) % 360.0 - 180.0)
        poly = np.array([pos(x) for x in np.linspace(fa, fb, 25)])
        windows.append((poly, ta, tb))
    sign = 1.0 if sum(raw) >= 0 else -1.0              # curva principal = sentido del giro neto
    giro = [sign * g for g in raw]
    centro = giro[1:4]                                  # una S debe verse en el cuerpo, no solo en las puntas
    forma_s = "S" if (max(centro) > S_MIN_DEG and min(centro) < -S_MIN_DEG) else ""

    apex = int(np.abs(dev).argmax())
    geo.axis = axis
    geo.key_points = np.array(key)
    geo.width_segments = [(a_, b_, w == w) for w, (a_, b_) in main]
    geo.windows = windows
    geo.station_widths = wall
    geo.dim_side = -1.0 if dev[apex] > 0 else 1.0       # la cota va del lado opuesto al arco
    geo.metrics = {
        "longitud_px": round(chord, 1),                  # oficial: distancia recta punta a punta
        "longitud_arco_px": round(length, 1),            # largo a lo largo del eje (cinta flexible)
        "recorte_extremos_px": int(trimmed),            # tramo de pedúnculo/rama descartado en las puntas
        "curvatura": round(float(np.mean(np.abs(giro))), 1),           # global, en grados
        "flecha_pct": round(100.0 * float(np.abs(dev).max()) / length, 2),   # referencia (solo CSV)
        **{f"giro_{i}": round(float(g), 1) for i, g in enumerate(giro)},
        "forma_s": forma_s,
        "ancho_pos_1": round(fracs[0], 3), "ancho_pos_2": round(fracs[1], 3), "ancho_pos_3": round(fracs[2], 3),
        "ancho_1_px": _r(main[0][0]), "ancho_2_px": _r(main[1][0]), "ancho_3_px": _r(main[2][0]),
        "ancho_medio_px": _r(np.mean(wmain)) if wmain else _NAN,
        "ancho_min_px": _r(min(wvals)) if wvals else _NAN,
        "ancho_max_px": _r(max(wvals)) if wvals else _NAN,
    }
    return geo


# Colores (BGR) del bosquejo aprobado: ℓ azul, w naranja, c verde.
COL_L, COL_W, COL_C, COL_CW, COL_BAD, COL_CH = ((221, 138, 55), (48, 90, 216), (117, 158, 29),
                                                (165, 202, 93), (136, 135, 128), (128, 135, 136))


def _text(img, txt, center, color, scale, sub=None, script=False):
    """Letra (cursiva; ℓ en script) con subíndice opcional y contorno oscuro para que se lea sobre la foto."""
    font = cv2.FONT_HERSHEY_SCRIPT_SIMPLEX if script else cv2.FONT_HERSHEY_SIMPLEX | cv2.FONT_ITALIC
    th = max(1, int(round(scale * 2)))
    (w1, h1), _ = cv2.getTextSize(txt, font, scale, th)
    sw = 0
    if sub is not None:
        (sw, _sh), _ = cv2.getTextSize(str(sub), cv2.FONT_HERSHEY_SIMPLEX, scale * 0.6, th)
    x = int(center[0] - (w1 + sw) / 2)
    y = int(center[1] + h1 / 2)
    for col, extra in (((20, 20, 20), 3), (color, 0)):
        cv2.putText(img, txt, (x, y), font, scale, col, th + extra, cv2.LINE_AA)
        if sub is not None:
            cv2.putText(img, str(sub), (x + w1 + 1, y + int(h1 * 0.35)), cv2.FONT_HERSHEY_SIMPLEX, scale * 0.6,
                        col, max(1, th + extra - 1), cv2.LINE_AA)
    return x - 4, y - h1 - 4, x + w1 + sw + 4, y + int(h1 * 0.5)


def draw(img: np.ndarray, geo: Geometry, offset=(0, 0)):
    """Dibuja sobre ``img`` (BGR, se modifica) la geometría del bosquejo: cota ℓ paralela a la recta punta
    a punta, anchos w (borde a borde) y, en los mismos puntos, el giro local c con su tramo y tangentes.
    ``offset`` desplaza las coordenadas (si la imagen se amplió con bordes). Devuelve el rectángulo
    (x0, y0, x1, y1) que ocupan los elementos dibujados."""
    if geo is None or geo.axis is None:
        return None
    off = np.array(offset, float)
    ih, iw = img.shape[:2]
    t = max(1, int(round(max(ih, iw) / 700)))
    scale = max(0.6, max(ih, iw) / 1400.0)
    P = lambda p: tuple(np.round(np.asarray(p) + off).astype(int))
    Q = lambda p: np.asarray(p, float) + off
    box = []                                            # puntos (en coordenadas de la imagen) para el rectángulo

    p0, p1 = geo.key_points[0], geo.key_points[-1]
    chord_v = p1 - p0
    chord = float(np.hypot(*chord_v))
    u = chord_v / chord
    n = np.array([-u[1], u[0]]) * geo.dim_side
    # recta punta a punta (discontinua)
    cnt = max(2, int(chord // 16))
    for i in range(0, cnt, 2):
        cv2.line(img, P(p0 + (p1 - p0) * i / cnt), P(p0 + (p1 - p0) * (i + 1) / cnt), COL_CH, t, cv2.LINE_AA)
    # giro local c: tramo del eje y sus dos tangentes
    tl = 0.07 * float(np.hypot(*(geo.axis[-1] - geo.axis[0])))
    for poly, ta, tb in geo.windows:
        cv2.polylines(img, [np.round(poly + off).astype(np.int32).reshape(-1, 1, 2)], False, COL_CW, t + 1,
                      cv2.LINE_AA)
        for q, d in ((poly[0], ta), (poly[-1], tb)):
            cv2.line(img, P(q - d * tl), P(q + d * tl), COL_C, t, cv2.LINE_AA)
            cv2.circle(img, P(q), t + 2, COL_C, -1, cv2.LINE_AA)
    # etiquetas c₀ y c₄ de las ventanas de las puntas (del lado opuesto a la cota)
    for idx, k in ((0, 0), (len(geo.windows) - 1, 4)):
        poly = geo.windows[idx][0]
        mid = poly[len(poly) // 2]
        d = poly[-1] - poly[0]
        d = d / (np.hypot(*d) or 1)
        nn = np.array([-d[1], d[0]])
        if nn @ n > 0:
            nn = -nn
        r = _text(img, "c", Q(mid + nn * 40 * t), COL_C, scale, k)
        box.extend([(r[0], r[1]), (r[2], r[3])])
    # anchos w
    for i, (a_, b_, ok) in enumerate(geo.width_segments):
        col = COL_W if ok else COL_BAD
        cv2.line(img, P(a_), P(b_), col, t + 1, cv2.LINE_AA)
        d = (b_ - a_) / (np.hypot(*(b_ - a_)) or 1)
        tk = np.array([-d[1], d[0]]) * 5 * t
        for e in (a_, b_):
            cv2.line(img, P(e - tk), P(e + tk), col, t + 1, cv2.LINE_AA)
        out = b_ if (b_ - a_) @ n <= 0 else a_            # extremo del lado opuesto a la cota
        away = (out - geo.key_points[i + 1]) / (np.hypot(*(out - geo.key_points[i + 1])) or 1)
        sub = i + 1
        for letter, col, dist_ in (("w", COL_W if ok else COL_BAD, 22 * t), ("c", COL_C, 52 * t)):
            r = _text(img, letter, Q(out + away * dist_), col, scale, sub)
            box.extend([(r[0], r[1]), (r[2], r[3])])
        cv2.circle(img, P(geo.key_points[i + 1]), 3 * t, (255, 255, 255), -1, cv2.LINE_AA)
    # extremos y cota ℓ (paralela a la recta punta a punta, del lado opuesto al arco)
    dist = max(0.14 * chord, 45 * t)
    a2, b2 = p0 + n * dist, p1 + n * dist
    for e, e2 in ((p0, a2), (p1, b2)):
        cv2.line(img, P(e), P(e2 + n * 6 * t), COL_L, max(1, t - 1), cv2.LINE_AA)
    cv2.arrowedLine(img, P(a2), P(b2), COL_L, t + 1, cv2.LINE_AA, tipLength=min(0.06, 22 * t / chord))
    cv2.arrowedLine(img, P(b2), P(a2), COL_L, t + 1, cv2.LINE_AA, tipLength=min(0.06, 22 * t / chord))
    r = _text(img, "l", Q((a2 + b2) / 2 + n * 24 * t), COL_L, scale * 1.25, script=True)
    box.extend([Q(a2), Q(b2), (r[0], r[1]), (r[2], r[3])])
    for e in (p0, p1):
        cv2.circle(img, P(e), 5 * t, (30, 30, 30), -1, cv2.LINE_AA)
        cv2.circle(img, P(e), 3 * t, (255, 255, 255), -1, cv2.LINE_AA)
    pts = np.array(box, float)
    return (pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max())
