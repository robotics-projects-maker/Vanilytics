"""Pruebas del núcleo de la GUI (sin Qt)."""
import zipfile
from pathlib import Path

import pytest

from gui.session import Session, scan_folder


def _touch(d, names):
    for n in names:
        (d / n).write_bytes(b"x")


def test_scan_detecta_incompletos(tmp_path):
    _touch(tmp_path, ["1MS-F.jpg", "1MS-P.jpg", "2MS-F.jpg", "3MS-P.jpg"])
    r = scan_folder(tmp_path)
    assert set(r.complete) == {"1MS"}
    assert {i.code: i.missing for i in r.incomplete} == {"2MS": "P", "3MS": "F"}


def test_duplicados_y_reemplazo(tmp_path):
    _touch(tmp_path, ["1MS-F.jpg", "1MS-P.jpg"])
    s = Session(workdir=tmp_path / "w", capture_dir=tmp_path / "c")
    r = scan_folder(tmp_path)
    s.add_entries(r.complete, src="carpeta")
    assert s.duplicates(r.complete) == ["1MS"] or set(s.duplicates(r.complete)) == {"1MS"}
    s.add_entries(r.complete, src="carpeta", replace=True)
    assert len(s.entries) == 1
    s.close()


DATA = Path(__file__).resolve().parents[1] / "data"


@pytest.mark.skipif(not any(DATA.glob("*.jp*g")), reason="sin imágenes de ejemplo")
def test_procesar_y_exportar(tmp_path):
    s = Session(workdir=tmp_path / "w", capture_dir=tmp_path / "c")
    s.add_entries(scan_folder(DATA).complete, src="carpeta")
    assert s.pending
    s.process_pending()
    assert not s.pending and s.rows()
    s.set_cuts(0.0001, 0.0002)
    assert set(s.grade_counts()) == {"A", "B", "C"}
    out = tmp_path / "r.zip"
    s.export_zip(out)
    names = zipfile.ZipFile(out).namelist()
    assert any("/Raw/" in n for n in names)
    assert "resultados_por_vaina.csv" in names and "cortes_utilizados.txt" in names
    csv_txt = zipfile.ZipFile(out).read("resultados_por_vaina.csv").decode("utf-8-sig")
    assert "lote" in csv_txt.splitlines()[0] and ",L1," in csv_txt
    header = csv_txt.splitlines()[0]
    assert "longitud_px" in header and "curvatura" in header and "ancho_medio_px_frontal" in header
    assert any("/Anotada/" in n for n in names) and any("/Combinada/" in n for n in names)
    s.close()


def test_lotes_se_numeran_desde_1_y_reemplazo_pasa_al_lote_nuevo(tmp_path):
    _touch(tmp_path, ["1MS-F.jpg", "1MS-P.jpg", "2MS-F.jpg", "2MS-P.jpg"])
    s = Session(workdir=tmp_path / "w", capture_dir=tmp_path / "c")
    todo = scan_folder(tmp_path).complete
    s.add_entries({"1MS": todo["1MS"]}, src="carpeta")
    s.add_entries({"2MS": todo["2MS"]}, src="carpeta")
    assert {e.code: e.batch for e in s.entries} == {"1MS": 1, "2MS": 2}
    s.add_entries({"1MS": todo["1MS"]}, src="carpeta", replace=True)
    assert {e.code: e.batch for e in s.entries} == {"2MS": 2, "1MS": 3}
    s.close()


def _procesadas(tmp_path, pcts, lotes=None):
    """Sesión con vainas ya 'procesadas' (métricas simuladas) para probar ejemplos y conteos."""
    s = Session(workdir=tmp_path / "w", capture_dir=tmp_path / "c")
    for i, p in enumerate(pcts):
        f = tmp_path / f"{i + 1}MS"
        f.mkdir(exist_ok=True)
        e = s.add_entries({f"{i + 1}MS": {"F": f / "f.jpg", "P": f / "p.jpg"}}, src="carpeta",
                          batch=(lotes[i] if lotes else 1))[0]
        e.proc = True
        e.metrics = {"pct_dano_frontal": p, "pct_dano_posterior": p, "pct_dano_combinado": p, "defectos_frontal": 1,
                     "defectos_posterior": 1, "n_defectos_total": 2, "area_excluida_total_px": 0, "area_evaluada_total_px": 1000,
                     "caras": "F+P", "nota_grado": ""}
    return s


def test_ejemplos_minimo_tipico_maximo(tmp_path):
    s = _procesadas(tmp_path, [0.1, 0.2, 0.3, 0.4, 0.5, 0.55, 3.0])
    ej = {rol: r["pC"] for rol, r in s.examples("A")}
    assert ej == {"Mínimo": 0.1, "Típico": 0.3, "Máximo": 0.5}   # 0.55 cae en la banda conservadora -> B
    assert [rol for rol, _ in s.examples("C")] == ["Típico"]           # una sola vaina
    assert [r["code"] for _, r in s.examples("B")] == ["6MS"]            # el 0.55 (banda conservadora)
    s.close()


def test_ejemplos_dos_vainas_y_conteo_por_lote(tmp_path):
    s = _procesadas(tmp_path, [0.1, 0.9, 1.5, 5.0], lotes=[1, 1, 2, 2])
    assert [rol for rol, _ in s.examples("B")] == ["Mínimo", "Máximo"]
    assert s.grade_counts() == {"A": 1, "B": 2, "C": 1}
    assert s.grade_counts(1) == {"A": 1, "B": 1, "C": 0}
    assert s.lotes() == [1, 2]
    s.set_cuts(0.05, 0.2)                                              # los cortes recalculan todo
    assert s.grade_counts() == {"A": 0, "B": 1, "C": 3}
    s.close()


def test_exportar_raw_y_excluidas(tmp_path):
    import cv2
    import numpy as np
    s = _procesadas(tmp_path, [0.1, 0.9, 5.0])
    for e in s.entries:                                   # fotos originales y anotadas sintéticas
        e.metrics["codigo"] = e.code
        for face in ("F", "P"):
            raw = tmp_path / f"{e.code}-{face}.jpeg"
            cv2.imwrite(str(raw), np.full((20, 10, 3), 200, np.uint8))
            e.files[face] = raw
            cv2.imwrite(str(s.annot_dir / f"{e.code}-{face}_anotada.jpg"), np.full((30, 12, 3), 90, np.uint8))
    (tmp_path / "2MS-P.jpeg").unlink()                    # un original ya no existe
    s.remove(["3MS"])                                     # excluida del listado
    out = tmp_path / "r.zip"
    n, faltan = s.export_zip(out)
    names = set(zipfile.ZipFile(out).namelist())
    assert n == 2 and faltan == ["2MS-P"]
    assert {"Grado A/Raw/1MS-F.jpeg", "Grado A/Raw/1MS-P.jpeg", "Grado B/Raw/2MS-F.jpeg"} <= names
    assert "Grado B/Raw/2MS-P.jpeg" not in names
    assert {"Excluidas/3MS-F.jpeg", "Excluidas/3MS-P.jpeg"} <= names
    assert not any(n.startswith("Grado C/Raw") and "3MS" in n for n in names)
    assert "Excluidas  (2 imágenes" in s.export_tree()
    s.add_entries({"3MS": {"F": tmp_path / "3MS-F.jpeg", "P": tmp_path / "3MS-P.jpeg"}}, src="carpeta")
    assert s.excluded == {}                               # al volver a cargarla deja de estar excluida
    s.close()


def test_codes_only_depend_on_current_list(tmp_path):
    """Las fotos guardadas por sesiones anteriores no ocupan códigos: solo cuenta el listado actual."""
    old = tmp_path / "c" / "2026-01-01_000000"
    old.mkdir(parents=True)
    (old / "41MS-F.jpg").write_bytes(b"x")
    s = Session(workdir=tmp_path / "w", capture_dir=tmp_path / "c")
    assert s.next_code() == "1MS"
    s.entries = [type("E", (), {"code": f"{i}MS"})() for i in range(1, 41)]
    assert s.next_code() == "41MS" and not s.has_code("50MS")
    assert s.run_dir.parent == tmp_path / "c" and s.run_dir != old


def test_next_code_follows_last_number(tmp_path):
    s = Session(workdir=tmp_path / "w", capture_dir=tmp_path / "c")
    mk = lambda c: type("E", (), {"code": c})()
    s.entries = [mk("3MS"), mk("40MS"), mk("7MS"), mk("ABC")]
    assert s.next_code() == "41MS"
    s.entries = []
    assert s.next_code() == "1MS"
