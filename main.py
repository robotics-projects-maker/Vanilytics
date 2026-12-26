"""Inspector de vainas de vainilla: % de daño superficial y grado A/B/C por vaina.

Las fotos "<código>-F" (vista frontal) y "<código>-P" (vista posterior) son la MISMA vaina:
se miden por cara y se combinan en un resultado por vaina (el grado se asigna sobre el combinado).

Uso:
    python main.py --input data/input --output data/output
    python main.py --input foto.jpg --output data/output
"""
import argparse
from pathlib import Path


from vanilla import Config, analyze_pods
from vanilla.fileio import imwrite
from vanilla.report import write_reports
from vanilla.visualization import annotate, annotate_pod, histogram_png, summary_figure


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", required=True, help="imagen o carpeta con imágenes")
    ap.add_argument("--output", default="data/output", help="carpeta de resultados")
    ap.add_argument("--cut-a", type=float, help="corte A/B en %% de daño combinado (provisional)")
    ap.add_argument("--cut-b", type=float, help="corte B/C en %% de daño combinado (provisional)")
    ap.add_argument("--no-images", action="store_true", help="no guardar imágenes anotadas")
    ap.add_argument("--show", action="store_true",
                    help="abre una ventana con el histograma y la tabla de resultados")
    ap.add_argument("--debug", action="store_true", help="detener con traza ante un error")
    args = ap.parse_args()

    cfg = Config()
    if args.cut_a is not None:
        cfg.cut_A_max = args.cut_a
    if args.cut_b is not None:
        cfg.cut_B_max = args.cut_b

    out = Path(args.output)
    (out / "anotadas").mkdir(parents=True, exist_ok=True)
    (out / "combinadas").mkdir(parents=True, exist_ok=True)

    def on_error(p, e):
        print(f"[ERROR] {p.name}: {type(e).__name__}: {e}")
        if args.debug:
            raise e

    def on_pod(pod):
        m = pod.metrics
        f = f"{m['pct_dano_frontal']:>6}%/{m['defectos_frontal']}" if pod.frontal else "     —"
        q = f"{m['pct_dano_posterior']:>6}%/{m['defectos_posterior']}" if pod.posterior else "     —"
        print(f"{m['codigo']:<8} Front. {f:<12} Post. {q:<12} "
              f"COMBINADO {m['pct_dano_combinado']:6.2f}%  {m['n_defectos_total']:>3} def.  "
              f"grado {m['grado']}  {m['nota_grado']}", flush=True)
        if not args.no_images:
            for label, an in pod.faces:
                imwrite(str(out / "anotadas" / f"{an.name}_anotada.jpg"), annotate(an, label=label))
            imwrite(str(out / "combinadas" / f"{pod.code}_combinada.jpg"), annotate_pod(pod))

    face_rows, pod_rows = analyze_pods(args.input, cfg, on_error, on_pod)

    write_reports(face_rows, pod_rows, out)
    if pod_rows:
        cuts = [cfg.cut_A_max, cfg.cut_B_max]
        histogram_png([r["pct_dano_combinado"] for r in pod_rows], cuts,
                      out / "histograma_pct_dano.png")
        summary_figure(pod_rows, cuts).savefig(out / "resumen_tabla.png", dpi=110)
        print(f"\n{len(face_rows)} imágenes -> {len(pod_rows)} vainas -> {out.resolve()}")
        if args.show:
            import matplotlib.pyplot as plt
            summary_figure(pod_rows, cuts, use_pyplot=True)
            plt.show()


if __name__ == "__main__":
    main()
