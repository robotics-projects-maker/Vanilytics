"""Composición de la toma combinada a partir de las imágenes anotadas de cada cara."""
import numpy as np

from vanilla.visualization import GRADE_COLOR, _banner, _stack


def compose_combined(front, post, metrics: dict, grade: str, note: str = "", gap: int = 12):
    """front/post: imágenes BGR anotadas (con su banner) o None. El grado viene de los cortes ACTUALES."""
    panels = [p for p in (front, post) if p is not None]
    h = max(p.shape[0] for p in panels)
    cols = []
    for i, p in enumerate(panels):
        if p.shape[0] < h:
            p = np.pad(p, ((0, h - p.shape[0]), (0, 0), (0, 0)), constant_values=255)
        if i:
            cols.append(np.full((h, gap, 3), 255, np.uint8))
        cols.append(p)
    body = np.hstack(cols)
    lines = [
        (f"Vaina {metrics['codigo']}   |   Grado {grade}", GRADE_COLOR[grade][::-1]),
        (f"Combinado: daño {float(metrics['pct_dano_combinado']):.2f} %   |   "
         f"{metrics['n_defectos_total']} defectos", (30, 30, 30)),
    ]
    if note:
        lines.append((note, (120, 120, 120)))
    return _stack(_banner(lines, min_width=body.shape[1], size=22), body)
