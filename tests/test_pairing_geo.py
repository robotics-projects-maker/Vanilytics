"""Promedio entre caras y alerta de diferencia (geometría)."""
from types import SimpleNamespace

from vanilla.pairing import _pod_geometry


def _face(L, C, W):
    return SimpleNamespace(metrics={"longitud_px": L, "curvatura": C, "ancho_medio_px": W})


def test_promedio_y_sin_alerta():
    g = _pod_geometry(_face(1000, 13.0, 50), _face(1010, 13.5, 48), 8.0, 10.0, 30.0)
    assert g["longitud_px"] == 1005.0 and g["alerta_geometria"] == ""
    assert g["dif_longitud_pct"] < 3 and g["ancho_medio_px"] == 49.0


def test_alerta_por_longitud_y_curvatura():
    g = _pod_geometry(_face(1000, 10, 50), _face(900, 25, 50), 8.0, 10.0, 30.0)
    assert "longitud" in g["alerta_geometria"] and "curvatura" in g["alerta_geometria"]
    assert g["dif_curvatura_deg"] == 15.0


def test_alerta_de_ancho_entre_caras():
    g = _pod_geometry(_face(1000, 10, 20), _face(1000, 10, 40), 8.0, 10.0, 30.0)
    assert "ancho" in g["alerta_geometria"] and g["dif_ancho_pct"] > 30


def test_una_sola_cara_o_nan_no_alerta():
    nan = float("nan")
    g = _pod_geometry(_face(1000, 10, 50), None, 8.0)
    assert g["longitud_px"] == 1000.0 and g["alerta_geometria"] == ""
    g = _pod_geometry(_face(1000, 10, nan), _face(1000, 10, 40), 8.0)
    assert g["ancho_medio_px"] == 40.0
