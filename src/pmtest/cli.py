"""Command line: ``pmtest demo`` runs everything end to end.

    pmtest generate --out data/raw        write one CSV per lot
    pmtest run --raw data/raw             process all files (like the flow would)
    pmtest export --out reports           CSV tables for Power BI + charts
    pmtest demo                           all of the above + benchmark + gate
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .benchmark import score
from .generator import generate, write_lots
from .pipeline import process_folder
from .store import Store

THRESHOLDS = Path("thresholds.json")


def export(store: Store, out: Path) -> None:
    """Tables Power BI reads (or that the flow mirrors into Dataverse)."""
    out.mkdir(parents=True, exist_ok=True)
    for name in ("lots", "drift", "lot_parameter_stats"):
        store.table(name).to_csv(out / f"{name}.csv", index=False)
    store.runs(10_000).to_csv(out / "runs.csv", index=False)
    store.quarantine().to_csv(out / "quarantine.csv", index=False)
    m = store.measurements()
    m.to_csv(out / "measurements.csv", index=False)
    _charts(store, out)


def _charts(store: Store, out: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    m = store.measurements()
    drift = store.table("drift")
    panels = [("SIC-HB-1200", "e_off_mj", "SiC: turn-off energy E_off [mJ]"),
              ("IGBT-HB-1200", "r_th_jc_kw", "IGBT: thermal resistance R_th(j-c) [K/W]")]
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.8))
    for ax, (product, param, title) in zip(axes, panels, strict=True):
        sub = m[m["product"] == product]
        lots = sorted(sub["lot_id"].unique())
        boxes = ax.boxplot([sub.loc[sub["lot_id"] == lot, param] for lot in lots],
                           tick_labels=lots, showfliers=False, patch_artist=True,
                           medianprops={"color": "#222"})
        lo, hi = ax.get_ylim()
        ax.set_ylim(lo, hi + (hi - lo) * 0.12)  # headroom for the "drift" label
        d = drift[(drift["product"] == product) & (drift["parameter"] == param)]
        for i, (lot, box) in enumerate(zip(lots, boxes["boxes"], strict=True), start=1):
            drifted = bool(d.loc[d["lot_id"] == lot, "drift"].astype(bool).any())
            box.set_facecolor("#f4c7c3" if drifted else "#dfe7f2")
            box.set_edgecolor("#b3261e" if drifted else "#4a6b8a")
            if drifted:
                ax.text(i, 0.99, "drift", transform=ax.get_xaxis_transform(),
                        ha="center", va="top", color="#b3261e", fontsize=9, fontweight="bold")
        typical = d["typical_median"].iloc[0] if len(d) else None
        if typical is not None:
            ax.axhline(typical, color="#666", linestyle="--", linewidth=0.8, label="typical lot median")
            ax.legend(loc="upper left", fontsize=8, frameon=False)
        ax.set_title(title, fontsize=10)
        ax.set_xlabel("lot")
        ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(out / "drift_by_lot.png", dpi=120)
    plt.close(fig)


def gate(metrics: dict, thresholds: dict) -> list[str]:
    """Return failed checks (empty list = pass)."""
    failed = []
    for key, rule in thresholds.items():
        value = metrics[key]
        if "min" in rule and value < rule["min"]:
            failed.append(f"{key}={value} < {rule['min']}")
        if "max" in rule and value > rule["max"]:
            failed.append(f"{key}={value} > {rule['max']}")
    return failed


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="pmtest")
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate")
    g.add_argument("--out", default="data/raw")
    g.add_argument("--seed", type=int, default=42)
    r = sub.add_parser("run")
    r.add_argument("--raw", default="data/raw")
    r.add_argument("--db", default="data/pmtest.sqlite")
    e = sub.add_parser("export")
    e.add_argument("--db", default="data/pmtest.sqlite")
    e.add_argument("--out", default="reports")
    d = sub.add_parser("demo")
    d.add_argument("--seed", type=int, default=42)
    d.add_argument("--db", default="data/pmtest.sqlite")
    d.add_argument("--out", default="reports")
    args = p.parse_args(argv)

    if args.cmd == "generate":
        paths = write_lots(generate(seed=args.seed), args.out)
        print(f"wrote {len(paths)} files to {args.out}")
    elif args.cmd == "run":
        for rep in process_folder(args.raw, Store(args.db)):
            print(f"{rep.file_name:14s} {rep.status:8s} {rep.duration_ms:7.1f} ms  "
                  + (" | ".join(rep.alerts) or rep.error or ""))
    elif args.cmd == "export":
        export(Store(args.db), Path(args.out))
        print(f"exported tables and charts to {args.out}")
    elif args.cmd == "demo":
        data = generate(seed=args.seed)
        write_lots(data, "data/raw")
        store = Store(args.db)
        store.reset()
        reports = process_folder("data/raw", store)
        for rep in reports:
            if rep.alerts:
                print("\n".join(rep.alerts))
        out = Path(args.out)
        export(store, out)
        metrics = score(data, reports, store)
        (out / "metrics.json").write_text(json.dumps(metrics, indent=2))
        print(json.dumps(metrics, indent=2))
        if THRESHOLDS.exists():
            failed = gate(metrics, json.loads(THRESHOLDS.read_text()))
            if failed:
                print("QUALITY GATE FAILED: " + "; ".join(failed))
                return 1
            print("quality gate passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
