"""Asignación de grado A/B/C (parámetros PROVISIONALES, ver Config).

Método: puntaje multiparámetro con daño D, largo ℓ (arco), curvatura c y diámetro w, más dos reglas duras:
  1. vaina enrollada (arco/cuerda > ``coil_ratio_max``) -> C;
  2. D por encima del corte B (con la banda conservadora) -> C.
Si faltan las medidas geométricas (sin escala o sin eje) el grado se decide solo por % de daño."""
import math

from .config import Config

ORDER = ["A", "B", "C"]


def _ok(v) -> bool:
    return isinstance(v, (int, float)) and math.isfinite(v)


def _ramp(x: float, ideal: float, limit: float) -> float:
    """1 en ``ideal``, 0 en ``limit``, lineal entre ambos (sirve para 'más es mejor' y 'menos es mejor')."""
    return min(1.0, max(0.0, (x - limit) / (ideal - limit)))


class ThresholdGrader:
    """grade(pct, geo=None) -> (grado, nota). ``geo`` son las métricas de la vaina (dict de pairing.combine).
    Puede sustituirse por otro clasificador con la misma firma."""

    def __init__(self, cfg: Config):
        self.cfg = cfg

    # --------------------------------------------------------------- solo daño
    def grade_damage(self, pct: float):
        cfg = self.cfg
        if pct <= cfg.cut_A_max:
            grade, cut = "A", cfg.cut_A_max
        elif pct <= cfg.cut_B_max:
            grade, cut = "B", cfg.cut_B_max
        else:
            return "C", ""
        # Regla conservadora del artículo: ante ambigüedad nunca se sobrestima la calidad.
        if cut > 0 and pct >= cut * (1.0 - cfg.ambiguity_band):
            lower = ORDER[ORDER.index(grade) + 1]
            return lower, f"ambiguo cerca del corte {cut}% -> {lower}"
        return grade, ""

    # --------------------------------------------------------------- multiparámetro
    def scores(self, pct: float, geo: dict):
        """Puntajes (s_D, s_ℓ, s_c, s_w) y total S; None si falta alguna medida geométrica."""
        cfg = self.cfg
        arc, w_cm, curv = (geo.get(k) for k in ("longitud_arco_cm", "ancho_medio_cm", "curvatura"))
        if not all(_ok(v) for v in (arc, w_cm, curv)):
            return None
        s = (_ramp(pct, cfg.cut_A_max, cfg.cut_B_max), _ramp(arc, *cfg.q_length_cm),
             _ramp(curv, *cfg.q_curv_deg), _ramp(10.0 * w_cm, *cfg.q_width_mm))
        return s, sum(w * v for w, v in zip(cfg.q_weights, s))

    def grade(self, pct: float, geo: dict = None):
        cfg = self.cfg
        if not cfg.quality_use_geometry or geo is None:
            return self.grade_damage(pct)
        band = 1.0 - cfg.ambiguity_band
        ratio = geo.get("razon_arco_cuerda")
        if _ok(ratio) and ratio > cfg.coil_ratio_max:
            return "C", f"vaina enrollada (arco/cuerda {ratio:.2f}) -> C"
        if pct > cfg.cut_B_max * band:
            return "C", ""
        sc = self.scores(pct, geo)
        if sc is None:
            g, note = self.grade_damage(pct)
            return g, (note + "; " if note else "") + "sin medidas de forma: grado solo por daño"
        (sD, sL, sC, sW), S = sc
        if pct <= cfg.cut_A_max * band and min(sL, sC, sW) >= cfg.q_gate and S >= cfg.q_score_A:
            return "A", ""
        if S >= cfg.q_score_B:
            return "B", ""
        return "C", ""
