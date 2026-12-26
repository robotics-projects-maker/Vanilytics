"""Salidas tabulares: CSV y JSON por cara y por vaina (frontal + posterior combinadas)."""
import csv
import json
from pathlib import Path


def _write(rows, out_dir, stem):
    if not rows:
        return
    with open(out_dir / f"{stem}.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    with open(out_dir / f"{stem}.json", "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)


def write_reports(face_rows, pod_rows, out_dir):
    """resultados_por_cara.*: una fila por foto (sin grado).
    resultados_por_vaina.*: una fila por vaina con el resultado combinado y el grado."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    _write(face_rows, out_dir, "resultados_por_cara")
    _write(pod_rows, out_dir, "resultados_por_vaina")
