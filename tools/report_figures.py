"""Figures of the final report in one IEEE style (called by ``make_results.py``).

Every figure is drawn at its final size (3.5 in column, 7.16 in page), in Times to match
the body text, with 8 pt labels and 7.5 pt ticks and legends. Colour carries meaning
only: brand is hue and capacity is lightness (SanDisk blue, ABLAZE amber, 16 GB dark),
vermilion marks failures, and the three file sizes are one blue-grey ramp. Line styles and
markers repeat every colour distinction, so the figures also read in greyscale.
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Patch, Rectangle  # noqa: E402

COLUMN_W, PAGE_W = 3.5, 7.16
INK, GRAY, MIST, GRID, PAPER = "#222222", "#666666", "#B3B3B3", "#E8E8E8", "#F3F3F3"
FAIL = "#C4452F"
PHASE_FILL = "#DCE6F0"
SET_COLORS = {"S8": "#3A76B8", "A8": "#D9973F", "A8U": "#D9973F", "A16": "#8A4F17"}
SET_MARKERS = {"S8": "o", "A8": "s", "A8U": "D", "A16": "^"}
SET_LINES = {"S8": "-.", "A8": "--", "A8U": ":", "A16": "-"}
SET_LABELS = {"S8": "SanDisk 8 GB", "A8": "ABLAZE 8 GB (346D)", "A8U": "ABLAZE 8 GB (ABCD)",
              "A16": "ABLAZE 16 GB"}
WORKLOADS = ("large", "medium", "small")
WORKLOAD_COLORS = {"large": "#2E4A62", "medium": "#6F92B4", "small": "#BACFE3"}

RC = {
    "font.family": "serif",
    "font.serif": ["Times New Roman", "Times", "Nimbus Roman", "DejaVu Serif"],
    "mathtext.fontset": "stix",
    "font.size": 8, "axes.labelsize": 8, "axes.titlesize": 8,
    "xtick.labelsize": 7.5, "ytick.labelsize": 7.5, "legend.fontsize": 7.5,
    "axes.linewidth": 0.6, "axes.edgecolor": INK, "axes.labelcolor": INK, "axes.labelpad": 2.5,
    "axes.spines.top": False, "axes.spines.right": False,
    "xtick.color": INK, "ytick.color": INK, "xtick.direction": "out", "ytick.direction": "out",
    "xtick.major.width": 0.6, "ytick.major.width": 0.6, "xtick.minor.width": 0.45,
    "ytick.minor.width": 0.45, "xtick.major.size": 3.0, "ytick.major.size": 3.0,
    "xtick.minor.size": 1.8, "ytick.minor.size": 1.8, "xtick.major.pad": 2.0, "ytick.major.pad": 2.0,
    "lines.linewidth": 1.0, "lines.markersize": 4.0, "lines.markeredgewidth": 0.6,
    "legend.frameon": False, "legend.handlelength": 1.9, "legend.handletextpad": 0.5,
    "legend.borderaxespad": 0.3, "legend.labelspacing": 0.3, "legend.columnspacing": 1.3,
    "text.color": INK, "hatch.linewidth": 0.6,
    "pdf.fonttype": 42, "ps.fonttype": 42, "savefig.dpi": 600, "savefig.bbox": "tight",
    "savefig.pad_inches": 0.02, "figure.facecolor": "white", "axes.facecolor": "white",
}


def apply() -> None:
    plt.rcParams.update(RC)


def save(fig, out: Path, name: str) -> None:
    fig.savefig(out / f"{name}.pdf")
    fig.savefig(out / f"{name}.png", dpi=220)
    plt.close(fig)


def panel(ax, letter: str, x: float = -0.1, y: float = 1.03) -> None:
    ax.text(x, y, f"({letter})", transform=ax.transAxes, fontsize=8.5, va="bottom", ha="left")


def _box(ax, x, y, w, h, text, fc=PAPER, ec=INK, lw=0.8, fs=7.5, color=INK, weight="normal",
         hatch=None, round_=0.05):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={round_}",
                                fc=fc, ec=ec, lw=lw, hatch=hatch))
    if text:
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs, color=color,
                weight=weight, linespacing=1.15)


def _arrow(ax, p, q, color=INK, lw=1.1, ls="-", rad=0.0, head=7, shrink=1.5):
    ax.add_patch(FancyArrowPatch(p, q, arrowstyle=f"-|>,head_length={head / 18:.2f},head_width={head / 30:.2f}",
                                 connectionstyle=f"arc3,rad={rad}", color=color, lw=lw, ls=ls,
                                 shrinkA=shrink, shrinkB=shrink, mutation_scale=10))


# =========================================================================================
# rig
# =========================================================================================
def fig_rig(D: dict, host: dict, out: Path) -> None:
    W, H = PAGE_W, 2.3
    fig = plt.figure(figsize=(W, H * 0.96))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(0, H)
    ax.axis("off")
    # PC
    _box(ax, 0.04, 0.80, 1.30, 0.80, "", fc=PAPER, lw=0.8, round_=0.06)
    ax.text(0.69, 1.43, "Test PC", ha="center", va="center", fontsize=8.5, weight="bold")
    ax.text(0.69, 1.22, "Dell OptiPlex 7060", ha="center", va="center", fontsize=7.5)
    ax.text(0.69, 1.07, f"Windows 11 (build {host['windows']['build']})", ha="center", va="center",
            fontsize=7.5)
    ax.text(0.69, 0.92, "one USB 3.1 host controller", ha="center", va="center", fontsize=7.5)
    chains = {1: "1", 2: "2", 3: "3", 4: "4.1", 5: "4.2", 6: "4.3", 7: "4.4.1", 8: "4.4.2", 9: "4.4.3",
              10: "4.4.4"}
    chip_ports = [(1, 2, 3), (4, 5, 6), (7, 8, 9, 10)]
    pitch, bw, bh, pad, gap = 0.465, 0.42, 0.50, 0.06, 0.24
    hub_x0 = 1.62
    by_slot = {(d["hub"], d["port"]): d for d in D.values()}
    for hub, y0, root in (("A", 1.20, "HS11"), ("B", 0.06, "HS09")):
        hub_h = 1.02
        _box(ax, hub_x0, y0, W - hub_x0 - 0.03, hub_h, "", fc="white", lw=0.8, round_=0.06)
        ax.text(hub_x0 + 0.08, y0 + hub_h - 0.13, f"Hub {hub}", fontsize=8, weight="bold", va="center")
        ax.text(hub_x0 + 0.50, y0 + hub_h - 0.13, f"Sabrent HB-BU10, rear USB port {root} of the PC",
                fontsize=7.5, color=GRAY, va="center")
        ax.plot([1.34, hub_x0], [1.20 if hub == "A" else 1.20, y0 + 0.45], color=INK, lw=1.1,
                solid_capstyle="round")
        x = hub_x0 + 0.10
        for c, ports in enumerate(chip_ports):
            cw = len(ports) * pitch - (pitch - bw) + 2 * pad
            ax.add_patch(Rectangle((x, y0 + 0.08), cw, 0.70, fc="#F7F8FA", ec=MIST, lw=0.5))
            ax.text(x + 0.05, y0 + 0.70, f"hub chip {c + 1}", fontsize=7, color=GRAY, va="center")
            for j, p in enumerate(ports):
                d = by_slot[(hub, p)]
                st = d["set"]
                bx = x + pad + j * pitch
                fc = "white" if st == "A8U" else SET_COLORS[st]
                ax.add_patch(Rectangle((bx, y0 + 0.13), bw, bh, fc=fc, ec=SET_COLORS[st],
                                       lw=1.0 if st == "A8U" else 0.6, hatch="/////" if st == "A8U" else None))
                tc = "white" if st in ("A16", "S8") else INK
                bb = dict(fc="white", ec="none", pad=0.6) if st == "A8U" else None
                ax.text(bx + bw / 2, y0 + 0.49, d["id"], ha="center", va="center", fontsize=7.3, color=tc,
                        weight="normal" if d["out"] else "bold", bbox=bb)
                ax.text(bx + bw / 2, y0 + 0.26, f"{p} ({chains[p]})", ha="center", va="center", fontsize=6.6,
                        color=tc, bbox=bb)
            x += cw
            if c < 2:
                _arrow(ax, (x + 0.02, y0 + 0.43), (x + gap - 0.02, y0 + 0.43), color=GRAY, lw=0.8, head=5)
                x += gap
    handles = [Patch(fc=SET_COLORS["A16"], ec=SET_COLORS["A16"], label="ABLAZE 16 GB (346D)"),
               Patch(fc=SET_COLORS["A8"], ec=SET_COLORS["A8"], label="ABLAZE 8 GB (346D)"),
               Patch(fc="white", ec=SET_COLORS["A8"], hatch="/////", label="ABLAZE 8 GB (ABCD)"),
               Patch(fc=SET_COLORS["S8"], ec=SET_COLORS["S8"], label="SanDisk 8 GB (0781)")]
    ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.003, 0.02), fontsize=7.2,
              handlelength=1.4, handleheight=1.0, labelspacing=0.35, borderaxespad=0)
    save(fig, out, "fig_rig2")


# =========================================================================================
# cycle and failure handling
# =========================================================================================
def fig_cycle(out: Path) -> None:
    W, H = PAGE_W, 2.6
    fig = plt.figure(figsize=(W, H))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(0, H)
    ax.axis("off")
    bw, bh, y1 = 1.02, 0.46, 1.90
    xs = [0.06, 1.24, 2.42, 3.60, 4.78, 5.96]
    labels = ["Locate drive\nby identity file", "Plan file set\n(90 % of free space)",
              "Write\n(flush every file)", "Read back,\ncompare bytes", "Delete\n(free space returns)",
              "Log the cycle"]
    for i, (x, text) in enumerate(zip(xs, labels)):
        phase = i in (2, 3, 4)
        _box(ax, x, y1, bw, bh, text, fc=PHASE_FILL if phase else PAPER, ec="#2E4A62" if phase else INK, lw=0.9)
        if i < 5:
            _arrow(ax, (x + bw, y1 + bh / 2), (xs[i + 1], y1 + bh / 2))
    ytop = y1 + bh + 0.20
    ax.plot([xs[5] + bw / 2, xs[5] + bw / 2, xs[0] + bw / 2], [y1 + bh, ytop, ytop], color=INK, lw=1.1,
            solid_joinstyle="round")
    _arrow(ax, (xs[0] + bw / 2, ytop), (xs[0] + bw / 2, y1 + bh), shrink=0.0)
    ax.text((xs[0] + xs[5] + bw) / 2, ytop + 0.05, "next cycle (file sizes large, medium, and small in turn)",
            ha="center", va="bottom", fontsize=7.3, color=GRAY)
    yb = y1 - 0.09
    ax.plot([xs[2], xs[4] + bw], [yb, yb], color="#2E4A62", lw=0.8)
    for x in (xs[2], xs[4] + bw):
        ax.plot([x, x], [yb, yb + 0.05], color="#2E4A62", lw=0.8)
    ax.text(xs[2] + 0.12, yb - 0.05, "every 10 min and at each phase boundary: identity, sentinel, and raw exFAT checks",
            ha="left", va="top", fontsize=7.2, color="#2E4A62")
    y2, h2 = 0.70, 0.46
    retry, fail, recov, d2 = (0.06, 1.34), (1.78, 1.20), (3.36, 1.62), (5.36, 1.04)
    _box(ax, retry[0], y2, retry[1], h2, "Retry twice (5 s, 10 s);\ncleared: transient (D3)", fc="white", ec=FAIL)
    _box(ax, fail[0], y2, fail[1], h2, "Cycle failure\n(F1\u2013F4, F6)", fc="#F6DCD6", ec=FAIL)
    _box(ax, recov[0], y2, recov[1], h2, "Recovery protocol: re-plug,\nchecks, 64 MiB of fresh data",
         fc="white", ec=FAIL)
    _box(ax, d2[0], y2, d2[1], h2, "Intermittent\nfailure (D2)", fc="white", ec=INK)
    y3, h3 = 0.06, 0.40
    eol = (fail[0], fail[1])
    att = (recov[0], recov[1])
    _box(ax, eol[0], y3, eol[1], h3, "End of life", fc="#F6DCD6", ec=FAIL)
    _box(ax, att[0], y3, att[1], h3, "Attention: re-check on another port", fc="white", ec=FAIL)
    _box(ax, 5.15, y3, 1.95, h3, "Hub or host fault (F5): three drives\nof one hub lost in 30 s, not counted",
         fc="white", ec=GRAY, fs=7.2)
    # arrows of the failure path
    _arrow(ax, (xs[2] + 0.22, y1), (retry[0] + retry[1] * 0.72, y2 + h2), color=FAIL, ls=(0, (3, 2)), rad=0.08)
    ax.text(2.30, 1.40, "error or mismatch", fontsize=7.2, color=FAIL, ha="left", va="center")
    _arrow(ax, (retry[0] + retry[1], y2 + h2 / 2), (fail[0], y2 + h2 / 2), color=FAIL)
    ax.text((retry[0] + retry[1] + fail[0]) / 2, y2 + h2 / 2 + 0.06, "persists", fontsize=7.0, color=FAIL,
            ha="center", va="bottom")
    _arrow(ax, (fail[0] + fail[1], y2 + h2 / 2), (recov[0], y2 + h2 / 2), color=FAIL)
    _arrow(ax, (recov[0] + recov[1], y2 + h2 / 2), (d2[0], y2 + h2 / 2), color=INK)
    ax.text((recov[0] + recov[1] + d2[0]) / 2, y2 + h2 / 2 + 0.06, "passes", fontsize=7.0, ha="center",
            va="bottom")
    _arrow(ax, (6.20, y2 + h2), (6.20, y1), color=INK)
    _arrow(ax, (att[0] + att[1] / 2, y2), (att[0] + att[1] / 2, y3 + h3), color=FAIL)
    ax.text(att[0] + att[1] / 2 + 0.07, (y2 + y3 + h3) / 2, "fails", fontsize=7.0, color=FAIL, ha="left",
            va="center")
    _arrow(ax, (eol[0] + eol[1] / 2, y2), (eol[0] + eol[1] / 2, y3 + h3), color=FAIL)
    ax.text(eol[0] + eol[1] / 2 + 0.07, (y2 + y3 + h3) / 2, "3rd in 10 cycles", fontsize=7.0, color=FAIL,
            ha="left", va="center")
    save(fig, out, "fig_cycle2")


# =========================================================================================
# timeline of run 2
# =========================================================================================
def _batch1_panel(ax1, batch1: dict) -> None:
    rows1 = list(reversed(batch1["rows"]))
    xmax = batch1["xmax"]
    for i, r in enumerate(rows1):
        for x0, x1, w, failed in r["cycles"]:
            ax1.add_patch(Rectangle((x0, i - 0.34), max(x1 - x0, 0.03), 0.68,
                                    fc=FAIL if failed else WORKLOAD_COLORS[w], ec="white", lw=0.25, zorder=3))
        if r["cut"]:
            a, b = r["cut"]
            ax1.add_patch(Rectangle((a, i - 0.34), b - a, 0.68, fc="white", ec=MIST, lw=0.5, hatch="//////",
                                    zorder=2))
        if r["eol"]:
            ax1.plot([r["cycles"][-1][1]], [i], marker="X", color=FAIL, ms=5.2, mec="white", mew=0.4, zorder=5)
        ax1.text(xmax * 1.0125, i, f"{r['n']}", fontsize=7.3, va="center", ha="left")
    ax1.text(xmax * 1.0125, len(rows1) - 0.25, "cycles", fontsize=7.3, va="bottom", ha="left", color=GRAY)
    ax1.set_yticks(range(len(rows1)))
    ax1.set_yticklabels([f"{r['id']} ({r['port']})" for r in rows1], fontsize=7.3)
    ax1.set_ylim(-0.7, len(rows1) - 0.3)
    ax1.set_xlim(0, xmax)
    ax1.set_xticks(range(0, int(xmax) + 1, 3))
    ax1.set_xlabel("Hours on test", labelpad=1.5)
    ax1.tick_params(axis="y", length=0)
    ax1.spines["left"].set_visible(False)
    ax1.grid(axis="x", color=GRID, lw=0.5, zorder=0)


def fig_timeline(D: dict, r2: dict, order: list[str], out: Path, parse, local, batch1: dict | None = None) -> None:
    start, fault, back = r2["start"], r2["fault"], r2["back"]
    hrs = lambda dt: (dt - start).total_seconds() / 3600  # noqa: E731
    fig = plt.figure(figsize=(PAGE_W, 5.55))
    outer = fig.add_gridspec(2, 1, height_ratios=[1.55, 4.75], hspace=0.30)
    inner = outer[1].subgridspec(2, 1, height_ratios=[3.7, 1.0], hspace=0.10)
    ax1 = fig.add_subplot(outer[0])
    ax = fig.add_subplot(inner[0])
    ax2 = fig.add_subplot(inner[1], sharex=ax)
    plt.setp(ax.get_xticklabels(), visible=False)
    _batch1_panel(ax1, batch1)
    rows = list(reversed(order))
    ypos = {k: i for i, k in enumerate(rows)}
    for k in rows:
        d = D[k]
        y = ypos[k]
        for r in d["real"]:
            x0, x1 = hrs(r["t0"]), hrs(r["t1"])
            color = FAIL if r["failed"] else WORKLOAD_COLORS[r["workload"]]
            ax.add_patch(Rectangle((x0, y - 0.34), max(x1 - x0, 0.06), 0.68, fc=color, ec="white", lw=0.25,
                                   zorder=3))
        for e in d["interrupts"]:
            t_int = parse(e["time"])
            before = [r["t1"] for r in d["real"] if r["t1"] <= t_int]
            t_s = max(before) if before else d["started"]
            ax.add_patch(Rectangle((hrs(t_s), y - 0.34), hrs(t_int) - hrs(t_s), 0.68, fc="white", ec=MIST,
                                   lw=0.5, hatch="//////", zorder=2))
        if d["eol"]:
            xe = d["eol"]["hours"]
            ax.plot([xe], [y], marker="X", color=FAIL, ms=5.2, mec="white", mew=0.4, zorder=5)

        ax.text(121.2, y, f"{len(d['real'])}", fontsize=7.3, va="center", ha="left")
    # one label per block of drives held out after the fault
    blocks, cur = [], []
    for k in rows:
        if D[k]["out"]:
            cur.append(ypos[k])
        elif cur:
            blocks.append(cur)
            cur = []
    if cur:
        blocks.append(cur)
    for b in blocks:
        yc = (min(b) + max(b)) / 2
        ax.plot([hrs(fault) + 0.8, hrs(fault) + 0.8], [min(b) - 0.3, max(b) + 0.3], color=GRAY, lw=0.6)
        ax.text(hrs(fault) + 2.0, yc, "held out after the host fault" if len(b) > 1 else "held out",
                fontsize=7.3, color=GRAY, va="center")
    ax.text(121.2, len(rows) - 0.25, "cycles", fontsize=7.3, va="bottom", ha="left", color=GRAY)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([f"{k} ({D[k]['hub']}{D[k]['port']})" for k in rows], fontsize=7.3)
    ax.set_ylim(-0.7, len(rows) - 0.3)
    ax.tick_params(axis="y", length=0)
    ax.spines["left"].set_visible(False)
    for a in (ax, ax2):
        a.axvspan(hrs(fault), hrs(back), color=FAIL, alpha=0.16, lw=0, zorder=1)
        a.axvline(hrs(fault), color=FAIL, lw=0.8, ls=(0, (3, 2)), zorder=4)
    ax.grid(axis="x", color=GRID, lw=0.5, zorder=0)
    handles = [Patch(fc=WORKLOAD_COLORS[w], ec=WORKLOAD_COLORS[w], label=f"{w} files") for w in WORKLOADS]
    handles += [Patch(fc=FAIL, ec=FAIL, label="failed cycle"),
                Patch(fc="white", ec=MIST, hatch="//////", label="cut short, not counted"),
                Line2D([], [], ls="none", marker="X", color=FAIL, ms=5.2, mec="white", mew=0.4, label="end of life"),
                Line2D([], [], color=FAIL, lw=0.8, ls=(0, (3, 2)),
                       label=f"host fault ({local(fault)}\u2013{local(back)})")]
    ax1.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.47, 1.02), ncol=7, fontsize=7.2,
               handlelength=1.3, columnspacing=0.9)
    panel(ax1, "a", x=-0.115, y=1.0)
    panel(ax, "b", x=-0.115, y=1.0)
    hub = r2["hub"]
    for h, color, ls in (("A", INK, "-"), ("B", "#7F7F7F", "-")):
        t = np.array([hrs(parse(r["time"])) for r in hub if r["hub"] == h])
        v = np.array([float(r["mbps_total"]) for r in hub if r["hub"] == h])
        bins = np.arange(0, 120.25, 0.25)
        idx = np.digitize(t, bins)
        mt = [bins[i - 1] + 0.125 for i in range(1, len(bins)) if np.any(idx == i)]
        mv = [float(np.median(v[idx == i])) for i in range(1, len(bins)) if np.any(idx == i)]
        ax2.plot(mt, mv, color=color, lw=0.7, ls=ls, label=f"hub {h}")
    ax2.set_ylabel("Traffic (MB/s)")
    ax2.set_ylim(0, 50)
    ax2.set_yticks([0, 20, 40])
    ax2.grid(axis="y", color=GRID, lw=0.5)
    ax2.legend(loc="upper right", ncol=2, fontsize=7.3, bbox_to_anchor=(1.0, 1.12))
    ax2.set_xlim(0, 120)
    ax2.set_xticks(range(0, 121, 12))
    ax2.set_xlabel("Hours on test")
    panel(ax2, "c", x=-0.115, y=0.98)
    save(fig, out, "fig_timeline2")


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
        ax.plot(xs, ys, color=color, lw=1.2, ls=SET_LINES[name], drawstyle="default",
                label=f"{SET_LABELS[name]}, $n$ = {len(items)}")
        for t in sorted({t for _, t, dd in items if not dd}):
            r_at = 1.0
            for row in km[name]:
                if row["time"] <= t:
                    r_at = row["R"]
            ax.plot([t], [r_at], ls="none", marker=SET_MARKERS[name], ms=4.2, mec=color, mew=0.9,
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
    save(fig, out, "fig_km2")


def fig_weibull(sets: dict, fits: dict, out: Path, johnson_ranks) -> None:
    fig, ax = plt.subplots(figsize=(COLUMN_W, 2.5))
    yt = lambda F: np.log(-np.log1p(-np.clip(np.asarray(F, float), 1e-9, 1 - 1e-12)))  # noqa: E731
    for name in ("A16", "A8"):
        items = sets[name]
        pts = johnson_ranks([x[1] for x in items], [x[2] for x in items])
        color = SET_COLORS[name]
        f = fits[name]
        xx = np.logspace(np.log10(1.5), np.log10(60), 100)
        ax.plot(xx, yt(1 - np.exp(-(xx / f["scale"]) ** f["shape"])), color=color, lw=1.2, ls=SET_LINES[name],
                label=fr"{SET_LABELS[name]}: $\hat\gamma$ = {f['shape']:.2f}, $\hat\theta$ = {f['scale']:.1f}")
        ax.plot([p[0] for p in pts], yt([p[1] for p in pts]), ls="none", marker=SET_MARKERS[name], ms=4.8,
                mfc=color, mec="white", mew=0.5, zorder=4)
    ax.set_xscale("log")
    ax.set_xlim(1.5, 60)
    ax.set_xticks([2, 3, 5, 10, 20, 50])
    ax.set_xticklabels(["2", "3", "5", "10", "20", "50"])
    probs = [0.02, 0.05, 0.1, 0.2, 0.4, 0.632, 0.9, 0.99]
    ax.set_yticks(yt(probs))
    ax.set_yticklabels([f"{100 * p:g}" for p in probs])
    ax.set_ylim(yt(0.015), yt(0.995))
    ax.set_xlabel("Cycles to first failure")
    ax.set_ylabel("Unreliability $F(t)$ (%)")
    ax.grid(color=GRID, lw=0.5)
    ax.legend(loc="lower center", bbox_to_anchor=(0.45, 1.0), ncol=1, fontsize=7.2, handlelength=2.4)
    save(fig, out, "fig_weibull2")


# =========================================================================================
# degradation
# =========================================================================================
DRIVE_STYLE = {
    "A16-03": dict(color=SET_COLORS["A16"], ls="-", marker="^", mfc=SET_COLORS["A16"]),
    "A16-10": dict(color=SET_COLORS["A16"], ls="--", marker="v", mfc=SET_COLORS["A16"]),
    "A8-14": dict(color=SET_COLORS["A8"], ls="-", marker="s", mfc=SET_COLORS["A8"]),
    "A8-06": dict(color=SET_COLORS["A8"], ls=":", marker="D", mfc="white"),
    "A8-10": dict(color=SET_COLORS["A8"], ls=":", marker="o", mfc="white"),
}


def fig_degradation(D: dict, paths: dict, order5: list[str], out: Path) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(PAGE_W, 2.1), sharey=True, gridspec_kw=dict(wspace=0.12))
    for i, (ax, w) in enumerate(zip(axes, WORKLOADS)):
        for k in order5:
            if w not in paths[k]:
                continue
            st = DRIVE_STYLE[k]
            pts = paths[k][w]
            ks = [p[0] for p in pts if not p[3]]
            ys = [p[2] for p in pts if not p[3]]
            ax.plot(ks, ys, color=st["color"], ls=st["ls"], lw=0.8, marker=st["marker"], ms=3.0,
                    mfc=st["mfc"], mec=st["color"], mew=0.6)
            fk = [p[0] for p in pts if p[3]]
            fy = [p[2] for p in pts if p[3]]
            ax.plot(fk, fy, ls="none", marker="x", color=FAIL, ms=5.0, mew=1.2, zorder=5)
        ax.axhline(0.5, color=FAIL, lw=0.8, ls=(0, (4, 2)))
        ax.set_xlabel("Cycle")
        ax.set_ylim(0, 1.5)
        ax.set_xscale("log")
        ax.set_xlim(1.7, 260)
        ax.set_xticks([2, 5, 10, 20, 50, 100, 200])
        ax.set_xticklabels(["2", "5", "10", "20", "50", "100", "200"])
        ax.grid(color=GRID, lw=0.5)
        ax.text(0.5, -0.29, f"({'abc'[i]}) {w.capitalize()} files", transform=ax.transAxes, ha="center",
                va="top", fontsize=8)
    axes[0].set_ylabel("Write throughput / baseline")
    handles = [Line2D([], [], color=DRIVE_STYLE[k]["color"], ls=DRIVE_STYLE[k]["ls"], lw=0.8,
                      marker=DRIVE_STYLE[k]["marker"], ms=3.6, mfc=DRIVE_STYLE[k]["mfc"],
                      mec=DRIVE_STYLE[k]["color"], label=k) for k in order5]
    handles += [Line2D([], [], ls="none", marker="x", color=FAIL, ms=5, mew=1.2, label="failed cycle"),
                Line2D([], [], ls=(0, (4, 2)), color=FAIL, lw=0.8, label="D1 threshold")]
    fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, 1.07), ncol=7, fontsize=7.3,
               handlelength=2.2, columnspacing=1.1)
    save(fig, out, "fig_degradation2")


# =========================================================================================
# damaged file-system records (raw reads of run 1, lost-file lists of run 2)
# =========================================================================================
def fig_signature(forensics_json: Path, run1_missing: dict, run2_lost: list[dict], out: Path) -> None:
    data = json.loads(forensics_json.read_text(encoding="utf-8"))["drives"]
    fig = plt.figure(figsize=(PAGE_W, 2.6))
    gs = fig.add_gridspec(1, 2, width_ratios=[1.3, 1.0], wspace=0.40)
    ax = fig.add_subplot(gs[0])
    colors = {"deleted": "#D5D5D5", "random": FAIL, "in use": INK, "unused": "white", "lost": "white"}
    rows = []
    for d in ("A16-02", "A16-01"):
        info = next(iter(data[d]["dirs"].values()))
        rows.append((f"Batch 1, {d}", info["runs"], run1_missing[d], "raw"))
    for item in sorted(run2_lost, key=lambda f: (f["last_index"], f["drive"], f["cycle"])):
        a = 96 * item["first_index"]
        b = 96 * (item["last_index"] + 1)
        runs = [dict(kind="deleted", start=0, end=a), dict(kind="lost", start=a, end=b)]
        if b < 24576:
            runs.append(dict(kind="deleted", start=b, end=24576))
        runs.append(dict(kind="unused", start=24576, end=32768))
        rows.append((f"Batch 2, {item['drive']}, cycle {item['cycle']}", runs, item["missing"], "list"))
    for y, (label, runs, lost, how) in enumerate(rows):
        for r in runs:
            a, w = r["start"] / 1024, (r["end"] - r["start"]) / 1024
            if r["kind"] == "in use" and w < 0.3:
                a, w = a + w / 2 - 0.15, 0.3
            if r["kind"] == "lost":
                ax.barh(y, w, left=a, height=0.58, color="white", edgecolor=FAIL, hatch="//////", lw=0.8,
                        zorder=2)
            else:
                ax.barh(y, w, left=a, height=0.58, color=colors[r["kind"]],
                        edgecolor=MIST if r["kind"] == "unused" else "none", lw=0.5,
                        zorder=3 if r["kind"] == "in use" else 2)
        ax.text(32.6, y, f"{lost}", ha="left", va="center", fontsize=7.5)
    ax.text(32.6, -0.75, "files lost", ha="left", va="center", fontsize=7.3, color=GRAY)
    ax.axvline(8, color=INK, lw=0.7, ls=(0, (3, 2)), zorder=4)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([r[0] for r in rows], fontsize=7.3)
    ax.set_ylim(len(rows) - 0.4, -1.15)
    ax.set_xlim(0, 32)
    ax.set_xticks([0, 8, 16, 24, 32])
    ax.set_xlabel("Offset in the 32 KiB directory cluster of the folder (KiB)")
    for side in ("left", "top", "right"):
        ax.spines[side].set_visible(False)
    ax.tick_params(axis="y", length=0)
    handles = [Patch(fc=colors["deleted"], ec=colors["deleted"], label="entries deleted"),
               Patch(fc=FAIL, ec=FAIL, label="random bytes (raw read)"),
               Patch(fc="white", ec=FAIL, hatch="//////", label="entries lost (file list)"),
               Patch(fc=INK, ec=INK, label="entries left in use"),
               Patch(fc="white", ec=MIST, label="unused")]
    ax.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.42, 1.0), ncol=3, fontsize=7.0,
              handlelength=1.3, columnspacing=0.9)
    panel(ax, "a", x=-0.52, y=1.0)
    # (b) bits flipped in the first clusters of the failed 8 GB drives of run 1
    bx = fig.add_subplot(gs[1])
    roles = ["bitmap", "up-case table", "root folder", "Windows folder", "Windows file", "Windows file",
             "identity file", "test folder"]
    shades = {"A8-03": ("#E3B26F", "s", "--"), "A8-04": ("#8A4F17", "D", "-"), "A8-02": ("#D9973F", "o", ":")}
    ends = []
    for d in ("A8-03", "A8-04", "A8-02"):
        rows_b = data[d]["first_clusters"]
        xs = [i for i, r in enumerate(rows_b) if r["known_bits"]]
        ys = [100 * rows_b[i]["wrong_bits"] / rows_b[i]["known_bits"] for i in xs]
        c, m, ls = shades[d]
        bx.plot(xs, ys, marker=m, ms=3.8, lw=1.0, ls=ls, color=c, mec="white", mew=0.4, zorder=3)
        ends.append([ys[-1], f"{d}: {100 * data[d]['first_clusters_flip']:.0f} %", c])
    for k, item in enumerate(sorted(ends)):
        if k and item[0] - prev < 1.9:
            item[0] = prev + 1.9
        prev = item[0]
        bx.text(len(roles) - 0.72, item[0], item[1], va="center", ha="left", fontsize=7.3)
    bx.plot(range(len(roles)), [0.25] * len(roles), color=MIST, lw=1.0, zorder=2)
    bx.text(len(roles) - 1, 1.2, "other five drives: 0 %", va="bottom", ha="right", fontsize=7.3, color=GRAY)
    bx.set_xticks(range(len(roles)))
    bx.set_xticklabels(roles, fontsize=7.2, rotation=35, ha="right", rotation_mode="anchor")
    bx.set_xlim(-0.4, len(roles) - 0.6)
    bx.set_ylim(0, 30)
    bx.set_ylabel("Bits flipped (%)")
    bx.grid(axis="y", color=GRID, lw=0.5)
    panel(bx, "b", x=-0.2, y=1.0)
    save(fig, out, "fig_signature")
