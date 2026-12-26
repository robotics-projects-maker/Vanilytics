import math
from types import SimpleNamespace

from vanilla.config import Config
from vanilla.pairing import _pod_geometry
from vanilla.pipeline import to_cm


def test_cm_with_calibrated_resolution():
    m = {"longitud_px": 896.0, "ancho_medio_px": 44.8, "ancho_1_px": 44.8, "ancho_2_px": float("nan")}
    out = to_cm(m, 1920, 1080, Config())                              # altura por defecto: 29 cm -> 89.6 px/cm
    assert out["longitud_cm"] == 10.0 and out["ancho_medio_cm"] == 0.5
    assert math.isnan(out["ancho_2_cm"]) and out["escala_px_cm"] == 89.6
    assert to_cm(m, 1080, 1920, Config())["longitud_cm"] == 10.0      # orientación vertical
    assert to_cm({"longitud_px": 1220.0}, 1920, 1080, Config(camera_height_cm=22.0))["longitud_cm"] == 10.0


def test_no_cm_with_other_resolution():
    out = to_cm({"longitud_px": 1000.0}, 800, 600, Config())
    assert math.isnan(out["longitud_cm"]) and math.isnan(out["escala_px_cm"])


def test_phone_scale_is_estimated():
    out = to_cm({"longitud_px": 900.0}, 1204, 1600, Config())
    assert out["longitud_cm"] == 15.0 and out["escala_estimada"] == 1
    assert to_cm({"longitud_px": 900.0}, 1920, 1080, Config())["escala_estimada"] == 0


def test_pod_average_cm():
    mk = lambda L: SimpleNamespace(metrics={"longitud_px": L * 122, "curvatura": 10.0, "ancho_medio_px": 60.0,
                                            "longitud_cm": L, "ancho_medio_cm": 0.5})
    g = _pod_geometry(mk(15.0), mk(16.0), 8.0)
    assert g["longitud_cm"] == 15.5 and g["ancho_medio_cm"] == 0.5
    assert math.isnan(_pod_geometry(SimpleNamespace(metrics={}), None, 8.0)["longitud_cm"])
