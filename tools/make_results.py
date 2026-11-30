#!/usr/bin/env python3
"""Numbers, tables and figures of the final report from the records of run 2.

Run 2 (campaign ``fall2026b``): 20 drives on two 10-port hubs, 120 hours, 20-25 Nov 2026.
Inputs: the export of the rig, unpacked into ``data/run2_fall2026b/fall2026b``, and the
per-drive results of run 1 (``../Project/results/drives.csv``, written by the run-1 tools).
Output: ``../Project/results2/`` (``numbers.tex``, ``tab_*.tex``, ``fig_*.pdf``, a recoded
life table as CSV).

    python3 tools/make_results.py

At 3.2 h a host-side USB fault took all 20 drives off the bus for about 12 minutes. The rig
resumed five of them and held the other 15 out of the test. Those 15 are censored at the
cycles they had completed (F5, not counted); the F3 records the rig wrote for them are not
failures of the drives.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Patch, Rectangle  # noqa: E402
from scipy import optimize, special, stats  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _load_figures():
    import importlib.util
    spec = importlib.util.spec_from_file_location("report_figures", Path(__file__).with_name("report_figures.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
WORKLOADS = ("large", "medium", "small")
ROTATION = WORKLOADS
LOCAL = timezone(timedelta(hours=-5))  # EST, the time zone of the lab in November
LEVEL = 0.90

# -- figure style (the visual system of the test plan and the run-1 report) ---------------
COLUMN_W, PAGE_W = 3.5, 7.16
INK, GRAY, MIST, GRID = "#222222", "#6F6F6F", "#B9B9B9", "#E4E7EB"
FAIL = "#C4452F"
SET_COLORS = {"S8": "#3A76B8", "A8": "#D9973F", "A8U": "#D9973F", "A16": "#8A4F17"}
SET_MARKERS = {"S8": "o", "A8": "s", "A8U": "s", "A16": "^"}
SET_LABELS = {"S8": "SanDisk 8 GB", "A8": "ABLAZE 8 GB (346D)", "A8U": "ABLAZE 8 GB (ABCD)",
              "A16": "ABLAZE 16 GB"}
WORKLOAD_COLORS = {"small": "#86BBA8", "medium": "#3E8C74", "large": "#1B5546"}
RC = {
    "font.family": "sans-serif",
    "font.sans-serif": ["Arial", "Helvetica", "Liberation Sans", "DejaVu Sans"],
    "font.size": 7, "axes.labelsize": 7, "axes.titlesize": 7,
    "xtick.labelsize": 6.5, "ytick.labelsize": 6.5, "legend.fontsize": 6.5,
    "axes.linewidth": 0.6, "axes.edgecolor": INK, "axes.labelcolor": INK, "axes.labelpad": 2.5,
    "axes.spines.top": False, "axes.spines.right": False,
    "xtick.color": INK, "ytick.color": INK, "xtick.major.width": 0.6, "ytick.major.width": 0.6,
    "xtick.major.size": 2.6, "ytick.major.size": 2.6, "xtick.minor.size": 1.5,
    "ytick.minor.size": 1.5, "xtick.major.pad": 2.0, "ytick.major.pad": 2.0,
    "lines.linewidth": 1.1, "lines.markersize": 3.2, "lines.markeredgewidth": 0.6,
    "legend.frameon": False, "legend.handlelength": 1.6, "legend.handletextpad": 0.5,
    "legend.borderaxespad": 0.3, "legend.labelspacing": 0.35, "text.color": INK,
    "pdf.fonttype": 42, "ps.fonttype": 42, "savefig.dpi": 600, "savefig.bbox": "tight",
    "savefig.pad_inches": 0.02, "figure.facecolor": "white", "axes.facecolor": "white",
}


# =========================================================================================
# helpers
# =========================================================================================
def parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts)


def read_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def workload_of(cycle: int) -> str:
    return ROTATION[(cycle - 1) % 3]


def fmt_int(n: int) -> str:
    """12345 -> 12{,}345 (LaTeX thousands separator)."""
    return f"{int(n):,}".replace(",", "{,}")


def fmt(x: float, nd: int = 1) -> str:
    return f"{x:.{nd}f}"


def fmt_sig(x: float, sig: int = 2) -> str:
    """Two significant digits for interval ends and lives (no exponent for normal sizes)."""
    if x == 0 or not math.isfinite(x):
        return "--" if not math.isfinite(x) else "0"
    digits = max(0, sig - 1 - int(math.floor(math.log10(abs(x)))))
    return fmt_int(round(x)) if digits == 0 and abs(x) >= 1000 else f"{x:.{digits}f}"


def sci_tex(x: float, nd: int = 1) -> str:
    m, e = f"{x:.{nd}e}".split("e")
    return f"{m} \\times 10^{{{int(e)}}}"


# =========================================================================================
# life-data methods (Kaplan-Meier, Weibull MLE with censoring, Weibayes, median ranks)
# =========================================================================================
def kaplan_meier(times, events, level=LEVEL):
    t = np.asarray(times, float)
    d = np.asarray(events, bool)
    z = stats.norm.ppf(0.5 + level / 2)
    rows, surv, green = [], 1.0, 0.0
    for time in np.unique(t[d]):
        at_risk = int(np.sum(t >= time))
        deaths = int(np.sum((t == time) & d))
        surv *= 1.0 - deaths / at_risk
        if at_risk > deaths:
            green += deaths / (at_risk * (at_risk - deaths))
        if 0.0 < surv < 1.0:
            half = z * math.sqrt(green) / abs(math.log(surv))
            lo, hi = surv ** math.exp(half), surv ** math.exp(-half)
        else:
            lo = hi = surv
        rows.append(dict(time=float(time), at_risk=at_risk, failures=deaths, R=surv, lo=lo, hi=hi))
    return rows


def weibull_loglik(t, d, shape, scale):
    z = (t / scale) ** shape
    logf = np.log(shape / scale) + (shape - 1) * np.log(t / scale) - z
    return float(np.sum(np.where(d, logf, -z)))


def fit_weibull(times, events):
    """Weibull MLE with right censoring; Wald intervals on the log scale (90 %)."""
    t = np.asarray(times, float)
    d = np.asarray(events, bool)
    r = int(d.sum())
    ref = math.exp(float(np.mean(np.log(t))))
    u = t / ref
    lu = np.log(u)
    mean_fail = lu[d].mean()

    def profile(g):
        w = np.exp(g * lu - np.max(g * lu))
        return float(np.sum(w * lu) / np.sum(w) - 1 / g - mean_fail)

    shape = optimize.brentq(profile, 1e-3, 1e3, xtol=1e-12)
    scale = ref * (np.sum(u ** shape) / r) ** (1 / shape)

    def negll(x):
        return -weibull_loglik(t, d, math.exp(x[1]), math.exp(x[0]))

    x0 = np.array([math.log(scale), math.log(shape)])
    step, k = 1e-4, 2
    hess = np.zeros((k, k))
    for i in range(k):
        for j in range(i, k):
            ei, ej = np.eye(k)[i] * step, np.eye(k)[j] * step
            hess[i, j] = hess[j, i] = (negll(x0 + ei + ej) - negll(x0 + ei - ej)
                                       - negll(x0 - ei + ej) + negll(x0 - ei - ej)) / (4 * step ** 2)
    cov = np.linalg.inv(hess)
    zq = stats.norm.ppf(0.5 + LEVEL / 2)

    def wald(est, var):
        half = zq * math.sqrt(var)
        return est * math.exp(-half), est * math.exp(half)

    b10 = scale * (-math.log(0.9)) ** (1 / shape)
    w = math.log(-math.log(0.9))
    grad = np.array([1.0, -w / shape])
    return dict(n=len(t), r=r, shape=shape, scale=scale,
                shape_ci=wald(shape, cov[1, 1]), scale_ci=wald(scale, cov[0, 0]),
                mttf=scale * special.gamma(1 + 1 / shape), b10=b10,
                b10_ci=wald(b10, float(grad @ cov @ grad)),
                loglik=weibull_loglik(t, d, shape, scale))


def weibayes(times, events, shape, level=LEVEL):
    t = np.asarray(times, float)
    r = int(np.sum(events))
    return float((2 * np.sum(t ** shape) / stats.chi2.ppf(level, 2 * r + 2)) ** (1 / shape))


def johnson_ranks(times, events):
    """Bernard's median ranks with Johnson's adjusted order numbers (suspensions)."""
    t = np.asarray(times, float)
    d = np.asarray(events, bool)
    order = np.lexsort((~d, t))
    t, d = t[order], d[order]
    n, prev, rows = len(t), 0.0, []
    for i, (time, failed) in enumerate(zip(t, d)):
        if not failed:
            continue
        reverse_rank = n - i
        inc = (n + 1 - prev) / (1 + reverse_rank)
        prev += inc
        rows.append((float(time), (prev - 0.3) / (n + 0.4)))
    return rows


def upper_bound(x: int, n: int, conf: float = 0.95) -> float:
    """Exact one-sided upper confidence bound on a binomial proportion."""
    return 1.0 if x >= n else float(stats.beta.ppf(conf, x + 1, n - x))


# =========================================================================================
# loading
# =========================================================================================
def load_run2(data: Path) -> dict:
    run = json.loads((data / "run.json").read_text())
    start, stop = parse(run["started_at"]), parse(run["stop_at"])
    life = {r["drive"]: r for r in read_csv(data / "life_table.csv")}
    inv = json.loads((data / "host" / "inventory.json").read_text())
    vid = {}
    for disk in inv["disks"]:
        for vol in disk.get("volumes", []):
            if vol.get("label"):
                vid[vol["label"]] = disk["vid_pid"]

    drives: dict[str, dict] = {}
    lost_at, back_at, attention = [], [], {}
    for drv, lrow in life.items():
        ddir = data / "drives" / drv
        cycles = read_csv(ddir / "cycles.csv")
        events = read_jsonl(ddir / "events.jsonl")
        for e in events:
            det = e.get("detail") or {}
            if e["type"] == "hub_event":
                lost_at.append(parse(det["lost_at"]))
            elif e["type"] == "note" and "drive back after the hub event" in det.get("text", ""):
                back_at.append((drv, parse(e["time"])))
            elif e["type"] == "attention":
                attention[drv] = parse(e["time"])
        sentinel = read_csv(ddir / "sentinel.csv")
        drives[drv] = dict(id=drv, group=lrow["group"], hub=lrow["hub"], port=int(lrow["port"]),
                           chain=lrow["port_chain"], vid=vid.get(drv, ""), life=lrow,
                           cycles=cycles, events=events, sentinel=sentinel)

    fault = min(lost_at)
    out = sorted(attention)
    for drv in out:  # every drive held out must have been lost in the host fault
        f3 = [e for e in drives[drv]["events"] if e["type"] == "cycle_failure"]
        assert len(f3) == 1 and f3[0]["code"] == "F3", drv
        assert "after the hub event" in json.dumps(f3[0]["detail"]), drv

    for drv, d in drives.items():
        d["set"] = ("A8U" if d["vid"] == "ABCD:1234" else "A8") if d["group"] == "A8" else d["group"]
        real = [r for r in d["cycles"] if not (drv in out and r["code"] == "F3")]
        for r in real:
            r["k"] = int(r["cycle"])
            r["t0"], r["t1"] = parse(r["started_at"]), parse(r["ended_at"])
            r["failed"] = r["outcome"] != "pass"
        d["real"] = real
        d["passes"] = [r for r in real if not r["failed"]]
        d["fails"] = [r for r in real if r["failed"]]
        d["out"] = drv in out
        lrow = d["life"]
        if d["out"]:
            d["status"] = "out"
            d["t"], d["delta"] = len(d["passes"]), False
            d["hours"] = (fault - start).total_seconds() / 3600
        else:
            assert int(lrow["cycles_done"]) == len(real), drv
            d["status"] = "failed" if lrow["status"] == "failed" else "censored"
            d["hours"] = 120.0
            if d["fails"]:
                d["t"], d["delta"] = d["fails"][0]["k"], True
            else:
                d["t"], d["delta"] = len(real), False
        d["first"] = None
        if d["fails"]:
            f = d["fails"][0]
            d["first"] = dict(cycle=f["k"], workload=f["workload"], hours=float(lrow["first_failure_hours"]),
                              fdw=float(lrow["first_failure_fdw"]),
                              file_ops=int(lrow["first_failure_file_ops"]))
        d["eol"] = None
        for e in d["events"]:
            if e["type"] == "hard_failure":
                d["eol"] = dict(cycle=int(e["cycle"]), hours=(parse(e["time"]) - start).total_seconds() / 3600,
                                reason=e["detail"].get("reason", ""))
        d["fdw"] = float(lrow["fdw"])
        d["tb"] = int(lrow["bytes_written"]) / 1e12
        d["tb_read"] = int(lrow["bytes_read"]) / 1e12
        d["usable"] = int(lrow["usable_bytes"])
        d["recoveries"] = sum(1 for e in d["events"] if e["type"] == "recovered")
        d["transients"] = int(lrow["transients"])
        d["slow"] = [e for e in d["events"] if e["type"] == "slow"]
        d["interrupts"] = [e for e in d["events"] if e["type"] == "interrupted"]
        d["started"] = next(parse(e["time"]) for e in d["events"] if e["type"] == "started")

    hub = read_csv(data / "host" / "hub_load.csv")
    temps = read_csv(data / "host" / "temperature.csv")
    host_info = json.loads((data / "host" / "host_info.json").read_text())
    selftest = json.loads((data / "host" / "selftest.json").read_text())
    plan = json.loads((data / "plan.json").read_text())
    return dict(start=start, stop=stop, fault=fault, back=min(t for _, t in back_at),
                back_last=max(t for _, t in back_at), giveup=max(attention.values()),
                out=out, drives=drives, hub=hub, temps=temps, host=host_info, selftest=selftest,
                plan=plan, run=run)


def load_run1(results: Path) -> list[dict]:
    rows = []
    for r in read_csv(results / "drives.csv"):
        fail_k = int(r["t_hard"]) if r["hard_failed"] == "True" else None
        counts = {w: int(r[f"n_{w}"] or 0) for w in WORKLOADS}  # passing cycles per workload
        fails = Counter()
        if fail_k is not None:
            fails[workload_of(fail_k)] += 1
        rows.append(dict(id=r["drive_id"], group=r["group"], t=int(r["t_hard"]),
                         delta=r["hard_failed"] == "True", fdw=float(r["full_drive_writes"]),
                         cycles=int(r["cycles"]), passes=counts, fails=fails, port=r["port"],
                         tb=float(r["tb_written"]), hours=float(r["hours"]),
                         missing=int(r["files_missing"] or 0)))
    return rows


# =========================================================================================
# analysis
# =========================================================================================
def life_sets(r2: dict, r1: list[dict]) -> dict[str, list[tuple[str, float, bool]]]:
    """Cycles to the first cycle failure, both runs; the same two SanDisk drives add up."""
    sets: dict[str, list] = defaultdict(list)
    for d in r1:
        if d["group"] in ("A16", "A8"):
            sets[d["group"]].append((d["id"], d["t"], d["delta"]))
    for d in r2["drives"].values():
        if d["set"] in ("A16", "A8", "A8U"):
            sets[d["set"]].append((d["id"], d["t"], d["delta"]))
    r1_s8 = {d["id"]: d for d in r1 if d["group"] == "S8"}
    for drv in ("S8-01", "S8-02"):
        d2 = r2["drives"][drv]
        sets["S8"].append((drv, r1_s8[drv]["t"] + d2["t"], False))
    sets["ABLAZE"] = sets["A16"] + sets["A8"]
    return dict(sets)


def per_workload(r2: dict, r1: list[dict]) -> dict:
    """Failed cycles / cycles run, by run, set and workload."""
    table = {}
    for grp in ("A16", "A8", "S8"):
        n, x = Counter(), Counter()
        for d in r1:
            if d["group"] != grp:
                continue
            for w in WORKLOADS:
                n[w] += d["passes"][w] + d["fails"][w]
                x[w] += d["fails"][w]
        table[("1", grp)] = (n, x)
    for st in ("A16", "A8", "A8U", "S8"):
        n, x = Counter(), Counter()
        for d in r2["drives"].values():
            if d["set"] != st:
                continue
            for r in d["real"]:
                n[r["workload"]] += 1
                x[r["workload"]] += int(r["failed"])
        table[("2", st)] = (n, x)
    return table


def baseline_paths(d: dict, after: datetime) -> dict[str, list[tuple[int, float, float]]]:
    """Per workload: (cycle, write MB/s, ratio to the baseline) of the passing cycles that
    started after the host fault; baseline = median of the first two."""
    out = {}
    for w in WORKLOADS:
        rows = [r for r in d["real"] if r["workload"] == w and r["t0"] >= after]
        passing = [r for r in rows if not r["failed"]]
        if len(passing) < 3:
            continue
        base = float(np.median([float(r["write_mbps"]) for r in passing[:2]]))
        out[w] = [(r["k"], float(r["write_mbps"]), float(r["write_mbps"]) / base, r["failed"]) for r in rows]
    return out


def slope_ci(path):
    ks = np.array([k for k, _, _, failed in path if not failed], float)
    ys = np.log(np.array([y for _, _, y, failed in path if not failed], float))
    n = len(ks)
    b, a = np.polyfit(ks, ys, 1)
    resid = ys - (a + b * ks)
    se = math.sqrt(np.sum(resid ** 2) / (n - 2) / np.sum((ks - ks.mean()) ** 2))
    tq = stats.t.ppf(0.975, n - 2)
    pct = lambda v: 100 * (math.exp(v) - 1)  # noqa: E731
    return pct(b), pct(b - tq * se), pct(b + tq * se), n


# =========================================================================================
# output
# =========================================================================================
class Numbers:
    def __init__(self):
        self.items: dict[str, str] = {}

    def __setitem__(self, key, value):
        self.items[key] = str(value)

    def write(self, path: Path):
        lines = ["% generated by Project_code/tools/make_results.py; do not edit",
                 "\\makeatletter",
                 "\\newcommand{\\resdef}[2]{\\expandafter\\def\\csname res@#1\\endcsname{#2}}",
                 "\\newcommand{\\res}[1]{\\@ifundefined{res@#1}{\\textbf{??#1??}}{\\csname res@#1\\endcsname}}",
                 "\\makeatother"]
        lines += [f"\\resdef{{{k}}}{{{v}}}" for k, v in sorted(self.items.items())]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def local(dt: datetime) -> str:
    """Local clock time rounded to the minute."""
    return (dt + timedelta(seconds=30)).astimezone(LOCAL).strftime("%H:%M")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=ROOT / "data" / "run2_fall2026b" / "fall2026b")
    ap.add_argument("--run1", type=Path, default=ROOT.parent / "Project" / "results")
    ap.add_argument("--out", type=Path, default=ROOT.parent / "Project" / "results2")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    RF = _load_figures()
    RF.apply()

    r2 = load_run2(args.data)
    r1 = load_run1(args.run1)
    D = r2["drives"]
    start, fault, back, giveup = r2["start"], r2["fault"], r2["back"], r2["giveup"]
    N = Numbers()

    # -- course of the test ------------------------------------------------------------------
    hrs = lambda dt: (dt - start).total_seconds() / 3600  # noqa: E731
    N["start-local"] = start.astimezone(LOCAL).strftime("%H:%M")
    N["stop-local"] = r2["stop"].astimezone(LOCAL).strftime("%H:%M")
    N["fault-local"] = local(fault)
    N["back-local"] = local(back)
    N["giveup-local"] = local(giveup)
    N["fault-h"] = fmt(hrs(fault), 1)
    N["fault-hh"] = fmt(hrs(fault), 2)
    N["outage-min"] = round((back - fault).total_seconds() / 60)
    N["giveup-min"] = round((giveup - fault).total_seconds() / 60)
    N["out-n"] = len(r2["out"])
    N["full-n"] = sum(1 for d in D.values() if not d["out"])
    first_start = min(d["started"] for d in D.values())
    last_start = max(d["started"] for d in D.values())
    N["stagger-s"] = round((last_start - first_start).total_seconds() / (len(D) - 1))
    N["starts-span-min"] = round((last_start - first_start).total_seconds() / 60)

    real = [r for d in D.values() for r in d["real"]]
    N["cycles-total"] = fmt_int(len(real))
    N["cycles-passed"] = fmt_int(sum(not r["failed"] for r in real))
    N["cycle-failures"] = sum(r["failed"] for r in real)
    N["tb-written"] = fmt(sum(d["tb"] for d in D.values()), 2)
    N["tb-read"] = fmt(sum(d["tb_read"] for d in D.values()), 2)
    files_verified = sum(int(r["verify_files"]) for r in real)
    N["files-verified"] = fmt_int(files_verified)
    files_written = sum(int(r["write_files"]) for r in real)
    N["files-written"] = fmt_int(files_written)
    bits_read = sum(int(r["verify_bytes"]) for r in real) * 8
    N["bits-read"] = sci_tex(bits_read, 1)
    bits_bad = sum(int(r["bits_corrupt"]) for r in real)
    bytes_bad = sum(int(r["bytes_corrupt"]) for r in real)
    N["bits-corrupt"] = fmt_int(bits_bad)
    N["bytes-corrupt"] = fmt_int(bytes_bad)
    N["files-missing"] = fmt_int(sum(int(r["files_missing"]) for r in real))
    N["files-corrupt"] = sum(int(r["files_corrupt"]) for r in real)
    sent = [s for d in D.values() for s in d["sentinel"]]
    N["sentinel-checks"] = fmt_int(len(sent))
    N["sentinel-bad"] = sum(1 for s in sent if s["ok"] not in ("1", "True", "true"))
    N["recoveries"] = sum(d["recoveries"] for d in D.values())
    N["transients"] = sum(d["transients"] for d in D.values())
    full = [d for d in D.values() if not d["out"]]
    N["full-cycles"] = fmt_int(sum(len(d["real"]) for d in full))
    N["full-tb"] = fmt(sum(d["tb"] for d in full), 2)
    N["out-cycles-min"] = min(d["t"] for d in D.values() if d["out"])
    N["out-cycles-max"] = max(d["t"] for d in D.values() if d["out"])
    N["out-tb"] = fmt(sum(d["tb"] for d in D.values() if d["out"]), 2)

    # hub load: all 10 drives of a hub cycling (before the fault) and after it
    for h in ("A", "B"):
        pre = [float(r["mbps_total"]) for r in r2["hub"] if r["hub"] == h and int(r["drives_active"]) == 10
               and parse(r["time"]) < fault]
        post = [float(r["mbps_total"]) for r in r2["hub"] if r["hub"] == h and parse(r["time"]) > back]
        N[f"hub{h}-pre-mbps"] = fmt(np.median(pre), 1)
        N[f"hub{h}-pre-max"] = fmt(max(pre), 1)
        N[f"hub{h}-post-mbps"] = fmt(np.median(post), 1)
    temps = [float(t["celsius"]) for t in r2["temps"]
             if t["celsius"] and start <= parse(t["time"]) <= r2["stop"]]
    N["temp-n"] = fmt_int(len(temps))
    N["temp-min"] = fmt(min(temps), 1)
    N["temp-max"] = fmt(max(temps), 1)

    st = r2["selftest"]["checks"]
    clean = next(c for c in st if c["id"] == "clean")["data"]
    N["selftest-write"] = fmt(clean["write_mbps"], 1)
    N["selftest-read"] = fmt(clean["read_mbps"], 1)

    # -- per drive ---------------------------------------------------------------------------
    for d in D.values():
        k = d["id"]
        N[f"{k}-cycles"] = len(d["real"])
        N[f"{k}-fdw"] = fmt(d["fdw"], 1)
        N[f"{k}-tb"] = fmt(d["tb"], 2)
        if d["first"]:
            N[f"{k}-first"] = d["first"]["cycle"]
            N[f"{k}-first-h"] = fmt(d["first"]["hours"], 1)
            N[f"{k}-first-fdw"] = fmt(d["first"]["fdw"], 1)
            N[f"{k}-first-ops"] = fmt(d["first"]["file_ops"] / 1e6, 2)
        if d["eol"]:
            N[f"{k}-eol"] = d["eol"]["cycle"]
            N[f"{k}-eol-h"] = fmt(d["eol"]["hours"], 1)
            N[f"{k}-eol-local"] = (start + timedelta(hours=d["eol"]["hours"])).astimezone(LOCAL).strftime("%b %d, %H:%M")
        N[f"{k}-recoveries"] = d["recoveries"]
        if d["slow"]:
            e = d["slow"][0]
            N[f"{k}-slow-cycle"] = e["cycle"]
            N[f"{k}-slow-wl"] = e["detail"]["workload"]
            N[f"{k}-slow-base"] = fmt(e["detail"]["baseline_mbps"], 1)
            rec = e["detail"]["recent_mbps"]
            N[f"{k}-slow-lo"] = fmt(min(rec), 1)
            N[f"{k}-slow-hi"] = fmt(max(rec), 1)

    # -- cycle failures (table) --------------------------------------------------------------
    fails = []
    for d in D.values():
        for r in d["fails"]:
            ev = next(e for e in d["events"] if e["type"] == "cycle_failure" and int(e["cycle"]) == r["k"])
            det = ev["detail"]
            then = next((e for e in d["events"] if int(e.get("cycle", -1)) == r["k"]
                         and e["type"] in ("recovered", "hard_failure")), None)
            item = dict(drive=d["id"], set=d["set"], cycle=r["k"], workload=r["workload"],
                        hours=float(r["hours_on_test"]), fdw=float(det["fdw"]),
                        missing=int(r["files_missing"]), corrupt=int(r["files_corrupt"]),
                        bytes=int(r["bytes_corrupt"]), bits=int(r["bits_corrupt"]),
                        then=then["type"] if then else "")
            if item["missing"]:
                first = det["bad_files"][0]["file"]  # dNNNN/fNNNNNN.bin
                num = int(first.split("/f")[1].split(".")[0])
                item["first_index"] = num % 256
                item["deleted_before"] = int(r["delete_files"]) - (num - item["first_index"])
                item["folder_files"] = 256
                item["last_index"] = item["first_index"] + item["missing"] - 1
                assert item["first_index"] == 85, (d["id"], r["k"], first)
            fails.append(item)
    fails.sort(key=lambda f: (f["drive"], f["cycle"]))
    lines = [r"\begin{tabular}{@{}lrlrrll@{}}", r"\toprule",
             r"Drive & Cycle & Files & Hours & FDW & What the cycle lost & Then \\", r"\midrule"]
    prev = None
    for f in sorted(fails, key=lambda f: ({"A16": 0, "A8": 1}[f["set"]], f["drive"], f["cycle"])):
        if prev and prev != f["drive"]:
            lines.append(r"\addlinespace[2pt]")
        prev = f["drive"]
        if f["missing"]:
            lost = (f"{fmt_int(f['missing'])} files: the {f['first_index'] + 1}th to "
                    f"{f['last_index'] + 1}th of one folder")
        else:
            lost = f"1 file: {fmt_int(f['bytes'])} bytes wrong ({fmt_int(f['bits'])} bits)" if f["corrupt"] == 1 else \
                f"{f['corrupt']} files: {fmt_int(f['bytes'])} bytes wrong ({fmt_int(f['bits'])} bits)"
        then = {"recovered": "passed recovery", "hard_failure": "end of life"}.get(f["then"], f["then"])
        lines.append(f"{f['drive']} & {f['cycle']} & {f['workload']} & {fmt(f['hours'], 1)} & "
                     f"{fmt(f['fdw'], 1)} & {lost} & {then} \\\\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (args.out / "tab_failures.tex").write_text("\n".join(lines) + "\n")
    N["fails-missing-n"] = sum(1 for f in fails if f["missing"])
    N["fails-bits-n"] = sum(1 for f in fails if not f["missing"])
    a8f = [f for f in fails if f["drive"] == "A8-14"]
    N["A8-14-fails"] = len(a8f)
    N["A8-14-bytes-min"] = fmt_int(min(f["bytes"] for f in a8f))
    N["A8-14-bytes-max"] = fmt_int(max(f["bytes"] for f in a8f))
    N["A8-14-fail-cycles"] = ", ".join(str(f["cycle"]) for f in a8f[:-1]) + f", and {a8f[-1]['cycle']}"
    per_file = []
    for e in D["A8-14"]["events"]:
        if e["type"] == "cycle_failure":
            per_file += [int(bf["bytes"]) for bf in e["detail"]["bad_files"]]
    N["A8-14-file-bytes-min"] = fmt_int(min(per_file))
    N["A8-14-file-bytes-max"] = fmt_int(max(per_file))
    N["A8-14-bad-files"] = len(per_file)
    frac = [int(f["bits"]) / (8 * int(f["bytes"])) for f in fails if f["corrupt"]]
    N["garble-min"] = fmt(100 * min(frac), 0)
    N["garble-max"] = fmt(100 * max(frac), 0)
    for k in ("A8-06", "A8-10"):
        c1 = next(r for r in D[k]["real"] if r["k"] == 1)
        N[f"{k}-large-c1"] = fmt(float(c1["write_mbps"]), 1)
    big = [float(r["duration_s"]) / 3600 for k in ("A16-03", "A16-10") for r in D[k]["passes"]
           if r["workload"] == "large" and r["t0"] >= back]
    small = [float(r["duration_s"]) / 3600 for k in ("A16-03", "A16-10") for r in D[k]["passes"]
             if r["workload"] == "small" and r["t0"] >= back]
    N["a16-large-h-min"] = fmt(min(big), 1)
    N["a16-large-h-max"] = fmt(max(big), 1)
    N["a16-small-h-min"] = fmt(min(small), 1)
    N["a16-small-h-max"] = fmt(max(small), 1)
    n14w = Counter(r["workload"] for r in D["A8-14"]["real"])
    N["A8-14-medium-n"] = n14w["medium"]
    N["A8-14-small-n"] = n14w["small"]

    # -- per-drive results table -------------------------------------------------------------
    order = [k for s in ("A16", "A8", "S8") for k in sorted(D, key=lambda x: (x.split("-")[0], int(x.split("-")[1])))
             if D[k]["group"] == s]
    usb = {"346D:5678": "346D", "ABCD:1234": "ABCD", "0781:5567": "0781"}
    lines = [r"\begin{tabular}{@{}llcrrrrrrl@{}}", r"\toprule",
             r"& & & & & & \multicolumn{3}{c}{First cycle failure} & \\",
             r"\cmidrule(lr){7-9}",
             r"Drive & Port & USB ID & Cycles & TB & FDW & Cycle & Hours & Mode & Outcome \\",
             r"\midrule",
             r"\multicolumn{10}{@{}l}{Batch 1, 24 hours} \\",
             r"\addlinespace[1pt]"]
    order1 = [d for g in ("A16", "A8", "S8") for d in sorted(r1, key=lambda x: x["id"]) if d["group"] == g]
    prev = None
    for d in order1:
        if prev and prev != d["group"]:
            lines.append(r"\addlinespace[2pt]")
        prev = d["group"]
        usb1 = "0781" if d["group"] == "S8" else "346D"
        if d["delta"]:
            mode = "lost files" if d["missing"] else "file-system records"
            ff = f"{d['t']} & {fmt(d['hours'], 1)} & F1, {mode}"
            outcome = f"end of life, cycle {d['t']}"
        else:
            ff = r"-- & -- & --"
            outcome = "censored at the stop"
        lines.append(f"{d['id']} & {d['port']} & {usb1} & {d['cycles']} & {fmt(d['tb'], 3)} & "
                     f"{fmt(d['fdw'], 1)} & {ff} & {outcome} \\\\")
    lines += [r"\midrule", r"\multicolumn{10}{@{}l}{Batch 2, 120 hours} \\", r"\addlinespace[1pt]"]
    prev = None
    for k in order:
        d = D[k]
        if prev and prev != d["group"]:
            lines.append(r"\addlinespace[2pt]")
        prev = d["group"]
        port = f"{d['hub']}{d['port']} ({d['chain']})"
        if d["first"]:
            mode = "lost files" if any(f["missing"] for f in fails if f["drive"] == k and f["cycle"] == d["first"]["cycle"]) \
                else "garbled data"
            ff = f"{d['first']['cycle']} & {fmt(d['first']['hours'], 1)} & F1, {mode}"
        else:
            ff = r"-- & -- & --"
        if d["status"] == "out":
            outcome = f"held out at {fmt(d['hours'], 1)}\\,h"
        elif d["status"] == "failed":
            outcome = f"end of life, cycle {d['eol']['cycle']}"
        else:
            outcome = "censored at the stop"
        lines.append(f"{k} & {port} & {usb[d['vid']]} & {len(d['real'])} & {fmt(d['tb'], 3)} & "
                     f"{fmt(d['fdw'], 1)} & {ff} & {outcome} \\\\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (args.out / "tab_drives_run2.tex").write_text("\n".join(lines) + "\n")

    # recoded life table for the workbook and the appendix of the report
    with open(args.out / "life_table_run2_recoded.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["drive", "group", "set", "usb_id", "hub", "port", "port_chain", "cycles_run",
                    "t_first_failure_cycles", "failed", "first_failure_hours", "first_failure_fdw",
                    "end_of_life_cycle", "status", "hours_on_test", "tb_written", "fdw"])
        for k in order:
            d = D[k]
            w.writerow([k, d["group"], d["set"], d["vid"], d["hub"], d["port"], d["chain"], len(d["real"]),
                        d["t"], int(d["delta"]), d["first"]["hours"] if d["first"] else "",
                        d["first"]["fdw"] if d["first"] else "", d["eol"]["cycle"] if d["eol"] else "",
                        {"out": "censored at the host fault (F5)", "failed": "end of life",
                         "censored": "censored at the stop"}[d["status"]],
                        round(d["hours"], 3), round(d["tb"], 4), round(d["fdw"], 3)])

    # -- life data: KM, Weibull, Weibayes ----------------------------------------------------
    sets = life_sets(r2, r1)
    for name, items in sets.items():
        N[f"set-{name}-n"] = len(items)
        N[f"set-{name}-r"] = sum(1 for _, _, dd in items if dd)
        N[f"set-{name}-cycles"] = fmt_int(sum(t for _, t, _ in items))
    km = {}
    for name in ("A16", "A8", "ABLAZE", "A8U", "S8"):
        t = [x[1] for x in sets[name]]
        dd = [x[2] for x in sets[name]]
        km[name] = kaplan_meier(t, dd)
        for row in km[name]:
            key = f"km-{name}-{int(row['time'])}"
            N[f"{key}-R"] = fmt(row["R"], 2)
            N[f"{key}-n"] = row["at_risk"]
    fits = {}
    for name in ("A16", "A8", "ABLAZE"):
        t = [x[1] for x in sets[name]]
        dd = [x[2] for x in sets[name]]
        fits[name] = f = fit_weibull(t, dd)
        N[f"mle-{name}-shape"] = fmt(f["shape"], 2)
        N[f"mle-{name}-shape-lo"] = fmt(f["shape_ci"][0], 2)
        N[f"mle-{name}-shape-hi"] = fmt(f["shape_ci"][1], 2)
        N[f"mle-{name}-scale"] = fmt(f["scale"], 1)
        N[f"mle-{name}-scale-lo"] = fmt(f["scale_ci"][0], 1)
        N[f"mle-{name}-scale-hi"] = fmt(f["scale_ci"][1], 1)
        N[f"mle-{name}-mttf"] = fmt(f["mttf"], 1)
        N[f"mle-{name}-b10"] = fmt(f["b10"], 1)
        N[f"mle-{name}-b10-lo"] = fmt(f["b10_ci"][0], 1)
        N[f"mle-{name}-b10-hi"] = fmt(f["b10_ci"][1], 1)
    lr = 2 * (fits["A16"]["loglik"] + fits["A8"]["loglik"] - fits["ABLAZE"]["loglik"])
    N["lr-cap-stat"] = fmt(lr, 2)
    N["lr-cap-p"] = fmt(stats.chi2.sf(lr, 2), 2)
    # common shape: profile over gamma with separate scales
    def common_negll(lg):
        g = math.exp(lg)
        tot = 0.0
        for name in ("A16", "A8"):
            t = np.array([x[1] for x in sets[name]], float)
            dd = np.array([x[2] for x in sets[name]], bool)
            sc = (np.sum(t ** g) / dd.sum()) ** (1 / g)
            tot += weibull_loglik(t, dd, g, sc)
        return -tot
    res = optimize.minimize_scalar(common_negll, bounds=(-4, 4), method="bounded")
    g_common = math.exp(res.x)
    lr_shape = 2 * (fits["A16"]["loglik"] + fits["A8"]["loglik"] + res.fun)
    N["lr-shape-stat"] = fmt(max(lr_shape, 0), 2)
    N["lr-shape-p"] = fmt(stats.chi2.sf(max(lr_shape, 0), 1), 2)
    N["common-shape"] = fmt(g_common, 2)
    for name in ("A16", "A8"):
        t = np.array([x[1] for x in sets[name]], float)
        dd = np.array([x[2] for x in sets[name]], bool)
        N[f"common-{name}-scale"] = fmt((np.sum(t ** g_common) / dd.sum()) ** (1 / g_common), 1)
    lr_scale = 2 * (-res.fun - fits["ABLAZE"]["loglik"])
    N["lr-scale-stat"] = fmt(max(lr_scale, 0), 2)
    N["lr-scale-p"] = fmt(stats.chi2.sf(max(lr_scale, 0), 1), 2)

    lines = [r"\begin{tabular}{@{}lrrcccc@{}}", r"\toprule",
             r"Drives & $n$ & $r$ & $\hat\gamma$ (90\,\% CI) & $\hat\theta$ (90\,\% CI) & MTTF & $B_{10}$ \\",
             r"\midrule"]
    labels = {"A16": "A16", "A8": "A8 (346D)", "ABLAZE": "A16 + A8 (346D)"}
    for name in ("A16", "A8", "ABLAZE"):
        f = fits[name]
        lines.append(f"{labels[name]} & {f['n']} & {f['r']} & {fmt(f['shape'], 2)} "
                     f"({fmt(f['shape_ci'][0], 2)}--{fmt(f['shape_ci'][1], 2)}) & {fmt(f['scale'], 1)} "
                     f"({fmt(f['scale_ci'][0], 1)}--{fmt(f['scale_ci'][1], 1)}) & {fmt(f['mttf'], 1)} & "
                     f"{fmt(f['b10'], 1)} \\\\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (args.out / "tab_mle.tex").write_text("\n".join(lines) + "\n")

    # Weibayes for the sets without failures; FDW per cycle from the drives themselves
    fdw_per_cycle = {
        "S8": float(np.median([D[k]["fdw"] / max(1, len(D[k]["real"])) for k in ("S8-01", "S8-02")]
                              + [d["fdw"] / d["cycles"] for d in r1 if d["group"] == "S8"])),
        "A8U": float(np.median([D[k]["fdw"] / len(D[k]["real"]) for k in ("A8-06", "A8-10")])),
    }
    lines = [r"\begin{tabular}{@{}lrrrrrr@{}}", r"\toprule",
             r"Drives & $n$ & Cycles & $\gamma=1.5$ & $\gamma=2$ & $\gamma=3$ & FDW, $\gamma=2$ \\", r"\midrule"]
    for name, label in (("S8", "S8"), ("A8U", "A8 (ABCD)")):
        t = [x[1] for x in sets[name]]
        dd = [x[2] for x in sets[name]]
        b = {g: weibayes(t, dd, g) for g in (1.5, 2.0, 3.0)}
        N[f"theta-{name}-g2"] = fmt(b[2.0], 0)
        N[f"theta-{name}-g15"] = fmt(b[1.5], 0)
        N[f"theta-{name}-g3"] = fmt(b[3.0], 0)
        N[f"fdw-{name}-g2"] = fmt(b[2.0] * fdw_per_cycle[name], 0)
        lines.append(f"{label} & {len(t)} & {fmt_int(sum(t))} & {fmt(b[1.5], 0)} & {fmt(b[2.0], 0)} & "
                     f"{fmt(b[3.0], 0)} & {fmt(b[2.0] * fdw_per_cycle[name], 0)} \\\\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (args.out / "tab_bounds.tex").write_text("\n".join(lines) + "\n")
    N["fdw-per-cycle-A8U"] = fmt(fdw_per_cycle["A8U"], 2)

    # -- file size ---------------------------------------------------------------------------
    pw = per_workload(r2, r1)
    lines = [r"\begin{tabular}{@{}llrrr@{}}", r"\toprule",
             r"Batch & Drives & Large & Medium & Small \\", r"\midrule"]
    names = {"A16": "A16", "A8": "A8 (346D)", "A8U": "A8 (ABCD)", "S8": "S8"}
    for key in (("1", "A16"), ("1", "A8"), ("1", "S8"), ("2", "A16"), ("2", "A8"), ("2", "A8U"), ("2", "S8")):
        n, x = pw[key]
        if key == ("2", "A16"):
            lines.append(r"\midrule")
        cells = [f"{x[w]}/{n[w]}" for w in WORKLOADS]
        lines.append(f"{key[0]} & {names[key[1]]} & " + " & ".join(cells) + r" \\")
        for w in WORKLOADS:
            N[f"fs-r{key[0]}-{key[1]}-{w}-n"] = n[w]
            N[f"fs-r{key[0]}-{key[1]}-{w}-x"] = x[w]
            N[f"fs-r{key[0]}-{key[1]}-{w}-ub"] = fmt(100 * upper_bound(x[w], n[w]), 0)
    lines += [r"\bottomrule", r"\end{tabular}"]
    (args.out / "tab_filesize.tex").write_text("\n".join(lines) + "\n")
    # how unlikely the concentration of the failures is if the file size did not matter
    n2, x2 = pw[("2", "A16")]
    share = n2["small"] / sum(n2.values())
    k2 = x2["small"]
    tot2 = sum(x2.values())
    N["p-A16r2-small"] = fmt(stats.binom.sf(k2 - 1, tot2, share), 3)
    N["share-A16r2-small"] = fmt(100 * share, 0)
    n1a, x1a = pw[("1", "A16")]
    nA = Counter(n2) + Counter(n1a)
    xA = Counter(x2) + Counter(x1a)
    shareA = nA["small"] / sum(nA.values())
    N["p-A16-small"] = fmt(stats.binom.sf(xA["small"] - 1, sum(xA.values()), shareA), 4)
    N["A16-small-fails"] = xA["small"]
    N["A16-fails"] = sum(xA.values())
    N["share-A16-small"] = fmt(100 * shareA, 0)
    d14 = D["A8-14"]
    n14 = Counter(r["workload"] for r in d14["real"])
    share14 = n14["large"] / sum(n14.values())
    N["share-A8-14-large"] = fmt(100 * share14, 0)
    N["p-A8-14-large"] = fmt(share14 ** len(a8f), 4)
    N["A8-14-large-n"] = n14["large"]
    n1, x1 = Counter(), Counter()
    for g in ("A16", "A8", "S8"):
        n1 += pw[("1", g)][0]
        x1 += pw[("1", g)][1]
    N["r1-small-share"] = fmt(100 * n1["small"] / sum(n1.values()), 0)

    # -- throughput and degradation (the five drives that ran 120 h, cycles after the fault) --
    order5 = ["A16-03", "A16-10", "A8-14", "A8-06", "A8-10"]
    lines = [r"\begin{tabular}{@{}lrrrrrrrrrr@{}}", r"\toprule",
             r"& \multicolumn{3}{c}{Large} & \multicolumn{3}{c}{Medium} & \multicolumn{4}{c}{Small} \\",
             r"\cmidrule(lr){2-4}\cmidrule(lr){5-7}\cmidrule(lr){8-11}",
             r"Drive & Write & Read & Hours & Write & Read & Hours & Write & Read & Del./s & Hours \\",
             r"\midrule"]
    for k in order5:
        d = D[k]
        cells = []
        for w in WORKLOADS:
            rows = [r for r in d["passes"] if r["workload"] == w and r["t0"] >= back]
            wm = np.median([float(r["write_mbps"]) for r in rows])
            rm = np.median([float(r["verify_mbps"]) for r in rows])
            hh = np.median([float(r["duration_s"]) / 3600 for r in rows])
            N[f"{k}-{w}-write"] = fmt(wm, 1)
            N[f"{k}-{w}-read"] = fmt(rm, 1)
            N[f"{k}-{w}-hours"] = fmt(hh, 2)
            cells += [fmt(wm, 1), fmt(rm, 1)]
            if w == "small":
                dl = np.median([float(r["delete_fps"]) for r in rows])
                N[f"{k}-small-delete-fps"] = fmt(dl, 0)
                cells.append(fmt(dl, 0))
            cells.append(fmt(hh, 2))
        lines.append(f"{k} & " + " & ".join(cells) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (args.out / "tab_speed.tex").write_text("\n".join(lines) + "\n")
    # first cycles under the full load of ten drives per hub
    pre = defaultdict(list)
    for d in D.values():
        for r in d["passes"]:
            if r["t1"] <= fault and r["workload"] == "large":
                pre[d["set"]].append(float(r["write_mbps"]))
    for s, v in pre.items():
        N[f"pre-{s}-large-write"] = fmt(np.median(v), 1)
    a8u_post = [float(r["write_mbps"]) for k in ("A8-06", "A8-10") for r in D[k]["passes"]
                if r["workload"] == "large" and r["t0"] >= back]
    N["post-A8U-large-write"] = fmt(np.median(a8u_post), 1)

    paths = {k: baseline_paths(D[k], back) for k in order5}
    # write throughput before and after the first cycle failure (passing cycles after the fault)
    lines = [r"\begin{tabular}{@{}lccc@{}}", r"\toprule", r"Drive & Large & Medium & Small \\", r"\midrule"]
    for k in ("A16-03", "A16-10", "A8-14"):
        d = D[k]
        k1 = d["first"]["cycle"]
        cells = []
        for w in WORKLOADS:
            before = [float(r["write_mbps"]) for r in d["passes"] if r["workload"] == w and r["t0"] >= back and r["k"] < k1]
            after = [float(r["write_mbps"]) for r in d["passes"] if r["workload"] == w and r["k"] > k1]
            b, a = float(np.median(before)), float(np.median(after))
            chg = 100 * (a / b - 1)
            pct = f"{chg:+.0f}" if round(chg) != 0 else "0"
            N[f"step-{k}-{w}-before"] = fmt(b, 1 if b >= 2 else 2)
            N[f"step-{k}-{w}-after"] = fmt(a, 1 if a >= 2 else 2)
            N[f"step-{k}-{w}-pct"] = pct.replace("-", "$-$")
            N[f"step-{k}-{w}-drop"] = fmt(-chg, 0)
            cells.append(f"{fmt(b, 1 if b >= 2 else 2)} $\\to$ {fmt(a, 1 if a >= 2 else 2)} (${pct}$\\,\\%)")
        lines.append(f"{k} & " + " & ".join(cells) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (args.out / "tab_steps.tex").write_text("\n".join(lines) + "\n")
    drops = [float(N.items[f"step-{k}-{w}-drop"]) for k in ("A16-03", "A16-10") for w in ("large", "medium")]
    N["step-drop-min"] = fmt(min(drops), 0)
    N["step-drop-max"] = fmt(max(drops), 0)
    # cycles of A16-03 after its first failure that stayed above half of the earlier write throughput
    d3 = D["A16-03"]
    b3 = float(N.items["step-A16-03-large-before"])
    N["A16-03-second"] = d3["fails"][1]["k"]
    N["A16-10-second"] = D["A16-10"]["fails"][1]["k"]
    for k in order5:
        for w in WORKLOADS:
            if w in paths[k]:
                last = [y for kk, _, y, failed in paths[k][w] if not failed][-3:]
                N[f"ratio-last3-{k}-{w}"] = fmt(100 * float(np.median(last)), 0)
    udisk = [float(N.items[f"ratio-last3-{k}-{w}"]) for k in ("A8-06", "A8-10") for w in WORKLOADS]
    N["udisk-last3-min"] = fmt(min(udisk), 0)
    N["udisk-last3-max"] = fmt(max(udisk), 0)
    a814 = [float(N.items[f"ratio-last3-A8-14-{w}"]) for w in WORKLOADS]
    N["A8-14-last3-min"] = fmt(min(a814), 0)
    N["A8-14-last3-max"] = fmt(max(a814), 0)
    # reads did not change: median read MB/s before and after the first failure (large files)
    for k in ("A16-03", "A16-10"):
        d = D[k]
        k1 = d["first"]["cycle"]
        rb = [float(r["verify_mbps"]) for r in d["passes"] if r["workload"] == "large" and r["t0"] >= back and r["k"] < k1]
        ra = [float(r["verify_mbps"]) for r in d["passes"] if r["workload"] == "large" and r["k"] > k1]
        N[f"step-{k}-large-read-before"] = fmt(np.median(rb), 1)
        N[f"step-{k}-large-read-after"] = fmt(np.median(ra), 1)

    # -- run 1 numbers used in the text ------------------------------------------------------
    for d in r1:
        N[f"r1-{d['id']}-cycles"] = d["cycles"]
        N[f"r1-{d['id']}-fdw"] = fmt(d["fdw"], 1)
    r1json = json.loads((args.run1 / "results.json").read_text())
    N["r1-cycles-total"] = r1json["cycles_total"]
    N["r1-tb-written"] = fmt(r1json["tb_written"], 2)
    N["r1-files-written"] = fmt_int(r1json["files_written"])
    N["r1-drives"] = len(r1)
    N["cycles-all"] = fmt_int(r1json["cycles_total"] + len(real))
    N["tb-all"] = fmt(r1json["tb_written"] + sum(d["tb"] for d in D.values()), 2)
    N["files-all-m"] = fmt((r1json["files_written"] + files_verified) / 1e6, 1)
    N["r1-failed"] = sum(d["delta"] for d in r1)

    N.write(args.out / "numbers.tex")

    # =====================================================================================
    # figures
    # =====================================================================================
    RF.fig_rig(D, r2["host"], args.out)
    RF.fig_cycle(args.out)
    r1dir = ROOT / "data" / "run1_fall2026"
    r1json_t = json.loads((args.run1 / "results.json").read_text())
    trim = lambda ts: re.sub(r"(\.\d{6})\d+", r"\1", ts)  # noqa: E731
    b1_start, b1_stop = parse(trim(r1json_t["pilot_start"])), parse(trim(r1json_t["stop"]))
    h1 = lambda dt: (dt - b1_start).total_seconds() / 3600  # noqa: E731
    rows1 = []
    for d in [d for g in ("A16", "A8", "S8") for d in sorted(r1, key=lambda x: x["id"]) if d["group"] == g]:
        cyc = read_csv(r1dir / d["id"] / "cycles.csv")
        cycles = []
        for r in cyc:
            x0, x1 = h1(parse(r["started_at"])), h1(parse(r["ended_at"]))
            if x1 - x0 < 0.01 and cycles:  # a failed cycle recorded only at its end: draw it from the last end
                x0 = cycles[-1][1]
            cycles.append((x0, x1, r["workload"], r["outcome"] != "pass"))
        cut = None if d["delta"] else (cycles[-1][1], h1(b1_stop))
        rows1.append(dict(id=d["id"], group=d["group"], port=d["port"], cycles=cycles, cut=cut, eol=d["delta"],
                          n=d["cycles"]))
    N["b1-hours"] = fmt(h1(b1_stop), 1)
    N["b1-pilot-lead-h"] = fmt((parse(trim(r1json_t["full_start"])) - b1_start).total_seconds() / 3600, 1)
    N["units-total"] = len({d["id"] for d in r1} | set(D))
    RF.fig_timeline(D, r2, order, args.out, parse, local, batch1=dict(rows=rows1, xmax=h1(b1_stop)))
    RF.fig_km(sets, km, args.out)
    RF.fig_weibull(sets, fits, args.out, johnson_ranks)
    RF.fig_degradation(D, paths, order5, args.out)
    run1_missing = {r["drive_id"]: int(r["files_missing"] or 0) for r in read_csv(args.run1 / "drives.csv")}
    RF.fig_signature(ROOT / "data" / "run1_fall2026" / "forensics" / "forensics.json", run1_missing,
                     [f for f in fails if f["missing"]], args.out)
    N.write(args.out / "numbers.tex")  # again, with the keys computed for the figures
    print("wrote", args.out)
    for k in ("fault-local", "back-local", "giveup-local", "outage-min", "giveup-min", "cycles-total",
              "tb-written", "files-verified", "bits-read", "lr-cap-stat", "lr-cap-p", "p-A16r2-small",
              "p-A16-small", "p-A8-14-large", "theta-S8-g2", "theta-A8U-g2"):
        print(f"  {k} = {N.items.get(k)}")
    for name, f in fits.items():
        print(f"  {name}: n={f['n']} r={f['r']} shape={f['shape']:.2f} {f['shape_ci']} scale={f['scale']:.1f} "
              f"{f['scale_ci']} mttf={f['mttf']:.1f} b10={f['b10']:.1f}")


if __name__ == "__main__":
    main()
