"""Figures of the run-2 report (called by ``make_results_run2.py``), in the IEEE style of
``report_figures.py``: Times, 8 pt labels, final size, colour for meaning only, with line
styles and markers that repeat every colour distinction."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch, Rectangle  # noqa: E402

_spec = importlib.util.spec_from_file_location("report_figures", Path(__file__).with_name("report_figures.py"))
RF = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(RF)

COLUMN_W, PAGE_W = RF.COLUMN_W, RF.PAGE_W
INK, GRAY, MIST, GRID, FAIL = RF.INK, RF.GRAY, RF.MIST, RF.GRID, RF.FAIL
SET_COLORS, SET_MARKERS, SET_LINES, SET_LABELS = RF.SET_COLORS, RF.SET_MARKERS, RF.SET_LINES, RF.SET_LABELS
WORKLOADS, WORKLOAD_COLORS = RF.WORKLOADS, RF.WORKLOAD_COLORS
LOST = "#C4452F"     # failed cycle with lost files
GARBLED = "#E8A08F"  # failed cycle with garbled data
save, panel = RF.save, RF.panel


# =========================================================================================
# course of the test
# =========================================================================================
def fig_timeline(D: dict, R: dict, order: list[str], out: Path, parse) -> None:
    hrs = R["hrs"]
    t_ev = hrs(R["event"])
    fig = plt.figure(figsize=(PAGE_W, 4.6))
    gs = fig.add_gridspec(2, 1, height_ratios=[3.9, 1.0], hspace=0.10)
    ax = fig.add_subplot(gs[0])
    ax2 = fig.add_subplot(gs[1], sharex=ax)
    plt.setp(ax.get_xticklabels(), visible=False)
    rows = list(reversed(order))
    for y, k in enumerate(rows):
        d = D[k]
        for r in d["real"]:
            x0, x1 = hrs(r["t0"]), hrs(r["t1"])
            fc = (LOST if r["mode"] == "lost" else GARBLED) if r["failed"] else WORKLOAD_COLORS[r["workload"]]
            ax.add_patch(Rectangle((x0, y - 0.34), max(x1 - x0, 0.06), 0.68, fc=fc, ec="white", lw=0.25, zorder=3))
        for e in d["interrupts"]:
            t_int = parse(e["time"])
            before = [r["t1"] for r in d["real"] if r["t1"] <= t_int]
            t_s = max(before) if before else d["started"]
            ax.add_patch(Rectangle((hrs(t_s), y - 0.34), hrs(t_int) - hrs(t_s), 0.68, fc="white", ec=MIST,
                                   lw=0.5, hatch="//////", zorder=2))
        if d["eol"]:
            ax.plot([d["eol"]["hours"]], [y], marker="X", color=FAIL, ms=5.2, mec="white", mew=0.4, zorder=5)
        ax.text(121.2, y, f"{len(d['real'])}", fontsize=7.3, va="center", ha="left")
    ax.text(121.2, len(rows) - 0.25, "cycles", fontsize=7.3, va="bottom", ha="left", color=GRAY)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([f"{k} ({D[k]['hub']}{D[k]['port']})" for k in rows], fontsize=7.3)
    ax.set_ylim(-0.7, len(rows) - 0.3)
    ax.tick_params(axis="y", length=0)
    ax.spines["left"].set_visible(False)
    # brackets for the drive sets
    sets = []
    for y, k in enumerate(rows):
        s = D[k]["set"]
        if sets and sets[-1][0] == s:
            sets[-1][2] = y
        else:
            sets.append([s, y, y])
    names = {"A16": "A16", "A8": "A8 (346D)", "A8U": "A8 (ABCD)", "S8": "S8"}
    for s, y0, y1 in sets:
        ax.plot([-15.5, -15.5], [y0 - 0.3, y1 + 0.3], color=GRAY, lw=0.6, clip_on=False)
        ax.text(-16.3, (y0 + y1) / 2, names[s], rotation=90, ha="right", va="center", fontsize=6.6, color=GRAY,
                clip_on=False)
    for a in (ax, ax2):
        a.axvline(t_ev, color=FAIL, lw=0.8, ls=(0, (3, 2)), zorder=4)
        for day in (24, 48, 72, 96):
            a.axvline(day, color=MIST, lw=0.5, zorder=1)
    ax.grid(axis="x", color=GRID, lw=0.5, zorder=0)
    for i in range(5):
        ax.text(12 + 24 * i, len(rows) - 0.1, f"day {i + 1}", ha="center", va="bottom", fontsize=7.3, color=GRAY)
    handles = [Patch(fc=WORKLOAD_COLORS[w], ec=WORKLOAD_COLORS[w], label=f"{w} files") for w in WORKLOADS]
    handles += [Patch(fc=LOST, ec=LOST, label="lost files"), Patch(fc=GARBLED, ec=GARBLED, label="garbled data"),
                Patch(fc="white", ec=MIST, hatch="//////", label="cut short, not counted"),
                Line2D([], [], ls="none", marker="X", color=FAIL, ms=5.2, mec="white", mew=0.4, label="end of life"),
                Line2D([], [], color=FAIL, lw=0.8, ls=(0, (3, 2)), label="host event (F5)")]
    ax.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.47, 1.045), ncol=8, fontsize=7.0,
              handlelength=1.3, columnspacing=0.8)
    panel(ax, "a", x=-0.155, y=1.0)
    hub = R["hub"]
    for h, color in (("A", INK), ("B", "#8C8C8C")):
        t = np.array([hrs(parse(r["time"])) for r in hub if r["hub"] == h])
        v = np.array([float(r["mbps_total"]) for r in hub if r["hub"] == h])
        bins = np.arange(0, 120.25, 0.25)
        idx = np.digitize(t, bins)
        mt = [bins[i - 1] + 0.125 for i in range(1, len(bins)) if np.any(idx == i)]
        mv = [float(np.median(v[idx == i])) for i in range(1, len(bins)) if np.any(idx == i)]
        ax2.plot(mt, mv, color=color, lw=0.7, label=f"hub {h}")
    ax2.set_ylabel("Traffic (MB/s)")
    ax2.set_ylim(0, 50)
    ax2.set_yticks([0, 20, 40])
    ax2.grid(axis="y", color=GRID, lw=0.5)
    ax2.legend(loc="upper right", ncol=2, fontsize=7.3, bbox_to_anchor=(1.0, 1.12))
    ax2.set_xlim(0, 120)
    ax2.set_xticks(range(0, 121, 12))
    ax2.set_xlabel("Hours on test")
    panel(ax2, "b", x=-0.155, y=0.98)
    save(fig, out, "fig_timeline")


# =========================================================================================
# life data
# =========================================================================================
def fig_km(sets: dict, km: dict, out: Path) -> None:
    fig, ax = plt.subplots(figsize=(COLUMN_W, 2.45))
    for name in ("A16", "A8", "A8U", "S8"):
        items = sets[name]
        tmax = max(t for _, t, _ in items)
        xs, ys = [0.8], [1.0]
        for row in km[name]:
            xs += [row["time"], row["time"]]
            ys += [ys[-1], row["R"]]
        xs.append(tmax)
        ys.append(ys[-1])
        color = SET_COLORS[name]
        ax.plot(xs, ys, color=color, lw=1.2, ls=SET_LINES[name], label=f"{SET_LABELS[name]}, $n$ = {len(items)}")
        for t in sorted({t for _, t, dd in items if not dd}):
            ax.plot([t], [1.0], ls="none", marker=SET_MARKERS[name], ms=4.2, mec=color, mew=0.9,
                    mfc="white" if name == "A8U" else color, zorder=4, clip_on=False)
    ax.set_xscale("log")
    ax.set_xlim(0.8, 300)
    ax.set_ylim(-0.03, 1.06)
    ax.set_xticks([1, 2, 5, 10, 20, 50, 100, 200])
    ax.set_xticklabels(["1", "2", "5", "10", "20", "50", "100", "200"])
    ax.set_xlabel("Cycles to first failure")
    ax.set_ylabel(r"Reliability $\hat{R}(t)$")
    ax.grid(color=GRID, lw=0.5)
    leg = ax.legend(loc="lower center", bbox_to_anchor=(0.45, 1.0), ncol=2, fontsize=7.2, handlelength=2.4,
                    columnspacing=1.0)
    leg.set_zorder(5)
    save(fig, out, "fig_km")


def fig_weibull(sets: dict, lsfits: dict, out: Path, johnson_ranks) -> None:
    """Weibull probability plot with the least-squares line of each set (``fit_least_squares``)."""
    fig, ax = plt.subplots(figsize=(COLUMN_W, 2.5))
    yt = lambda F: np.log(-np.log1p(-np.clip(np.asarray(F, float), 1e-9, 1 - 1e-12)))  # noqa: E731
    for name in ("A16", "A8"):
        items = sets[name]
        pts = johnson_ranks([x[1] for x in items], [x[2] for x in items])
        color = SET_COLORS[name]
        f = lsfits[name]
        xx = np.logspace(np.log10(0.8), np.log10(60), 100)
        ax.plot(xx, f["intercept"] + f["shape"] * np.log(xx), color=color, lw=1.2, ls=SET_LINES[name],
                label=fr"{SET_LABELS[name]}: $\hat\gamma$ = {f['shape']:.2f}, $\hat\theta$ = {f['scale']:.1f}, "
                      fr"$R^2$ = {f['r2']:.2f}")
        ax.plot([p[0] for p in pts], yt([p[1] for p in pts]), ls="none", marker=SET_MARKERS[name], ms=4.8,
                mfc=color, mec="white", mew=0.5, zorder=4)
    ax.set_xscale("log")
    ax.set_xlim(0.8, 60)
    ax.set_xticks([1, 2, 5, 10, 20, 50])
    ax.set_xticklabels(["1", "2", "5", "10", "20", "50"])
    probs = [0.02, 0.05, 0.1, 0.2, 0.4, 0.632, 0.9, 0.99]
    ax.set_yticks(yt(probs))
    ax.set_yticklabels([f"{100 * p:g}" for p in probs])
    ax.set_ylim(yt(0.015), yt(0.995))
    ax.set_xlabel("Cycles to first failure")
    ax.set_ylabel("Unreliability $F(t)$ (%)")
    ax.grid(color=GRID, lw=0.5)
    ax.legend(loc="lower center", bbox_to_anchor=(0.45, 1.0), ncol=1, fontsize=7.2, handlelength=2.4)
    save(fig, out, "fig_weibull")


# =========================================================================================
# the two failure modes
# =========================================================================================
def fig_failures(lost: list[dict], garbled: list[dict], out: Path) -> None:
    fig = plt.figure(figsize=(PAGE_W, 2.15))
    gs = fig.add_gridspec(1, 2, width_ratios=[1.35, 1.0], wspace=0.42)
    ax = fig.add_subplot(gs[0])
    groups = {}
    for f in lost:
        groups.setdefault(f["missing"], []).append(f)
    entry = 96
    rows = sorted(groups)
    for y, m in enumerate(rows):
        a = entry * 85 / 1024
        b = entry * (85 + m) / 1024
        ax.barh(y, a, left=0, height=0.56, color="#D5D5D5", lw=0, zorder=2)
        ax.barh(y, b - a, left=a, height=0.56, color="white", edgecolor=LOST, hatch="//////", lw=0.8, zorder=2)
        if b < 24:
            ax.barh(y, 24 - b, left=b, height=0.56, color="#D5D5D5", lw=0, zorder=2)
        ax.barh(y, 8, left=24, height=0.56, color="white", edgecolor=MIST, lw=0.5, zorder=2)
        drv = sorted({f["drive"] for f in groups[m]})
        ax.text(32.6, y, f"{len(groups[m])} ({len(drv)} drives)", ha="left", va="center", fontsize=7.4)
    ax.text(32.6, -0.78, "failures", ha="left", va="center", fontsize=7.3, color=GRAY)
    for x in (8, 12, 16, 20):
        ax.axvline(x, color=INK if x == 8 else MIST, lw=0.7 if x == 8 else 0.5, ls=(0, (3, 2)), zorder=4)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([f"files 86 to {85 + m}\n({m} lost)" for m in rows], fontsize=7.3)
    ax.set_ylim(len(rows) - 0.45, -1.2)
    ax.set_xlim(0, 32)
    ax.set_xticks([0, 4, 8, 12, 16, 20, 24, 28, 32])
    ax.set_xlabel("Offset in the 32 KiB directory cluster of the folder (KiB)")
    for side in ("left", "top", "right"):
        ax.spines[side].set_visible(False)
    ax.tick_params(axis="y", length=0)
    handles = [Patch(fc="#D5D5D5", ec="#D5D5D5", label="entries deleted normally"),
               Patch(fc="white", ec=LOST, hatch="//////", label="entries lost"),
               Patch(fc="white", ec=MIST, label="unused")]
    ax.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.45, 1.0), ncol=3, fontsize=7.0,
              handlelength=1.3, columnspacing=0.9)
    panel(ax, "a", x=-0.30, y=1.0)
    bx = fig.add_subplot(gs[1])
    styles = {"large": ("o", WORKLOAD_COLORS["large"]), "medium": ("s", WORKLOAD_COLORS["medium"]),
              "small": ("^", "#7FA3C4")}
    for w in WORKLOADS:
        xs = [b["bytes"] / 1024 for f in garbled if f["workload"] == w for b in f["files"]]
        ys = [100 * b["bits"] / (8 * b["bytes"]) for f in garbled if f["workload"] == w for b in f["files"]]
        m, c = styles[w]
        bx.plot(xs, ys, ls="none", marker=m, ms=4.0, mfc=c, mec="white", mew=0.4, label=f"{w} files", zorder=3)
    bx.axhline(50, color=GRAY, lw=0.7, ls=(0, (3, 2)))
    bx.text(0.5, 51, "random data", fontsize=7.2, color=GRAY, va="bottom")
    bx.set_xlim(0, 36)
    bx.set_ylim(0, 60)
    bx.set_xlabel("Wrong bytes in the file (KiB)")
    bx.set_ylabel("Bits wrong within these bytes (%)")
    bx.grid(color=GRID, lw=0.5)
    bx.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3, fontsize=7.0, handlelength=1.0,
              columnspacing=0.8)
    panel(bx, "b", x=-0.24, y=1.0)
    save(fig, out, "fig_failures")


# =========================================================================================
# write throughput around the first failure
# =========================================================================================
def fig_degradation(D: dict, steps: list[dict], out: Path) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(PAGE_W, 2.15), sharey=True, gridspec_kw=dict(wspace=0.10))
    for ax, mode, title in ((axes[0], "lost", "(a) Drives that lost files, around the first lost-file failure"),
                            (axes[1], "garbled", "(b) Drives with garbled data only, around the first failure")):
        for row in steps:
            if row["mode"] != mode:
                continue
            d = D[row["drive"]]
            color = SET_COLORS[d["set"]]
            for w, m in (("large", "o"), ("medium", "s")):
                rows = [r for r in d["passes"] if r["workload"] == w]
                pre = [float(r["write_mbps"]) for r in rows if r["k"] < row["k1"]]
                if not pre:
                    continue
                ref = float(np.median(pre))
                xs = [r["k"] - row["k1"] for r in rows]
                ys = [float(r["write_mbps"]) / ref for r in rows]
                ax.plot(xs, ys, color=color, lw=0.5, alpha=0.55, marker=m, ms=2.8, mfc=color if w == "large" else "white",
                        mec=color, mew=0.6)
        ax.axvline(0, color=FAIL, lw=0.8, ls=(0, (3, 2)))
        ax.axhline(1.0, color=GRAY, lw=0.5)
        ax.axhline(0.5, color=FAIL, lw=0.6, ls=(0, (1, 2)))
        ax.set_xlim(-35, 35)
        ax.set_ylim(0, 1.8)
        ax.set_xlabel("Cycles after the failure")
        ax.grid(color=GRID, lw=0.5)
        ax.text(0.5, -0.30, title, transform=ax.transAxes, ha="center", va="top", fontsize=8)
    axes[0].set_ylabel("Write throughput / before")
    handles = [Line2D([], [], color=SET_COLORS["A16"], marker="o", ms=3.4, lw=0.6, label="16 GB, large files"),
               Line2D([], [], color=SET_COLORS["A16"], marker="s", ms=3.4, mfc="white", lw=0.6,
                      label="16 GB, medium files"),
               Line2D([], [], color=SET_COLORS["A8"], marker="o", ms=3.4, lw=0.6, label="8 GB, large files"),
               Line2D([], [], color=SET_COLORS["A8"], marker="s", ms=3.4, mfc="white", lw=0.6,
                      label="8 GB, medium files"),
               Line2D([], [], color=FAIL, lw=0.6, ls=(0, (1, 2)), label="half of before")]
    fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, 1.07), ncol=5, fontsize=7.3,
               handlelength=2.0, columnspacing=1.1)
    save(fig, out, "fig_degradation")
