"""Pruebas con imágenes sintéticas (no requieren fotos reales)."""
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from vanilla import Config, analyze_image  # noqa: E402
from vanilla.grading import ThresholdGrader  # noqa: E402


def _synthetic(path, spot=False):
    img = np.full((800, 600, 3), (205, 200, 195), np.uint8)             # fondo claro (BGR)
    pts = np.array([[200 + int(60 * np.sin(y / 120)), y] for y in range(100, 700, 5)], np.int32)
    cv2.polylines(img, [pts], False, (40, 30, 45), thickness=60)          # vaina oscura
    if spot:
        cv2.circle(img, (189, 400), 14, (60, 120, 190), -1)               # mancha anaranjada en el centro
    cv2.imwrite(str(path), img)
    return path


def test_clean_pod_has_almost_no_damage(tmp_path):
    an = analyze_image(_synthetic(tmp_path / "limpia.png"), Config())
    assert an.metrics["pct_dano"] < 0.5
    assert "grado" not in an.metrics          # el grado solo existe a nivel de vaina


def test_spot_is_detected(tmp_path):
    clean = analyze_image(_synthetic(tmp_path / "a.png"), Config()).metrics["pct_dano"]
    spot = analyze_image(_synthetic(tmp_path / "b.png", spot=True), Config())
    assert spot.metrics["n_defectos"] >= 1
    assert spot.metrics["pct_dano"] > clean


def test_percent_is_relative_to_evaluated_area(tmp_path):
    m = analyze_image(_synthetic(tmp_path / "c.png", spot=True), Config()).metrics
    expected = 100 * m["area_defectuosa_px"] / m["area_evaluada_px"]
    assert m["pct_dano"] == pytest.approx(expected, abs=1e-2)


def test_grader_cuts_and_conservative_rule():
    g = ThresholdGrader(Config(cut_A_max=1.0, cut_B_max=5.0, ambiguity_band=0.10))
    assert g.grade(0.2)[0] == "A"
    assert g.grade(0.95)[0] == "B"      # a menos de 10 % del corte A -> se baja a B
    assert g.grade(3.0)[0] == "B"
    assert g.grade(4.8)[0] == "C"       # ambiguo cerca del corte B -> C
    assert g.grade(7.0)[0] == "C"


def test_steps_figure_modes(tmp_path):
    from vanilla.steps import steps_figure

    an = analyze_image(_synthetic(tmp_path / "s.png", spot=True), Config())
    assert len(steps_figure(an, "simplificado").axes) == 5
    assert len(steps_figure(an, "completo").axes) == 10
    assert len(steps_figure([an, an], "simplificado", labels=["Vista Frontal", "Vista Posterior"]).axes) == 10


def _pod(tmp_path, code, spot_f=False, spot_p=False, cfg=None):
    from vanilla.pairing import combine

    f = analyze_image(_synthetic(tmp_path / f"{code}-F.png", spot=spot_f), cfg)
    p = analyze_image(_synthetic(tmp_path / f"{code}-P.png", spot=spot_p), cfg)
    return combine(code, f, p, cfg)


def test_pairing_combines_counts_and_weighted_percent(tmp_path):
    cfg = Config()
    pod = _pod(tmp_path, "1MS", spot_f=True, cfg=cfg)
    m = pod.metrics
    assert m["codigo"] == "1MS" and m["caras"] == "F+P"
    assert pod.frontal.metrics["vista"] == "Vista Frontal"
    assert pod.posterior.metrics["vista"] == "Vista Posterior"
    assert m["n_defectos_total"] == m["defectos_frontal"] + m["defectos_posterior"]
    esperado = 100 * (pod.frontal.metrics["area_defectuosa_px"] + pod.posterior.metrics["area_defectuosa_px"]) \
        / (pod.frontal.metrics["area_evaluada_px"] + pod.posterior.metrics["area_evaluada_px"])
    assert m["pct_dano_combinado"] == pytest.approx(esperado, abs=1e-2)
    assert m["grado"] in ("A", "B", "C")


def test_pair_analyses_groups_by_code_and_handles_single_face(tmp_path):
    from vanilla.pairing import pair_analyses

    ans = [analyze_image(_synthetic(tmp_path / n), Config())
           for n in ("2MS-F.png", "2MS-P.png", "3MS-F.png")]
    pods = pair_analyses(ans, Config())
    assert [p.code for p in pods] == ["2MS", "3MS"]
    assert pods[1].posterior is None and "una cara" in pods[1].metrics["nota_grado"]


def test_combined_image_has_both_views(tmp_path):
    from vanilla.visualization import annotate_pod

    pod = _pod(tmp_path, "4MS", spot_f=True)
    img = annotate_pod(pod)
    single = annotate_pod(pod.__class__(pod.code, pod.frontal, None, pod.metrics))
    assert img.shape[1] > single.shape[1]


def test_select_examples_picks_extremes(tmp_path):
    from vanilla.examples import select_examples

    cfg = Config(cut_A_max=0.3, cut_B_max=3.0)
    pods = [_pod(tmp_path, "limpia", cfg=cfg), _pod(tmp_path, "mancha", spot_f=True, spot_p=True, cfg=cfg)]
    sel = select_examples([p.metrics for p in pods], tmp_path, cfg)
    assert sel["A"].code == "limpia"
    assert all(pod.metrics["grado"] == g for g, pod in sel.items())


def _geo(arc=18.0, w_cm=0.9, curv=15.0, ratio=1.05):
    return {"longitud_arco_cm": arc, "ancho_medio_cm": w_cm, "curvatura": curv, "razon_arco_cuerda": ratio}


def test_multiparameter_grade():
    g = ThresholdGrader(Config())
    assert g.grade(0.2, _geo())[0] == "A"                          # poco daño, larga, recta, gruesa
    assert g.grade(0.2, _geo(curv=50.0))[0] == "B"                 # curva: no llega a A
    assert g.grade(0.2, _geo(curv=50.0, w_cm=0.6, arc=10.0))[0] == "C"   # forma mala suma poco
    assert g.grade(1.9, _geo())[0] == "C"                          # daño cerca del corte B (banda conservadora)
    grade, note = g.grade(0.1, _geo(ratio=1.5))                    # enrollada -> C aunque casi sin daño
    assert grade == "C" and "enrollada" in note


def test_grade_falls_back_to_damage_without_shape():
    g = ThresholdGrader(Config())
    nan = float("nan")
    grade, note = g.grade(0.2, {"longitud_arco_cm": nan, "ancho_medio_cm": nan, "curvatura": 10.0, "razon_arco_cuerda": 1.0})
    assert grade == "A" and "solo por daño" in note
    assert ThresholdGrader(Config(quality_use_geometry=False)).grade(0.2, _geo(curv=58.0))[0] == "A"
