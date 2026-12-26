"""Pruebas de la medición geométrica con formas sintéticas de dimensiones conocidas."""
import cv2
import numpy as np
import pytest

from vanilla.geometry import measure


def _arc_mask(radius=800, span_deg=40, width=40, size=(1600, 1200)):
    """Banda de grosor `width` que sigue un arco de circunferencia (longitud de arco conocida)."""
    m = np.zeros(size, np.uint8)
    cx, cy = size[1] // 2, size[0] // 2 + radius - 600
    cv2.ellipse(m, (cx, cy), (radius, radius), 0, -90 - span_deg / 2, -90 + span_deg / 2, 1, width)
    return m.astype(bool)


def test_recta_longitud_y_ancho():
    m = np.zeros((600, 1200), bool)
    m[280:320, 100:1100] = True                      # 1000 x 40
    g = measure(m).metrics
    assert g["longitud_px"] == pytest.approx(1000, rel=0.02)
    assert g["curvatura"] < 1.0
    assert g["ancho_1_px"] == pytest.approx(40, abs=2) and g["ancho_medio_px"] == pytest.approx(40, abs=2)


def test_arco_curvatura_en_grados():
    radius, span = 800, 40
    g = measure(_arc_mask(radius, span)).metrics
    chord = 2 * radius * np.sin(np.deg2rad(span / 2))
    assert 0.95 * chord < g["longitud_px"] < 1.12 * chord          # recta punta a punta (+ tapas del trazo)
    # giro en una ventana del 20 % de un arco de 40 grados = 8 grados, igual en los puntos centrales
    for k in ("giro_1", "giro_2", "giro_3"):
        assert g[k] == pytest.approx(8.0, abs=2.0)
    assert g["curvatura"] == pytest.approx(8.0, abs=2.5)
    assert g["forma_s"] == ""
    assert g["ancho_2_px"] == pytest.approx(40, abs=3)


def _sine_mask(amp=120, width=36, size=(1600, 900)):
    m = np.zeros(size, np.uint8)
    ys = np.arange(150, 1450)
    xs = 450 + amp * np.sin(2 * np.pi * (ys - 150) / 1300.0)          # una S completa
    cv2.polylines(m, [np.stack([xs, ys], 1).astype(np.int32).reshape(-1, 1, 2)], False, 1, width)
    return m.astype(bool)


def test_forma_en_s_y_giro_independiente_del_espejo():
    m = _sine_mask()
    g = measure(m).metrics
    assert g["forma_s"] == "S"
    assert max(g[f"giro_{i}"] for i in (1, 2, 3)) > 8 and min(g[f"giro_{i}"] for i in (1, 2, 3)) < -8
    espejo = measure(m[:, ::-1]).metrics                              # voltear la vaina no cambia el resultado
    for i in range(5):
        assert espejo[f"giro_{i}"] == pytest.approx(g[f"giro_{i}"], abs=1.5)
    assert espejo["curvatura"] == pytest.approx(g["curvatura"], abs=1.0)


def test_los_ganchos_de_las_puntas_suman_a_la_curvatura():
    m = _sine_mask(amp=0)                                              # recta
    recta = measure(m).metrics
    hook = m.copy()
    cv2.ellipse(hook.view(np.uint8), (450 + 60, 1450), (60, 60), 0, 180, 360, 1, 36)   # gancho en una punta
    g = measure(hook).metrics
    assert recta["curvatura"] < 1.5 and g["curvatura"] > recta["curvatura"] + 3


def test_ancho_invalido_se_descarta_y_se_corre():
    m = np.zeros((600, 1200), bool)
    m[280:320, 100:1100] = True
    m[:, 560:640] = False                                              # hueco (cinta no detectada) en el centro
    m[292:308, 560:640] = True                                         # ...que deja un puente muy delgado
    g = measure(m).metrics
    assert g["ancho_2_px"] == pytest.approx(40, abs=3)                 # no se queda con el ancho del puente
    assert g["ancho_pos_2"] != 0.5


def test_ancho_se_corre_fuera_de_la_cinta():
    m = np.zeros((600, 1200), bool)
    m[280:320, 100:1100] = True
    tape = np.zeros_like(m)
    tape[:, 590:610] = True                          # cinta justo en el centro (estación 1/2)
    g = measure(m, tape).metrics
    assert g["ancho_pos_2"] != 0.5 and abs(g["ancho_pos_2"] - 0.5) <= 0.25   # corrida a zona limpia
    assert g["ancho_2_px"] == pytest.approx(40, abs=2)                       # ahora sí hay medida
    assert g["ancho_pos_1"] == 0.25 and g["ancho_pos_3"] == 0.75             # sin cinta no se corren
    assert measure(m).metrics["ancho_pos_2"] == 0.5


def test_ancho_sin_zona_limpia_queda_nan():
    m = np.zeros((600, 1200), bool)
    m[280:320, 100:1100] = True
    tape = np.ones_like(m)                           # todo es cinta: no hay zona limpia
    assert measure(m, tape).metrics["ancho_medio_px"] != measure(m, tape).metrics["ancho_medio_px"]


def test_mascara_vacia():
    g = measure(np.zeros((100, 100), bool)).metrics
    assert g["longitud_px"] != g["longitud_px"]


def test_pedunculo_en_la_punta_se_recorta_pero_la_cinta_no():
    m = np.zeros((600, 1400), bool)
    m[280:320, 100:1200] = True                       # vaina + "pedúnculo" en la punta derecha
    ped = np.zeros_like(m)
    ped[250:350, 1000:1210] = True                    # zona excluida en la punta (últimos ~200 px)
    sin = measure(m).metrics["longitud_px"]
    con = measure(m, foreign_zone=ped, foreign_margin=15).metrics
    assert sin == pytest.approx(1100, rel=0.02)
    assert con["longitud_px"] < sin - 150 and con["recorte_extremos_px"] > 150
    cinta = np.zeros_like(m)
    cinta[250:350, 580:700] = True                    # cinta a mitad: NO recorta
    assert measure(m, tape_zone=cinta).metrics["longitud_px"] == pytest.approx(1100, rel=0.02)
