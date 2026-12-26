"""Emparejamiento de las tomas frontal (-F) y posterior (-P) de una misma vaina.

Cada cara conserva su propio conteo de defectos y su propio % de daño (sobre su área evaluada).
El resultado combinado suma defectos y calcula el % ponderado por área:
    % combinado = (px defectuosos F + P) / (área evaluada F + P) x 100
El grado A/B/C se asigna con el % combinado y la geometría de la vaina (ver grading.py).
"""
from dataclasses import dataclass
from typing import Optional

from .config import Config
from .grading import ThresholdGrader
from .naming import VISTA, split_name
from .pipeline import Analysis


@dataclass
class PodResult:
    code: str
    frontal: Optional[Analysis]
    posterior: Optional[Analysis]
    metrics: dict

    @property
    def faces(self):
        """[(rótulo, Analysis)] de las caras disponibles, frontal primero."""
        out = []
        if self.frontal is not None:
            out.append((VISTA["F"], self.frontal))
        if self.posterior is not None:
            out.append((VISTA["P"], self.posterior))
        return out


# Medidas geométricas que se guardan por cara en el CSV; ver geometry.py.
GEO_CSV = ("longitud_px", "longitud_arco_px", "recorte_extremos_px", "curvatura", "giro_0", "giro_1", "giro_2", "giro_3", "giro_4",
           "forma_s", "flecha_pct", "ancho_1_px", "ancho_2_px", "ancho_3_px", "ancho_medio_px", "ancho_min_px",
           "ancho_max_px", "ancho_pos_1", "ancho_pos_2", "ancho_pos_3",
           "longitud_cm", "longitud_arco_cm", "ancho_1_cm", "ancho_2_cm", "ancho_3_cm", "ancho_medio_cm", "escala_px_cm", "escala_estimada")
GEO_POD_CM = ("longitud_cm", "longitud_arco_cm", "ancho_medio_cm")                # promedio de caras, en cm (NaN sin escala)
GEO_POD =("longitud_px", "curvatura", "ancho_medio_px")     # valores que se promedian entre caras
GEO_DIF = {"longitud_px": "dif_longitud_pct", "curvatura": "dif_curvatura_deg", "ancho_medio_px": "dif_ancho_pct"}


def _ok(v) -> bool:
    return isinstance(v, (int, float)) and v == v


def _pod_geometry(frontal, posterior, alert_pct: float, curv_alert_deg: float = 10.0,
                  width_alert_pct: float = 30.0) -> dict:
    """Geometría por cara + resultado de la vaina (promedio de las caras con dato válido) y control de
    calidad entre caras: longitud y ancho en diferencia relativa (|F-P| / promedio, %); curvatura en
    diferencia ABSOLUTA, en grados. Si se supera el umbral se deja un aviso (probable extremo mal detectado
    o máscara rota en una de las fotos). El giro tiene signo relativo a la curva principal de cada cara, así
    que se compara sin importar que al voltear la vaina cambie el sentido. Estas medidas intervienen en el grado (ver grading.py)."""
    out = {}
    for suf, a in (("frontal", frontal), ("posterior", posterior)):
        for k in GEO_CSV:
            out[f"{k}_{suf}"] = a.metrics.get(k, "") if a is not None else ""
    alerts = []
    for k in GEO_POD:
        vals = [a.metrics.get(k) for a in (frontal, posterior) if a is not None]
        vals = [v for v in vals if _ok(v)]
        out[k] = round(sum(vals) / len(vals), 1) if vals else float("nan")
        key = GEO_DIF[k]
        out[key] = float("nan")
        if len(vals) == 2:
            if k == "curvatura":
                out[key] = round(abs(vals[0] - vals[1]), 1)
                if out[key] > curv_alert_deg:
                    alerts.append(f"curvatura difiere {out[key]:.1f}° entre caras")
            elif out[k] > 0:
                out[key] = round(100.0 * abs(vals[0] - vals[1]) / out[k], 1)
                lim, name = (alert_pct, "longitud") if k == "longitud_px" else (width_alert_pct, "ancho")
                if out[key] > lim:
                    alerts.append(f"{name} difiere {out[key]:.1f} % entre caras")
    for k in GEO_POD_CM:
        vals = [a.metrics.get(k) for a in (frontal, posterior) if a is not None]
        vals = [v for v in vals if _ok(v)]
        out[k] = round(sum(vals) / len(vals), 2) if vals else float("nan")
    ratios = [a.metrics["longitud_arco_px"] / a.metrics["longitud_px"] for a in (frontal, posterior)
              if a is not None and _ok(a.metrics.get("longitud_arco_px")) and _ok(a.metrics.get("longitud_px"))
              and a.metrics["longitud_px"] > 0]
    out["razon_arco_cuerda"] = round(sum(ratios) / len(ratios), 3) if ratios else float("nan")
    out["alerta_geometria"] = "; ".join(alerts)
    return out


def combine(code: str, frontal: Optional[Analysis], posterior: Optional[Analysis],
            cfg: Config = None, grader=None) -> PodResult:
    cfg = cfg or Config()
    grader = grader or ThresholdGrader(cfg)
    faces = [a for a in (frontal, posterior) if a is not None]
    if not faces:
        raise ValueError("Se necesita al menos una cara")

    def g(a, key, default=None):
        return a.metrics[key] if a is not None else default

    area_def = sum(a.metrics["area_defectuosa_px"] for a in faces)
    area_eval = sum(a.metrics["area_evaluada_px"] for a in faces)
    area_pod = sum(a.metrics["area_vaina_px"] for a in faces)
    pct = 100.0 * area_def / area_eval if area_eval else 0.0
    caras = "+".join(c for c, a in (("F", frontal), ("P", posterior)) if a is not None)
    geo_metrics = _pod_geometry(frontal, posterior, cfg.geo_diff_alert_pct, cfg.geo_curv_alert_deg,
                                cfg.geo_width_alert_pct)

    grade, note = grader.grade(pct, geo_metrics)
    if len(faces) == 1:
        note = (note + "; " if note else "") + "solo una cara disponible"
    metrics = {
        "codigo": code,
        "caras": caras,
        "imagen_frontal": g(frontal, "imagen", ""),
        "imagen_posterior": g(posterior, "imagen", ""),
        "pct_dano_frontal": g(frontal, "pct_dano", ""),
        "pct_dano_posterior": g(posterior, "pct_dano", ""),
        "defectos_frontal": g(frontal, "n_defectos", ""),
        "defectos_posterior": g(posterior, "n_defectos", ""),
        "n_defectos_total": sum(a.metrics["n_defectos"] for a in faces),
        "area_defectuosa_total_px": area_def,
        "area_evaluada_total_px": area_eval,
        "area_excluida_total_px": area_pod - area_eval,
        "pct_dano_combinado": round(pct, 3),
        "grado": grade,
        "nota_grado": note,
    }
    metrics.update(geo_metrics)         # informativo: no interviene en el grado
    return PodResult(code, frontal, posterior, metrics)


def pair_analyses(analyses, cfg: Config = None, grader=None):
    """Agrupa análisis por código de vaina y devuelve [PodResult] en el orden de aparición."""
    groups = {}
    for a in analyses:
        code, face = split_name(a.name)
        slot = groups.setdefault(code, {"F": None, "P": None})
        if face == "P":
            slot["P"] = a
        else:                       # "F" o sin sufijo: se trata como toma única
            slot["F"] = a
    return [combine(code, s["F"], s["P"], cfg, grader) for code, s in groups.items()]
