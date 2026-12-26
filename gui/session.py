"""Núcleo de la sesión de trabajo (sin Qt): lotes, vainas pendientes/procesadas, grados, exportación.

Un registro (vaina) exige las dos tomas: <código>-F (Vista Frontal) y <código>-P (Vista Posterior).
El grado se calcula siempre al vuelo con los cortes actuales, así que cambiarlos no obliga a reanalizar.
"""
import csv
import io
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import cv2

from vanilla import Config
from vanilla.batch import analyze_pod
from vanilla.fileio import imread, imwrite
from vanilla.grading import ThresholdGrader
from vanilla.naming import split_name
from vanilla.pairing import GEO_CSV
from vanilla.pipeline import list_images
from vanilla.visualization import annotate, equalize_scale, geometry_view, view_crop

from .imaging import compose_combined

CSV_COLUMNS = ["codigo", "lote", "caras", "imagen_frontal", "imagen_posterior", "pct_dano_frontal", "defectos_frontal",
               "pct_dano_posterior", "defectos_posterior", "n_defectos_total", "pct_dano_combinado",
               "grado", "nota_grado", "origen", "longitud_px", "longitud_cm", "curvatura", "ancho_medio_px", "ancho_medio_cm",
               "dif_longitud_pct", "dif_curvatura_deg", "dif_ancho_pct", "longitud_arco_cm", "razon_arco_cuerda",
               "alerta_geometria"] + \
              [f"{k}_{suf}" for suf in ("frontal", "posterior") for k in GEO_CSV]


@dataclass
class Entry:
    code: str
    src: str                 # "carpeta" | "camara"
    files: dict              # {"F": Path, "P": Path}
    batch: int
    proc: bool = False
    metrics: dict = None


@dataclass
class Incomplete:
    code: str
    missing: str             # "F" | "P" | "FP" (sin sufijo -F/-P)
    files: dict

    @property
    def text(self):
        return {"P": "falta la Vista Posterior (-P)", "F": "falta la Vista Frontal (-F)",
                "FP": "sin sufijo -F / -P en el nombre"}[self.missing]


@dataclass
class ScanResult:
    complete: dict           # código -> {"F": Path, "P": Path}
    incomplete: list         # [Incomplete]


def scan_folder(path) -> ScanResult:
    groups = {}
    for p in list_images(path):
        code, face = split_name(p.stem)
        groups.setdefault(code, {})[face or "?"] = p
    complete, incomplete = {}, []
    for code, g in groups.items():
        if "F" in g and "P" in g:
            complete[code] = {"F": g["F"], "P": g["P"]}
        else:
            missing = "P" if "F" in g else "F" if "P" in g else "FP"
            incomplete.append(Incomplete(code, missing, {k: v for k, v in g.items() if k in "FP"}))
    return ScanResult(complete, incomplete)


def default_capture_dir() -> Path:
    return Path.home() / "Documents" / "InspectorVainilla" / "capturas"


class Session:
    def __init__(self, cfg: Config = None, workdir=None, capture_dir=None):
        self.cfg = cfg or Config()
        self._own_workdir = workdir is None
        self.workdir = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="vainilla_"))
        self.annot_dir = self.workdir / "anotadas"
        self.annot_dir.mkdir(parents=True, exist_ok=True)
        self.capture_dir = Path(capture_dir) if capture_dir else default_capture_dir()
        self._run_dir = None             # carpeta de las capturas de esta sesión (una por ejecución)
        self.entries = []
        self.excluded = {}               # vainas quitadas del listado: código -> {'F': Path, 'P': Path}
        self.batch = 0
        self.hl = 0                      # lote resaltado (último procesado tras añadir)

    @property
    def run_dir(self) -> Path:
        """Carpeta propia de esta ejecución dentro de ``capture_dir`` (p. ej. capturas/2026-12-24_163012).
        Las fotos de sesiones anteriores quedan guardadas, pero no ocupan códigos: solo cuenta el listado actual."""
        if self._run_dir is None:
            self._run_dir = self.capture_dir / datetime.now().strftime("%Y-%m-%d_%H%M%S")
        return self._run_dir

    # ------------------------------------------------------------ cortes
    def set_cuts(self, a: float, b: float):
        self.cfg.cut_A_max, self.cfg.cut_B_max = float(a), float(b)

    @property
    def cuts(self):
        return self.cfg.cut_A_max, self.cfg.cut_B_max

    def _grade(self, pct, metrics=None):
        """Grado con los parámetros actuales; ``metrics`` = métricas de la vaina (geometría) o None (solo daño)."""
        return ThresholdGrader(self.cfg).grade(float(pct), metrics)

    # ------------------------------------------------------------ consulta
    def codes(self):
        return [e.code for e in self.entries]

    def has_code(self, code):
        return code in self.codes()

    def duplicates(self, codes):
        return [c for c in codes if self.has_code(c)]

    @property
    def pending(self):
        return [e for e in self.entries if not e.proc]

    @property
    def processed(self):
        return [e for e in self.entries if e.proc]

    def has_processed(self):
        return any(e.proc for e in self.entries)

    def next_code(self, start=1, suffix="MS"):
        """Código sugerido: el inmediato siguiente al mayor número del listado actual (p. ej. 40MS -> 41MS).
        Con el listado vacío, ``start``. Nunca repite un código que ya esté en el listado."""
        import re
        nums = [int(m.group(1)) for c in self.codes()
                if (m := re.fullmatch(r"0*(\d+)" + re.escape(suffix), c, re.I))]
        n = max(nums) + 1 if nums else start
        while self.has_code(f"{n}{suffix}"):
            n += 1
        return f"{n}{suffix}"

    # ------------------------------------------------------------ altas y bajas
    def begin_batch(self) -> int:
        self.batch += 1
        return self.batch

    def add_entries(self, items, src="carpeta", batch=None, replace=False):
        """items: {código: {"F": Path, "P": Path}}. replace=True sustituye los códigos que ya existen."""
        if replace:
            self.remove([c for c in items if self.has_code(c)], delete_photos=False, record=False)
        batch = batch if batch is not None else self.begin_batch()
        added = [Entry(c, src, files, batch) for c, files in items.items() if not self.has_code(c)]
        for e in added:
            self.excluded.pop(e.code, None)          # si vuelve a cargarse, deja de estar excluida
        self.entries += added
        return added

    def remove(self, codes, delete_photos=False, record=True):
        """Quita vainas del listado. record=True las anota como 'excluidas' para el zip
        (solo si sus fotos originales siguen existiendo; no se anotan las reemplazadas)."""
        codes = set(codes)
        for e in [e for e in self.entries if e.code in codes]:
            if record and not (delete_photos and e.src == "camara"):
                self.excluded[e.code] = {f: Path(p) for f, p in e.files.items() if p}
            for face in ("F", "P"):
                f = self.annot_dir / f"{e.code}-{face}_anotada.jpg"
                f.unlink(missing_ok=True)
                for extra in ("vista", "geom"):
                    (self.annot_dir / f"{e.code}-{face}_{extra}.jpg").unlink(missing_ok=True)
                if delete_photos and e.src == "camara" and e.files.get(face):
                    Path(e.files[face]).unlink(missing_ok=True)
        self.entries = [e for e in self.entries if e.code not in codes]

    def clear_highlight(self):
        self.hl = 0

    # ------------------------------------------------------------ procesamiento
    def process_pending(self, progress=None, on_error=None):
        """Analiza solo las vainas pendientes. progress(i, n, código). Devuelve [(código, error)] fallidas."""
        pend = list(self.pending)
        had = self.has_processed()
        failed = []
        for i, e in enumerate(pend):
            if progress:
                progress(i, len(pend), e.code)
            errors = []
            pod = analyze_pod(e.code, e.files, self.cfg, on_error=lambda p, ex: errors.append((p, ex)))
            if pod is None or errors:
                failed.append((e.code, "; ".join(f"{p.name}: {ex}" for p, ex in errors) or "sin resultado"))
                continue
            geoms = []
            for label, an in pod.faces:
                stem = an.name.rsplit('.', 1)[0]
                imwrite(str(self.annot_dir / f"{stem}_anotada.jpg"), annotate(an, label=label))
                imwrite(str(self.annot_dir / f"{stem}_vista.jpg"), view_crop(an), [cv2.IMWRITE_JPEG_QUALITY, 95])
                geoms.append((stem, geometry_view(an)))
            # las dos caras de la geometría se guardan a la MISMA escala y en un mismo lienzo
            for (stem, _), img in zip(geoms, equalize_scale([g for _, g in geoms])):
                imwrite(str(self.annot_dir / f"{stem}_geom.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
            e.metrics, e.proc = pod.metrics, True
            del pod
        done = [e for e in pend if e.proc]
        if done:
            self.hl = max(e.batch for e in done) if had else 0
        if progress:
            progress(len(pend), len(pend), "")
        return failed

    # ------------------------------------------------------------ filas y ejemplos
    def rows(self):
        out = []
        for e in self.processed:
            m = e.metrics
            grade, note = self._grade(m["pct_dano_combinado"], m)
            out.append({"code": e.code, "src": e.src, "batch": e.batch, "grade": grade, "note": note,
                        "pF": float(m["pct_dano_frontal"]), "pP": float(m["pct_dano_posterior"]),
                        "pC": float(m["pct_dano_combinado"]), "dF": int(m["defectos_frontal"]),
                        "dP": int(m["defectos_posterior"]), "def": int(m["n_defectos_total"]),
                        "geo": {suf: {k: m.get(f"{k}_{suf}", "") for k in GEO_CSV} for suf in ("frontal", "posterior")},
                        "geo_c": {k: m.get(k, float("nan")) for k in ("longitud_px", "curvatura", "ancho_medio_px", "longitud_cm",
                                                                    "ancho_medio_cm", "dif_longitud_pct",
                                                                    "dif_curvatura_deg", "dif_ancho_pct")},
                        "geo_alerta": m.get("alerta_geometria", ""),
                        "excl": float(m["area_excluida_total_px"]) / max(float(m["area_evaluada_total_px"])
                                                                         + float(m["area_excluida_total_px"]), 1.0)})
        return sorted(out, key=lambda r: -r["pC"])

    def row(self, code):
        return next((r for r in self.rows() if r["code"] == code), None)

    def grade_counts(self, batch=None):
        """Vainas procesadas por grado; batch=None cuenta todos los lotes."""
        c = {"A": 0, "B": 0, "C": 0}
        for r in self.rows():
            if batch is None or r["batch"] == batch:
                c[r["grade"]] += 1
        return c

    def lotes(self):
        """Números de lote que tienen vainas procesadas."""
        return sorted({e.batch for e in self.processed})

    def examples(self, grade):
        """Ejemplos del grado con su rol: [(rol, fila)].
        Mínimo = menor % del grado, Máximo = mayor %, Típico = la real más cercana a la mediana.
        1 vaina -> solo Típico; 2 -> Mínimo y Máximo; 3 o más -> los tres (distintas)."""
        L = sorted((r for r in self.rows() if r["grade"] == grade), key=lambda r: (r["pC"], r["code"]))
        if not L:
            return []
        if len(L) == 1:
            return [("Típico", L[0])]
        if len(L) == 2:
            return [("Mínimo", L[0]), ("Máximo", L[1])]
        med = L[(len(L) - 1) // 2]["pC"]
        mid = min(L[1:-1], key=lambda r: abs(r["pC"] - med))
        return [("Mínimo", L[0]), ("Típico", mid), ("Máximo", L[-1])]

    # ------------------------------------------------------------ imágenes
    def face_image(self, code, face):
        im = imread(str(self.annot_dir / f"{code}-{face}_anotada.jpg"))
        return im

    def view_image(self, code, face):
        """Recorte anotado sin texto, para mostrar en pantalla."""
        return imread(str(self.annot_dir / f"{code}-{face}_vista.jpg"))

    def geometry_image(self, code, face):
        """Recorte con eje, recta punta a punta, puntos y anchos, para la pestaña Geometría."""
        return imread(str(self.annot_dir / f"{code}-{face}_geom.jpg"))

    def combined_image(self, code):
        e = next(e for e in self.processed if e.code == code)
        grade, note = self._grade(e.metrics["pct_dano_combinado"], e.metrics)
        return compose_combined(self.face_image(code, "F"), self.face_image(code, "P"), e.metrics, grade, note)

    # ------------------------------------------------------------ exportación
    def cuts_text(self):
        a, b = self.cuts
        c = self.cfg
        band = c.ambiguity_band * 100
        head = ("Parámetros de grado utilizados (porcentaje de daño combinado: frontal + posterior)\n"
                f"Daño ideal (corte A): {a:g} %\nDaño límite (corte B): {b:g} %\n")
        if not c.quality_use_geometry:
            return (head + f"Grado A: hasta {a:g} %\nGrado B: hasta {b:g} %\nGrado C: por encima de {b:g} %\n"
                    f"Regla conservadora: si el porcentaje queda a menos de {band:g} % relativo por debajo de un corte, "
                    f"se asigna el grado inferior.\nGenerado: {datetime.now():%Y-%m-%d %H:%M}\n")
        wD, wL, wC, wW = c.q_weights
        return (head +
                f"Largo (arco): ideal {c.q_length_cm[0]:g} cm, límite {c.q_length_cm[1]:g} cm\n"
                f"Curvatura: ideal {c.q_curv_deg[0]:g}°, límite {c.q_curv_deg[1]:g}°\n"
                f"Diámetro medio: ideal {c.q_width_mm[0]:g} mm, límite {c.q_width_mm[1]:g} mm\n"
                "Puntaje de cada parámetro: 1 en el ideal, 0 en el límite, lineal entre ambos.\n"
                f"Puntaje total S = {wD:g}·daño + {wL:g}·largo + {wC:g}·curvatura + {wW:g}·diámetro\n"
                f"Vaina enrollada (arco/cuerda > {c.coil_ratio_max:g}): grado C.\n"
                f"Daño por encima de {b * (1 - c.ambiguity_band):g} % (corte B con banda conservadora de {band:g} %): grado C.\n"
                f"Grado A: daño <= {a * (1 - c.ambiguity_band):g} %, puntajes de largo, curvatura y diámetro >= {c.q_gate:g} "
                f"y S >= {c.q_score_A:g}.\n"
                f"Grado B: S >= {c.q_score_B:g}. Grado C: el resto.\n"
                "Si no hay medidas de forma (sin escala o sin eje), el grado se decide solo por % de daño.\n"
                f"Generado: {datetime.now():%Y-%m-%d %H:%M}\n")

    def excluded_files(self):
        """Fotos originales de las vainas excluidas que aún existen: [(código, Path)]."""
        return [(c, Path(p)) for c, fs in sorted(self.excluded.items()) for _, p in sorted(fs.items())
                if Path(p).exists()]

    def export_tree(self):
        c = self.grade_counts()
        exc = len(self.excluded_files())
        lines = ["resultados_vainas.zip", "├─ resultados_por_vaina.csv", "├─ cortes_utilizados.txt"]
        for g in "ABC":
            last = g == "C" and not exc
            pre = "   " if last else "│  "
            lines += [("└─ " if last else "├─ ") + f"Grado {g}  ({c[g]} vainas)",
                      pre + f"├─ Raw         ({2 * c[g]} imágenes)",
                      pre + f"├─ Anotada    ({2 * c[g]} imágenes)",
                      pre + f"└─ Combinada  ({c[g]} imágenes)"]
        if exc:
            lines.append(f"└─ Excluidas  ({exc} imágenes originales)")
        return "\n".join(lines)

    def export_zip(self, path):
        rows = self.rows()
        by_code = {e.code: e for e in self.processed}
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            m = dict(by_code[r["code"]].metrics)
            m.update(grado=r["grade"], nota_grado=r["note"], origen=r["src"], lote=f"L{r['batch']}")
            w.writerow(m)
        faltantes = []                       # originales que ya no existen en disco
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("resultados_por_vaina.csv", "﻿" + buf.getvalue())
            z.writestr("cortes_utilizados.txt", self.cuts_text())
            for r in rows:
                g, code = r["grade"], r["code"]
                for face in ("F", "P"):
                    raw = by_code[code].files.get(face)
                    if raw and Path(raw).exists():
                        z.write(raw, f"Grado {g}/Raw/{Path(raw).name}")
                    else:
                        faltantes.append(f"{code}-{face}")
                    f = self.annot_dir / f"{code}-{face}_anotada.jpg"
                    if f.exists():
                        z.write(f, f"Grado {g}/Anotada/{f.name}")
                ok, enc = cv2.imencode(".jpg", self.combined_image(code))
                if ok:
                    z.writestr(f"Grado {g}/Combinada/{code}_combinada.jpg", enc.tobytes())
            for _code, f in self.excluded_files():
                z.write(f, f"Excluidas/{f.name}")
        return len(rows), faltantes

    def close(self):
        if self._own_workdir:
            shutil.rmtree(self.workdir, ignore_errors=True)
