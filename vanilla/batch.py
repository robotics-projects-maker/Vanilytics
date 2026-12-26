"""Procesamiento de una carpeta, vaina por vaina (sin acumular imágenes en memoria)."""
from .config import Config
from .naming import split_name
from .pairing import combine
from .pipeline import analyze_image, list_images


def group_images(path):
    """{código: {"F": Path|None, "P": Path|None}} en orden de aparición."""
    groups = {}
    for p in list_images(path):
        code, face = split_name(p.stem)
        slot = groups.setdefault(code, {"F": None, "P": None})
        slot["P" if face == "P" else "F"] = p      # sin sufijo: toma única (se trata como frontal)
    return groups


def analyze_pod(code, files, cfg: Config = None, on_error=None):
    """files: {"F": Path|None, "P": Path|None} -> PodResult (None si ninguna cara se pudo leer)."""
    cfg = cfg or Config()
    got = {}
    for face in ("F", "P"):
        p = files.get(face)
        if p is None:
            continue
        try:
            got[face] = analyze_image(p, cfg)
        except Exception as e:                      # una foto mala no detiene el lote
            if on_error is None:
                raise
            on_error(p, e)
    if not got:
        return None
    return combine(code, got.get("F"), got.get("P"), cfg)


def iter_pods(path, cfg: Config = None, on_error=None):
    """Genera PodResult uno a uno; el llamador decide qué guardar (cada uno contiene imágenes
    pesadas: conviene descartarlo tras usarlo)."""
    cfg = cfg or Config()
    for code, files in group_images(path).items():
        pod = analyze_pod(code, files, cfg, on_error)
        if pod is not None:
            yield pod


def analyze_pods(path, cfg: Config = None, on_error=None, on_pod=None):
    """Procesa todo y devuelve (filas_por_cara, filas_por_vaina) como listas de dicts (livianas).
    on_pod(pod) se llama con cada vaina antes de liberarla (para guardar imágenes)."""
    face_rows, pod_rows = [], []
    for pod in iter_pods(path, cfg, on_error):
        if on_pod:
            on_pod(pod)
        face_rows += [a.metrics for _, a in pod.faces]
        pod_rows.append(pod.metrics)
    return face_rows, pod_rows
