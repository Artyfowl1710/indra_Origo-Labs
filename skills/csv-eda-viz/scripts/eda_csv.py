"""Stdlib CSV profiler with JSON/Markdown summary and PNG or standalone SVG/HTML chart."""
from __future__ import annotations
import argparse, csv, html, json, math, statistics
from pathlib import Path


def try_float(v: str):
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except ValueError:
        return None


def make_svg_bar(title: str, labels: list[str], values: list[float], color: str = "#38bdf8") -> str:
    w, h, pad = 640, 220, 40
    vmax = max(values) if values and max(values) > 0 else 1.0
    bw = max(12, int((w - 2 * pad) / max(1, len(values))) - 8)
    bars = []
    for i, (lbl, val) in enumerate(zip(labels, values)):
        bh = int((val / vmax) * (h - 2 * pad - 24))
        x = pad + i * (bw + 8)
        y = h - pad - bh
        bars.append(
            f'<rect x="{x}" y="{y}" width="{bw}" height="{bh}" rx="4" fill="{color}"/>'
            f'<text x="{x + bw/2:.1f}" y="{h - pad + 16}" font-size="10" fill="#cbd5e1" text-anchor="middle">{html.escape(str(lbl)[:10])}</text>'
            f'<text x="{x + bw/2:.1f}" y="{max(16, y - 4)}" font-size="9" fill="#f1f5f9" text-anchor="middle">{val:.1f}</text>'
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" style="background:#131c31;border-radius:10px;width:100%;max-width:{w}px">'
        f'<text x="{pad}" y="22" font-size="13" font-weight="bold" fill="#f1f5f9">{html.escape(title)}</text>'
        + "".join(bars)
        + "</svg>"
    )


def main() -> int:
    p = argparse.ArgumentParser(description="Profile a CSV and save summary + chart to outputs/")
    p.add_argument("csv_path", help="Path to input CSV file")
    p.add_argument("--out-dir", default="outputs", help="Output directory")
    args = p.parse_args()

    src = Path(args.csv_path).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    with src.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        cols = list(reader.fieldnames or [])
        rows = list(reader)

    summary = {"file": src.name, "rows": len(rows), "columns": len(cols), "profile": {}}
    svgs = []
    md_lines = [f"# EDA Summary: {src.name}", "", f"- Rows: {len(rows)}", f"- Columns: {len(cols)}", ""]
    md_lines.append("| Column | Type | Nulls | Details |")
    md_lines.append("|---|---|---|---|")

    for col in cols:
        vals = [str(r.get(col, "")).strip() for r in rows]
        non_empty = [v for v in vals if v != "" and v.lower() not in ("null", "none", "nan", "na")]
        nulls = len(vals) - len(non_empty)
        nums = [try_float(v) for v in non_empty]
        if non_empty and all(x is not None for x in nums):
            clean = [float(x) for x in nums if x is not None]
            st = {
                "type": "numeric",
                "nulls": nulls,
                "min": round(min(clean), 4),
                "mean": round(statistics.mean(clean), 4),
                "median": round(statistics.median(clean), 4),
                "max": round(max(clean), 4),
                "std": round(statistics.stdev(clean), 4) if len(clean) > 1 else 0.0,
            }
            detail = f"min={st['min']}, mean={st['mean']}, med={st['median']}, max={st['max']}"
            if len(svgs) < 4:
                bins = min(6, max(1, len(set(clean))))
                lo, hi = min(clean), max(clean)
                step = (hi - lo) / bins if hi > lo else 1.0
                counts = [0] * bins
                for x in clean:
                    idx = min(bins - 1, int((x - lo) / step))
                    counts[idx] += 1
                labels = [f"{lo + i*step:.1f}" for i in range(bins)]
                svgs.append(make_svg_bar(f"{col} distribution", labels, [float(c) for c in counts]))
        else:
            freq: dict[str, int] = {}
            for v in non_empty:
                freq[v] = freq.get(v, 0) + 1
            top = sorted(freq.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
            st = {"type": "categorical", "nulls": nulls, "unique": len(freq), "top": top}
            detail = ", ".join(f"{k} ({c})" for k, c in top[:3])
            if len(svgs) < 4 and top:
                svgs.append(make_svg_bar(f"{col} top values", [k for k, _ in top], [float(c) for _, c in top], "#34d399"))
        summary["profile"][col] = st
        md_lines.append(f"| {col} | {st['type']} | {nulls} | {detail} |")

    json_path = out_dir / "eda_summary.json"
    md_path = out_dir / "eda_summary.md"
    chart_path = out_dir / "eda_charts.html"
    json_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    chart_mode = "svg-html"
    png_path = None
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        first_num = next((c for c, s in summary["profile"].items() if s["type"] == "numeric"), None)
        if first_num:
            vals = [float(try_float(str(r.get(first_num, "")))) for r in rows if try_float(str(r.get(first_num, ""))) is not None]
            fig, ax = plt.subplots(figsize=(7, 3.6))
            ax.hist(vals, bins=min(12, max(3, len(set(vals)))), color="#38bdf8", edgecolor="#0b1220")
            ax.set_title(f"{first_num} distribution")
            png_path = out_dir / "eda_chart.png"
            fig.savefig(png_path, dpi=120, bbox_inches="tight")
            plt.close(fig)
            chart_mode = "matplotlib-png"
    except Exception:
        pass

    html_doc = (
        "<!doctype html><html><head><meta charset='utf-8'><title>EDA Charts</title>"
        "<style>body{background:#0b1220;color:#f1f5f9;font-family:system-ui;padding:24px}"
        ".grid{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(320px,1fr))}</style></head>"
        f"<body><h1>EDA Charts: {html.escape(src.name)}</h1><div class='grid'>"
        + "".join(svgs)
        + "</div></body></html>"
    )
    chart_path.write_text(html_doc, encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "summary_json": str(json_path),
        "summary_md": str(md_path),
        "charts_html": str(chart_path),
        "chart_png": str(png_path) if png_path else None,
        "chart_mode": chart_mode,
        "rows": len(rows),
        "columns": len(cols),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
