"""Selección automática de la vaina más contundente de cada grado (A, B, C), a nivel de vaina."""
from pathlib import Path

from .config import Config
from .pairing import combine
from .pipeline import analyze_image


def _nota_relevante(r) -> bool:
    """Hay nota que descarta la vaina como ejemplo (ambigua, una sola cara, enrollada...). Que falten las
    medidas de forma (foto sin escala) no la descarta: el grado se decidió por daño."""
    nota = str(r.get("nota_grado") or "").replace("sin medidas de forma: grado solo por daño", "")
    return bool(nota.strip(" ;"))


def _load_pod(row, img_dir, cfg):
    img_dir = Path(img_dir)
    f = analyze_image(img_dir / row["imagen_frontal"], cfg) if row.get("imagen_frontal") else None
    p = analyze_image(img_dir / row["imagen_posterior"], cfg) if row.get("imagen_posterior") else None
    return combine(row["codigo"], f, p, cfg)


def select_examples(pod_rows, img_dir, cfg: Config = None, top_k: int = 10) -> dict:
    """Devuelve {grado: PodResult} con la vaina más representativa de cada grado.

    pod_rows: filas de resultados_por_vaina. Criterios (en este orden):
      - se descartan las vainas con nota de ambigüedad (cerca de un corte) o con una sola cara;
      - A: menor % combinado (luego menos defectos y menos área excluida);
      - B: % combinado más cercano al centro del rango B;
      - C: mayor % combinado;
      - se prefiere una vaina con la cinta bien detectada (evita artefactos en el ejemplo).
    """
    cfg = cfg or Config()
    centro_b = (cfg.cut_A_max + cfg.cut_B_max) / 2.0

    def pct(r):
        return float(r["pct_dano_combinado"])

    def excl(r):
        tot = float(r["area_evaluada_total_px"]) + float(r["area_excluida_total_px"])
        return float(r["area_excluida_total_px"]) / max(tot, 1.0)

    claves = {
        "A": lambda r: (pct(r), int(r["n_defectos_total"]), excl(r), r["codigo"]),
        "B": lambda r: (abs(pct(r) - centro_b), excl(r), r["codigo"]),
        "C": lambda r: (-pct(r), excl(r), r["codigo"]),
    }

    out = {}
    for grado, clave in claves.items():
        cands = sorted((r for r in pod_rows if r["grado"] == grado
                        and not _nota_relevante(r)), key=clave)[:top_k]
        if not cands:
            continue
        fallback = None
        for r in cands:
            pod = _load_pod(r, img_dir, cfg)
            fallback = fallback or pod
            if any(a.seg.tape_zone.any() for _, a in pod.faces):
                out[grado] = pod
                break
        else:
            out[grado] = fallback
    return out
