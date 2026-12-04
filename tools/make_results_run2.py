#!/usr/bin/env python3
"""Numbers, tables and figures of the final report from the complete records of run 2.

Run 2 (campaign ``fall2026b``): 20 drives on two 10-port hubs for 120 hours.
Input: the complete export of the rig in ``data/run2_fall2026b_new/fall2026b``.
Output: ``../Project/results3/`` (``numbers.tex``, ``tab_*.tex``, ``fig_*.pdf``, life table).

    python tools/make_results_run2.py

The report gives every time as hours (and days) from the start of the test. At 7.2 h all 20
drives left the bus at once and came back within seconds (a host-side event, F5, not
counted); the cycles in progress were cut short and are not counted. The life data are the
cycles to the first cycle failure, and drives without a failure are censored at the stop.
The life-data methods come from ``make_results.py``.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import math
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np
from scipy import optimize, stats

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


MR = _load("make_results")  # life-data methods and number formatting
kaplan_meier, fit_weibull, weibayes = MR.kaplan_meier, MR.fit_weibull, MR.weibayes
johnson_ranks, upper_bound, Numbers = MR.johnson_ranks, MR.upper_bound, MR.Numbers
fmt, fmt_int, sci_tex, weibull_loglik = MR.fmt, MR.fmt_int, MR.sci_tex, MR.weibull_loglik
read_csv, read_jsonl = MR.read_csv, MR.read_jsonl

WORKLOADS = ("large", "medium", "small")
SETS = ("A16", "A8", "A8U", "S8")
SET_NAMES = {"A16": "A16", "A8": "A8 (346D)", "A8U": "A8 (ABCD)", "S8": "S8"}
USB = {"346D:5678": "346D", "ABCD:1234": "ABCD", "0781:5567": "0781"}
ENTRY = 96            # bytes of directory entries per small file (file, stream, name entry)
CLUSTER = 32 * 1024   # exFAT allocation unit


def parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts)


# =========================================================================================
# loading
# =========================================================================================
def load(data: Path) -> dict:
    run = json.loads((data / "run.json").read_text())
    start, stop = parse(run["started_at"]), parse(run["stop_at"])
    hrs = lambda dt: (dt - start).total_seconds() / 3600  # noqa: E731
    life = {r["drive"]: r for r in read_csv(data / "life_table.csv")}
    inv = json.loads((data / "host" / "inventory.json").read_text())
    vid = {}
    for disk in inv["disks"]:
        for vol in disk.get("volumes", []):
            if vol.get("label"):
                vid[vol["label"]] = disk["vid_pid"]
    drives, lost_at, back_at = {}, [], []
    for drv, lrow in life.items():
        ddir = data / "drives" / drv
        cycles = read_csv(ddir / "cycles.csv")
        events = read_jsonl(ddir / "events.jsonl")
        for e in events:
            det = e.get("detail") or {}
            if e["type"] == "hub_event":
                lost_at.append(parse(det["lost_at"]))
            elif e["type"] == "note" and "drive back after the hub event" in det.get("text", ""):
                back_at.append(parse(e["time"]))
        d = dict(id=drv, group=lrow["group"], hub=lrow["hub"], port=int(lrow["port"]), chain=lrow["port_chain"],
                 vid=vid[drv], life=lrow, cycles=cycles, events=events,
                 sentinel=read_csv(ddir / "sentinel.csv"))
        d["set"] = ("A8U" if d["vid"] == "ABCD:1234" else "A8") if d["group"] == "A8" else d["group"]
        assert int(lrow["cycles_done"]) == len(cycles), drv
        for r in cycles:
            r["k"] = int(r["cycle"])
            r["t0"], r["t1"] = parse(r["started_at"]), parse(r["ended_at"])
            r["failed"] = r["outcome"] != "pass"
            r["mode"] = ("lost" if int(r["files_missing"]) else "garbled") if r["failed"] else ""
            assert r["workload"] == WORKLOADS[(r["k"] - 1) % 3], (drv, r["k"])
            if r["failed"]:
                assert r["code"] == "F1" and (int(r["files_missing"]) > 0) != (int(r["files_corrupt"]) > 0), (drv, r["k"])
        d["real"] = cycles
        d["passes"] = [r for r in cycles if not r["failed"]]
        d["fails"] = [r for r in cycles if r["failed"]]
        d["status"] = "failed" if lrow["status"] == "failed" else "censored"
        if d["fails"]:
            f = d["fails"][0]
            d["t"], d["delta"] = f["k"], True
            d["first"] = dict(cycle=f["k"], workload=f["workload"], mode=f["mode"],
                              hours=float(lrow["first_failure_hours"]), fdw=float(lrow["first_failure_fdw"]),
                              file_ops=int(lrow["first_failure_file_ops"]))
        else:
            d["t"], d["delta"], d["first"] = len(cycles), False, None
        d["eol"] = None
        for e in events:
            if e["type"] == "hard_failure":
                d["eol"] = dict(cycle=int(e["cycle"]), hours=hrs(parse(e["time"])), reason=e["detail"]["reason"])
        assert (d["eol"] is not None) == (d["status"] == "failed"), drv
        d["hours"] = d["eol"]["hours"] if d["eol"] else hrs(stop)
        d["fdw"] = float(lrow["fdw"])
        d["tb"] = int(lrow["bytes_written"]) / 1e12
        d["tb_read"] = int(lrow["bytes_read"]) / 1e12
        d["recoveries"] = sum(1 for e in events if e["type"] == "recovered")
        d["transients"] = int(lrow["transients"])
        d["slow"] = [e for e in events if e["type"] == "slow"]
        d["interrupts"] = [e for e in events if e["type"] == "interrupted"]
        d["started"] = next(parse(e["time"]) for e in events if e["type"] == "started")
        d["prior"] = int(lrow["prior_cycles"] or 0)
        drives[drv] = d
    return dict(start=start, stop=stop, hrs=hrs, event=min(lost_at), back=max(back_at), drives=drives,
                hub=read_csv(data / "host" / "hub_load.csv"),
                host=json.loads((data / "host" / "host_info.json").read_text()),
                selftest=json.loads((data / "host" / "selftest.json").read_text()),
                host_events=read_jsonl(data / "host" / "host_events.jsonl"))


# =========================================================================================
# tests
# =========================================================================================
def logrank(a: list[tuple[float, bool]], b: list[tuple[float, bool]]) -> tuple[float, float]:
    """Two-sample log-rank test: chi-square statistic with one degree of freedom and p."""
    times = sorted({t for t, d in a + b if d})
    o_e, var = 0.0, 0.0
    for t in times:
        n1 = sum(1 for x, _ in a if x >= t)
        n2 = sum(1 for x, _ in b if x >= t)
        d1 = sum(1 for x, d in a if x == t and d)
        dd = d1 + sum(1 for x, d in b if x == t and d)
        n = n1 + n2
        o_e += d1 - dd * n1 / n
        if n > 1:
            var += dd * (n1 / n) * (n2 / n) * (n - dd) / (n - 1)
    chi = o_e ** 2 / var
    return chi, float(stats.chi2.sf(chi, 1))


def fmt_p(p: float) -> str:
    if p < 1e-4:
        m, e = f"{p:.0e}".split("e")
        return f"{m} \\times 10^{{{int(e)}}}"
    return fmt(p, 4) if p < 0.01 else fmt(p, 2)


def fit_least_squares(times, events) -> dict:
    """Weibull fit by least squares on the probability plot (the method of the course).

    The line y = a + b x is fitted to x = ln t and y = ln ln[1 / (1 - F)], with F the median
    rank of each failure. The slope b estimates the shape, the intercept a equals
    -shape * ln(scale), and R^2 is the index of fit.
    """
    pts = johnson_ranks(times, events)
    x = np.log([p[0] for p in pts])
    y = np.log(-np.log1p(-np.array([p[1] for p in pts])))
    b, a = np.polyfit(x, y, 1)
    return dict(shape=float(b), scale=math.exp(-a / b), intercept=float(a),
                r2=float(np.corrcoef(x, y)[0, 1] ** 2))


def ordinal(n: int) -> str:
    suf = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


# =========================================================================================
# main
# =========================================================================================
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=ROOT / "data" / "run2_fall2026b_new" / "fall2026b")
    ap.add_argument("--out", type=Path, default=ROOT.parent / "Project" / "results3")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    RF = _load("report_figures")
    RF.apply()
    F3 = _load("report_figures_run2")

    R = load(args.data)
    D, hrs, start, event, back = R["drives"], R["hrs"], R["start"], R["event"], R["back"]
    N = Numbers()
    order = [k for s in SETS for k in sorted(D, key=lambda x: (x.split("-")[0], int(x.split("-")[1])))
             if D[k]["set"] == s]
    by_set = {s: [D[k] for k in order if D[k]["set"] == s] for s in SETS}
    ablaze = by_set["A16"] + by_set["A8"]  # the drives that report the 346D controller

    # -- course of the test ------------------------------------------------------------------
    N["event-h"] = fmt(hrs(event), 1)
    N["event-back-s"] = round((back - event).total_seconds())
    N["interrupted-event"] = sum(1 for d in D.values() for e in d["interrupts"] if e["detail"]["reason"] == "hub event")
    N["interrupted-stop"] = sum(1 for d in D.values() for e in d["interrupts"] if e["detail"]["reason"] != "hub event")
    first_start = min(d["started"] for d in D.values())
    last_start = max(d["started"] for d in D.values())
    N["stagger-s"] = round((last_start - first_start).total_seconds() / (len(D) - 1))
    N["starts-span-min"] = round((last_start - first_start).total_seconds() / 60)
    slow_scan = [e for e in R["host_events"] if e["type"] == "slow_scan"]
    N["slow-scans"] = len(slow_scan)
    if slow_scan:
        N["slow-scan-h"] = fmt(hrs(parse(slow_scan[0]["time"])), 0)
        N["slow-scan-s"] = fmt(slow_scan[0]["seconds"], 0)
    real = [r for d in D.values() for r in d["real"]]
    N["cycles-total"] = fmt_int(len(real))
    N["cycles-passed"] = fmt_int(sum(not r["failed"] for r in real))
    N["cycle-failures"] = sum(r["failed"] for r in real)
    N["tb-written"] = fmt(sum(d["tb"] for d in D.values()), 1)
    N["tb-read"] = fmt(sum(d["tb_read"] for d in D.values()), 1)
    files_verified = sum(int(r["verify_files"]) for r in real)
    N["files-verified-m"] = fmt(files_verified / 1e6, 1)
    N["bits-read"] = sci_tex(sum(int(r["verify_bytes"]) for r in real) * 8, 1)
    sent = [s for d in D.values() for s in d["sentinel"]]
    N["sentinel-checks"] = fmt_int(len(sent))
    N["sentinel-bad"] = sum(1 for s in sent if s["ok"] not in ("1", "True", "true"))
    N["recoveries"] = sum(d["recoveries"] for d in D.values())
    N["transients"] = sum(d["transients"] for d in D.values())
    N["eol-n"] = sum(1 for d in D.values() if d["eol"])
    N["censored-n"] = sum(1 for d in D.values() if not d["eol"])
    eol_h = sorted(d["eol"]["hours"] for d in D.values() if d["eol"])
    N["eol-h-first"] = fmt(eol_h[0], 1)
    N["eol-h-last"] = fmt(eol_h[-1], 1)
    N["eol-day-last"] = math.ceil(eol_h[-1] / 24)
    N["eol-by-48"] = sum(1 for h in eol_h if h <= 48)
    for s in SETS:
        N[f"{s}-n"] = len(by_set[s])
        N[f"{s}-eol-n"] = sum(1 for d in by_set[s] if d["eol"])
    N["ablaze-n"] = len(ablaze)
    N["ablaze-first-max"] = max(d["t"] for d in ablaze)
    N["ablaze-eol-max"] = max(d["eol"]["cycle"] for d in ablaze)
    N["ablaze-fdw-first-min"] = fmt(min(d["first"]["fdw"] for d in ablaze), 1)
    N["ablaze-fdw-first-max"] = fmt(max(d["first"]["fdw"] for d in ablaze), 1)
    N["ablaze-fdw-eol-max"] = fmt(max(d["fdw"] for d in ablaze), 1)

    # hub traffic: all ten drives of a hub cycling, and the last day
    for h in ("A", "B"):
        full = [float(r["mbps_total"]) for r in R["hub"] if r["hub"] == h and int(r["drives_active"]) == 10]
        N[f"hub{h}-full-mbps"] = fmt(np.median(full), 1)
        N[f"hub{h}-max"] = fmt(max(float(r["mbps_total"]) for r in R["hub"] if r["hub"] == h), 1)
        last = [float(r["mbps_total"]) for r in R["hub"] if r["hub"] == h and hrs(parse(r["time"])) >= 96]
        N[f"hub{h}-last-mbps"] = fmt(np.median(last), 1)
    clean = next(c for c in R["selftest"]["checks"] if c["id"] == "clean")["data"]
    N["selftest-write"] = fmt(clean["write_mbps"], 1)
    N["selftest-read"] = fmt(clean["read_mbps"], 1)

    # -- per drive ---------------------------------------------------------------------------
    for d in D.values():
        k = d["id"]
        N[f"{k}-cycles"] = len(d["real"])
        N[f"{k}-fdw"] = fmt(d["fdw"], 1)
        N[f"{k}-tb"] = fmt(d["tb"], 2)
        N[f"{k}-nfail"] = len(d["fails"])
        N[f"{k}-prior"] = d["prior"]
        if d["first"]:
            N[f"{k}-first"] = d["first"]["cycle"]
            N[f"{k}-first-h"] = fmt(d["first"]["hours"], 1)
            N[f"{k}-first-fdw"] = fmt(d["first"]["fdw"], 1)
        if d["eol"]:
            N[f"{k}-eol"] = d["eol"]["cycle"]
            N[f"{k}-eol-h"] = fmt(d["eol"]["hours"], 1)
        for e in d["slow"]:
            N[f"{k}-slow-cycle"] = e["cycle"]
            N[f"{k}-slow-wl"] = e["detail"]["workload"]
        tr = [e for e in d["events"] if e["type"] == "transient"]
        if tr:
            N[f"{k}-transient-cycle"] = tr[0]["cycle"]

    # -- failed cycles -----------------------------------------------------------------------
    fails = []
    for d in D.values():
        for r in d["fails"]:
            ev = next(e for e in d["events"] if e["type"] == "cycle_failure" and int(e["cycle"]) == r["k"])
            item = dict(drive=d["id"], set=d["set"], cycle=r["k"], workload=r["workload"], mode=r["mode"],
                        hours=float(r["hours_on_test"]), missing=int(r["files_missing"]),
                        files=ev["detail"]["bad_files"])
            if item["missing"]:
                num = int(item["files"][0]["file"].split("/f")[1].split(".")[0])
                item["first_index"] = num % 256
                assert item["first_index"] == 85, (d["id"], r["k"])
                item["last_index"] = 85 + item["missing"] - 1
                # length of the stretch of the directory cluster, from byte 8192 on, that holds the lost entries
                item["stretch"] = ((ENTRY * item["last_index"] - 8192) // 4096 + 1) * 4
            fails.append(item)
    lost = [f for f in fails if f["mode"] == "lost"]
    garbled = [f for f in fails if f["mode"] == "garbled"]
    N["fails-lost-n"] = len(lost)
    N["fails-garbled-n"] = len(garbled)
    N["lost-drives-n"] = len({f["drive"] for f in lost})
    N["garbled-drives-n"] = len({f["drive"] for f in garbled})
    N["lost-A16-drives"] = len({f["drive"] for f in lost if f["set"] == "A16"})
    N["lost-A8-drives"] = len({f["drive"] for f in lost if f["set"] == "A8"})
    cnt = Counter(f["missing"] for f in lost)
    for m, n in sorted(cnt.items()):
        N[f"lost-{m}-n"] = n
    N["lost-stretches"] = ", ".join(str(s) for s in sorted({f["stretch"] for f in lost}))
    gfiles = [b for f in garbled for b in f["files"]]
    N["garbled-files"] = len(gfiles)
    N["garbled-two"] = sum(1 for f in garbled if len(f["files"]) == 2)
    N["garbled-bytes-min"] = fmt_int(min(b["bytes"] for b in gfiles))
    N["garbled-bytes-max"] = fmt_int(max(b["bytes"] for b in gfiles))
    N["garbled-bytes-med"] = fmt_int(round(float(np.median([b["bytes"] for b in gfiles]))))
    frac = [b["bits"] / (8 * b["bytes"]) for b in gfiles]
    N["garble-min"] = fmt(100 * min(frac), 0)
    N["garble-max"] = fmt(100 * max(frac), 0)
    N["garble-med"] = fmt(100 * float(np.median(frac)), 0)
    N["first-lost-n"] = sum(1 for d in ablaze if d["first"]["mode"] == "lost")
    N["first-garbled-n"] = sum(1 for d in ablaze if d["first"]["mode"] == "garbled")
    N["both-modes-n"] = sum(1 for d in ablaze if {r["mode"] for r in d["fails"]} == {"lost", "garbled"})
    N["eol-garbled-n"] = sum(1 for d in ablaze if d["fails"][-1]["mode"] == "garbled")
    nf = [len(d["fails"]) for d in ablaze]
    N["fails-per-drive-min"] = min(nf)
    N["fails-per-drive-max"] = max(nf)
    span = [d["eol"]["cycle"] - d["first"]["cycle"] for d in ablaze]
    N["first-to-eol-min"] = min(span)
    N["first-to-eol-max"] = max(span)
    N["first-to-eol-med"] = fmt(float(np.median(span)), 0)
    pre_event = [d for d in D.values() if d["first"] and d["first"]["hours"] < hrs(event)]
    N["first-before-event-n"] = len(pre_event)

    # table of failure modes by workload and set
    lines = [r"\begin{tabular}{@{}lrrrrrr@{}}", r"\toprule",
             r"& \multicolumn{3}{c}{Lost files} & \multicolumn{3}{c}{Garbled data} \\",
             r"\cmidrule(lr){2-4}\cmidrule(l){5-7}",
             r"Drives & Large & Medium & Small & Large & Medium & Small \\", r"\midrule"]
    runs = {s: Counter(r["workload"] for d in by_set[s] for r in d["real"]) for s in SETS}
    for s in SETS:
        cells = []
        for mode in ("lost", "garbled"):
            for w in WORKLOADS:
                x = sum(1 for f in fails if f["set"] == s and f["mode"] == mode and f["workload"] == w)
                cells.append(f"{x}/{runs[s][w]}")
                N[f"fs-{s}-{mode}-{w}"] = x
        lines.append(f"{SET_NAMES[s]} & " + " & ".join(cells) + r" \\")
        for w in WORKLOADS:
            N[f"fs-{s}-{w}-n"] = runs[s][w]
            N[f"fs-{s}-{w}-ub"] = fmt(100 * upper_bound(0, runs[s][w]), 1)
    lines += [r"\bottomrule", r"\end{tabular}"]
    (args.out / "tab_filesize.tex").write_text("\n".join(lines) + "\n")
    n_ab = Counter(r["workload"] for d in ablaze for r in d["real"])
    share_small = n_ab["small"] / sum(n_ab.values())
    share_large = n_ab["large"] / sum(n_ab.values())
    N["share-small"] = fmt(100 * share_small, 0)
    N["share-large"] = fmt(100 * share_large, 0)
    N["p-lost-small"] = fmt_p(share_small ** len(lost))
    g_large = sum(1 for f in garbled if f["workload"] == "large")
    g_small = sum(1 for f in garbled if f["workload"] == "small")
    N["garbled-large"] = g_large
    N["garbled-medium"] = sum(1 for f in garbled if f["workload"] == "medium")
    N["garbled-small"] = g_small
    N["p-garbled-large"] = fmt_p(float(stats.binom.sf(g_large - 1, len(garbled), share_large)))
    # per-cycle failure probability of each mode and workload over the 346D drives
    for mode in ("lost", "garbled"):
        for w in WORKLOADS:
            x = sum(1 for f in garbled + lost if f["mode"] == mode and f["workload"] == w)
            N[f"rate-{mode}-{w}"] = fmt(100 * x / n_ab[w], 0)
    N["ab-cycles-large"] = n_ab["large"]
    N["ab-cycles-medium"] = n_ab["medium"]
    N["ab-cycles-small"] = n_ab["small"]

    # -- per-drive results table -------------------------------------------------------------
    lines = [r"\begin{tabular}{@{}llcrrrrrlrr@{}}", r"\toprule",
             r"& & & & & & \multicolumn{3}{c}{First cycle failure} & \multicolumn{2}{c}{End of life} \\",
             r"\cmidrule(lr){7-9}\cmidrule(l){10-11}",
             r"Drive & Port & USB ID & Cycles & Failed & FDW & Cycle & Hours & Mode & Cycle & Hours \\",
             r"\midrule"]
    prev = None
    for k in order:
        d = D[k]
        if prev and prev != d["set"]:
            lines.append(r"\addlinespace[2pt]")
        prev = d["set"]
        port = f"{d['hub']}{d['port']} ({d['chain']})"
        if d["first"]:
            ff = f"{d['first']['cycle']} & {fmt(d['first']['hours'], 1)} & {d['first']['mode']}"
        else:
            ff = r"-- & -- & --"
        eol = f"{d['eol']['cycle']} & {fmt(d['eol']['hours'], 1)}" if d["eol"] else r"\multicolumn{2}{c}{censored}"
        lines.append(f"{k} & {port} & {USB[d['vid']]} & {len(d['real'])} & {len(d['fails'])} & "
                     f"{fmt(d['fdw'], 1)} & {ff} & {eol} \\\\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (args.out / "tab_drives.tex").write_text("\n".join(lines) + "\n")
    with open(args.out / "life_table_run2.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["drive", "set", "usb_id", "hub", "port", "port_chain", "cycles_run", "failed_cycles",
                    "t_first_failure_cycles", "failed", "first_failure_mode", "first_failure_hours",
                    "first_failure_fdw", "end_of_life_cycle", "end_of_life_hours", "tb_written", "fdw"])
        for k in order:
            d = D[k]
            w.writerow([k, d["set"], d["vid"], d["hub"], d["port"], d["chain"], len(d["real"]), len(d["fails"]),
                        d["t"], int(d["delta"]), d["first"]["mode"] if d["first"] else "",
                        d["first"]["hours"] if d["first"] else "", d["first"]["fdw"] if d["first"] else "",
                        d["eol"]["cycle"] if d["eol"] else "", round(d["eol"]["hours"], 3) if d["eol"] else "",
                        round(d["tb"], 4), round(d["fdw"], 3)])

    # -- life data ---------------------------------------------------------------------------
    sets = {s: [(d["id"], d["t"], d["delta"]) for d in by_set[s]] for s in SETS}
    sets["ABLAZE"] = sets["A16"] + sets["A8"]
    eol_sets = {s: [(d["id"], d["eol"]["cycle"], True) for d in by_set[s]] for s in ("A16", "A8")}
    eol_sets["ABLAZE"] = eol_sets["A16"] + eol_sets["A8"]
    km = {}
    for name in ("A16", "A8", "A8U", "S8", "ABLAZE"):
        km[name] = kaplan_meier([x[1] for x in sets[name]], [x[2] for x in sets[name]])
        for row in km[name]:
            N[f"km-{name}-{int(row['time'])}-R"] = fmt(row["R"], 2)
    for name in ("A16", "A8"):
        ts = sorted(x[1] for x in sets[name])
        N[f"first-{name}-list"] = ", ".join(str(t) for t in ts[:-1]) + f", and {ts[-1]}"
        N[f"first-{name}-min"], N[f"first-{name}-max"] = ts[0], ts[-1]
        N[f"first-{name}-med"] = fmt(float(np.median(ts)), 1).replace(".0", "")
        te = sorted(x[1] for x in eol_sets[name])
        N[f"eol-{name}-min"], N[f"eol-{name}-max"] = te[0], te[-1]
        N[f"eol-{name}-med"] = fmt(float(np.median(te)), 1).replace(".0", "")
    fits, efits = {}, {}
    for name in ("A16", "A8", "ABLAZE"):
        for store, src, tag in ((fits, sets, "mle"), (efits, eol_sets, "eol")):
            f = store[name] = fit_weibull([x[1] for x in src[name]], [x[2] for x in src[name]])
            N[f"{tag}-{name}-shape"] = fmt(f["shape"], 2)
            N[f"{tag}-{name}-shape-lo"] = fmt(f["shape_ci"][0], 2)
            N[f"{tag}-{name}-shape-hi"] = fmt(f["shape_ci"][1], 2)
            N[f"{tag}-{name}-scale"] = fmt(f["scale"], 1)
            N[f"{tag}-{name}-scale-lo"] = fmt(f["scale_ci"][0], 1)
            N[f"{tag}-{name}-scale-hi"] = fmt(f["scale_ci"][1], 1)
            N[f"{tag}-{name}-mttf"] = fmt(f["mttf"], 1)
            N[f"{tag}-{name}-b10"] = fmt(f["b10"], 1)
            N[f"{tag}-{name}-b10-lo"] = fmt(f["b10_ci"][0], 1)
            N[f"{tag}-{name}-b10-hi"] = fmt(f["b10_ci"][1], 1)
    lsfits = {}
    for name in ("A16", "A8"):
        f = lsfits[name] = fit_least_squares([x[1] for x in sets[name]], [x[2] for x in sets[name]])
        N[f"ls-{name}-shape"] = fmt(f["shape"], 2)
        N[f"ls-{name}-scale"] = fmt(f["scale"], 1)
        N[f"ls-{name}-r2"] = fmt(f["r2"], 2)
    for store, src, tag in ((fits, sets, "lr"), (efits, eol_sets, "lreol")):
        lr = 2 * (store["A16"]["loglik"] + store["A8"]["loglik"] - store["ABLAZE"]["loglik"])
        N[f"{tag}-cap-stat"] = fmt(lr, 2)
        N[f"{tag}-cap-p"] = fmt(stats.chi2.sf(lr, 2), 2)

        def common_negll(lg, src=src):
            g = math.exp(lg)
            tot = 0.0
            for name in ("A16", "A8"):
                t = np.array([x[1] for x in src[name]], float)
                dd = np.array([x[2] for x in src[name]], bool)
                sc = (np.sum(t ** g) / dd.sum()) ** (1 / g)
                tot += weibull_loglik(t, dd, g, sc)
            return -tot
        res = optimize.minimize_scalar(common_negll, bounds=(-4, 4), method="bounded")
        g_common = math.exp(res.x)
        lr_shape = max(2 * (store["A16"]["loglik"] + store["A8"]["loglik"] + res.fun), 0)
        N[f"{tag}-shape-stat"] = fmt(lr_shape, 2)
        N[f"{tag}-shape-p"] = fmt(stats.chi2.sf(lr_shape, 1), 2)
        lr_scale = max(2 * (-res.fun - store["ABLAZE"]["loglik"]), 0)
        N[f"{tag}-scale-stat"] = fmt(lr_scale, 2)
        N[f"{tag}-scale-p"] = fmt(stats.chi2.sf(lr_scale, 1), 2)
        N[f"{tag}-common-shape"] = fmt(g_common, 2)
        for name in ("A16", "A8"):
            t = np.array([x[1] for x in src[name]], float)
            dd = np.array([x[2] for x in src[name]], bool)
            N[f"{tag}-common-{name}-scale"] = fmt((np.sum(t ** g_common) / dd.sum()) ** (1 / g_common), 1)
    # the same comparison in data written (GB) to the first failure
    gb = {s: [d["first"]["fdw"] * int(d["life"]["usable_bytes"]) / 1e9 for d in by_set[s]] for s in ("A16", "A8")}
    gfit = {s: fit_weibull(gb[s], [True] * len(gb[s])) for s in ("A16", "A8")}
    gfit["ABLAZE"] = fit_weibull(gb["A16"] + gb["A8"], [True] * (len(gb["A16"]) + len(gb["A8"])))
    lr_gb = 2 * (gfit["A16"]["loglik"] + gfit["A8"]["loglik"] - gfit["ABLAZE"]["loglik"])
    N["lrgb-cap-stat"] = fmt(lr_gb, 2)
    N["lrgb-cap-p"] = fmt(stats.chi2.sf(lr_gb, 2), 2)
    for s in ("A16", "A8"):
        N[f"gb-{s}-scale"] = fmt(gfit[s]["scale"], 0)
        N[f"gb-{s}-med"] = fmt(float(np.median(gb[s])), 0)
    # lost-file failures per folder of small files written
    folders = {}
    for s in ("A16", "A8"):
        per = [math.ceil(int(r["write_files"]) / 256) for d in by_set[s] for r in d["real"] if r["workload"] == "small"]
        folders[s] = sum(per)
        x = sum(1 for f in lost if f["set"] == s)
        N[f"folders-{s}"] = fmt_int(folders[s])
        N[f"lostrate-{s}"] = fmt(1e4 * x / folders[s], 1)
        N[f"folders-per-cycle-{s}"] = fmt_int(round(float(np.median(per))))
    x16 = sum(1 for f in lost if f["set"] == "A16")
    frac16 = folders["A16"] / (folders["A16"] + folders["A8"])
    p_two = 2 * min(stats.binom.sf(x16 - 1, len(lost), frac16), stats.binom.cdf(x16, len(lost), frac16))
    N["lostrate-p"] = fmt(min(p_two, 1.0), 2)
    for s in ("A16", "A8"):
        x = sum(1 for f in garbled if f["set"] == s and f["workload"] == "large")
        n = sum(1 for d in by_set[s] for r in d["real"] if r["workload"] == "large")
        N[f"garbled-large-share-{s}"] = fmt(100 * x / n, 0)
    lines = [r"\begin{tabular}{@{}lrrcccc@{}}", r"\toprule",
             r"Drives & $n$ & $r$ & $\hat\gamma$ (90\,\% CI) & $\hat\theta$ (90\,\% CI) & MTTF & $B_{10}$ \\",
             r"\midrule"]
    labels = {"A16": "A16", "A8": "A8 (346D)", "ABLAZE": "Both"}
    for title, store in (("Cycles to the first cycle failure", fits), ("Cycles to the end of life", efits)):
        lines.append(rf"\multicolumn{{7}}{{@{{}}l}}{{{title}}} \\")
        for name in ("A16", "A8", "ABLAZE"):
            f = store[name]
            lines.append(f"\\quad {labels[name]} & {f['n']} & {f['r']} & {fmt(f['shape'], 2)} "
                         f"({fmt(f['shape_ci'][0], 2)}--{fmt(f['shape_ci'][1], 2)}) & {fmt(f['scale'], 1)} "
                         f"({fmt(f['scale_ci'][0], 1)}--{fmt(f['scale_ci'][1], 1)}) & {fmt(f['mttf'], 1)} & "
                         f"{fmt(f['b10'], 1)} \\\\")
        if store is fits:
            lines.append(r"\addlinespace[2pt]")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (args.out / "tab_mle.tex").write_text("\n".join(lines) + "\n")

    # drives without a failure: Weibayes bounds, and the comparison with the 346D drives
    lines = [r"\begin{tabular}{@{}lrrrrrr@{}}", r"\toprule",
             r"Drives & $n$ & Cycles & $\gamma=1.5$ & $\gamma=2$ & $\gamma=3$ & FDW, $\gamma=2$ \\", r"\midrule"]
    for name in ("A8U", "S8"):
        t = [x[1] for x in sets[name]]
        dd = [x[2] for x in sets[name]]
        fdw_c = float(np.median([d["fdw"] / len(d["real"]) for d in by_set[name]]))
        b = {g: weibayes(t, dd, g) for g in (1.5, 2.0, 3.0)}
        for g, key in ((1.5, "g15"), (2.0, "g2"), (3.0, "g3")):
            N[f"theta-{name}-{key}"] = fmt(b[g], 0)
        N[f"fdw-{name}-g2"] = fmt(b[2.0] * fdw_c, 0)
        N[f"fdw-per-cycle-{name}"] = fmt(fdw_c, 2)
        N[f"cycles-{name}"] = fmt_int(sum(t))
        N[f"cycles-{name}-min"] = min(t)
        N[f"cycles-{name}-max"] = max(t)
        N[f"fdw-{name}-min"] = fmt(min(d["fdw"] for d in by_set[name]), 0)
        N[f"fdw-{name}-max"] = fmt(max(d["fdw"] for d in by_set[name]), 0)
        lines.append(f"{SET_NAMES[name]} & {len(t)} & {fmt_int(sum(t))} & {fmt(b[1.5], 0)} & {fmt(b[2.0], 0)} & "
                     f"{fmt(b[3.0], 0)} & {fmt(b[2.0] * fdw_c, 0)} \\\\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (args.out / "tab_bounds.tex").write_text("\n".join(lines) + "\n")
    N["ratio-A8U-theta"] = fmt(float(N.items["theta-A8U-g2"]) / fits["A8"]["scale"], 0)
    N["ratio-S8-theta"] = fmt(float(N.items["theta-S8-g2"]) / fits["ABLAZE"]["scale"], 0)
    pair = lambda s: [(float(x[1]), x[2]) for x in sets[s]]  # noqa: E731
    N["folders-left"] = sum(1 for d in D.values() for e in d["events"]
                            if e["type"] == "note" and "cannot be removed" in e["detail"].get("text", ""))
    for a, b, tag in (("A8", "A8U", "A8"), ("ABLAZE", "S8", "S8"), ("ABLAZE", "A8U", "ABCD"), ("A8", "S8", "A8S8")):
        chi, p = logrank(pair(a), pair(b))
        N[f"logrank-{tag}-stat"] = fmt(chi, 1)
        N[f"logrank-{tag}-p"] = fmt_p(p)
    # under the 346D fit for the 8 GB drives, the chance that a drive survives the cycles of the ABCD drives
    f8 = fits["A8"]
    surv = [math.exp(-(x[1] / f8["scale"]) ** f8["shape"]) for x in sets["A8U"]]
    N["p-A8U-survive"] = fmt_p(float(np.prod(surv)))
    N["R-A8-at-A8U-min"] = fmt_p(math.exp(-(min(x[1] for x in sets["A8U"]) / f8["scale"]) ** f8["shape"]))

    # -- throughput ---------------------------------------------------------------------------
    # baseline of every drive: median of its first two passing cycles of a workload (as for D1)
    def base(d, w, key="write_mbps", n=2):
        rows = [float(r[key]) for r in d["passes"] if r["workload"] == w][:n]
        return float(np.median(rows)) if rows else float("nan")
    lines = [r"\begin{tabular}{@{}lrrrrrrrr@{}}", r"\toprule",
             r"& \multicolumn{2}{c}{Large} & \multicolumn{2}{c}{Medium} & \multicolumn{4}{c}{Small} \\",
             r"\cmidrule(lr){2-3}\cmidrule(lr){4-5}\cmidrule(l){6-9}",
             r"Drives & Write & Read & Write & Read & Write & Read & Del./s & Hours \\", r"\midrule"]
    for s in SETS:
        cells = []
        for w in WORKLOADS:
            wm = float(np.nanmedian([base(d, w) for d in by_set[s]]))
            rm = float(np.nanmedian([base(d, w, "verify_mbps") for d in by_set[s]]))
            N[f"speed-{s}-{w}-write"] = fmt(wm, 1)
            N[f"speed-{s}-{w}-read"] = fmt(rm, 1)
            cells += [fmt(wm, 1), fmt(rm, 1)]
            if w == "small":
                dl = float(np.nanmedian([base(d, w, "delete_fps") for d in by_set[s]]))
                hh = float(np.nanmedian([base(d, w, "duration_s") for d in by_set[s]])) / 3600
                N[f"speed-{s}-small-del"] = fmt(dl, 0)
                N[f"speed-{s}-small-hours"] = fmt(hh, 1)
                cells += [fmt(dl, 0), fmt(hh, 1)]
        lines.append(f"{SET_NAMES[s]} & " + " & ".join(cells) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (args.out / "tab_speed.tex").write_text("\n".join(lines) + "\n")
    for s in ("A8U", "S8"):  # end of the test, with few drives per hub
        for w in ("large",):
            last = [float(np.median([float(r["write_mbps"]) for r in d["passes"] if r["workload"] == w][-3:]))
                    for d in by_set[s]]
            N[f"speed-{s}-{w}-write-last"] = fmt(float(np.median(last)), 1)

    # write throughput before and after the first failure of each mode
    steps = []
    for d in ablaze:
        modes = [r["mode"] for r in d["fails"]]
        ref_mode = "lost" if "lost" in modes else "garbled"
        k1 = next(r["k"] for r in d["fails"] if r["mode"] == ref_mode)
        row = dict(drive=d["id"], set=d["set"], mode=ref_mode, k1=k1)
        for w in WORKLOADS:
            b = [float(r["write_mbps"]) for r in d["passes"] if r["workload"] == w and r["k"] < k1]
            a = [float(r["write_mbps"]) for r in d["passes"] if r["workload"] == w and r["k"] > k1]
            row[w] = (float(np.median(b)) if b else None, float(np.median(a)) if a else None)
        row["ok"] = any(row[w][0] is not None and row[w][1] is not None for w in ("large", "medium"))
        steps.append(row)
    lines = [r"\begin{tabular}{@{}lrlll@{}}", r"\toprule",
             r"Drive & Cycle & Large & Medium & Small \\", r"\midrule",
             r"\multicolumn{5}{@{}l}{Before and after the first lost-file failure} \\"]
    ratios = {"lost": [], "garbled": []}
    small_ratios = {"lost": [], "garbled": []}
    for mode in ("lost", "garbled"):
        if mode == "garbled":
            lines += [r"\addlinespace[2pt]", r"\multicolumn{5}{@{}l}{Before and after the first failure, "
                      r"drives with garbled data only} \\"]
        for row in steps:
            if row["mode"] != mode or not row["ok"]:
                continue
            cells = []
            for w in WORKLOADS:
                b, a = row[w]
                if b is None or a is None:
                    cells.append("--")
                    continue
                chg = 100 * (a / b - 1)
                if w == "small":
                    small_ratios[mode].append(a / b)
                else:
                    ratios[mode].append(a / b)
                pct = f"{chg:+.0f}".replace("-", "$-$") if round(chg) != 0 else "0"
                cells.append(f"{fmt(b, 1)} $\\to$ {fmt(a, 1)} ({pct}\\,\\%)")
            lines.append(f"\\quad {row['drive']} & {row['k1']} & " + " & ".join(cells) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    (args.out / "tab_steps.tex").write_text("\n".join(lines) + "\n")
    N["steps-lost-n"] = sum(1 for r in steps if r["mode"] == "lost" and r["ok"])
    N["steps-garbled-n"] = sum(1 for r in steps if r["mode"] == "garbled" and r["ok"])
    N["steps-lost-all-n"] = sum(1 for r in steps if r["mode"] == "lost")
    N["lost-ratio-min"] = fmt(100 * min(ratios["lost"]), 0)
    N["lost-ratio-max"] = fmt(100 * max(ratios["lost"]), 0)
    N["lost-ratio-med"] = fmt(100 * float(np.median(ratios["lost"])), 0)
    N["garbled-ratio-min"] = fmt(100 * min(ratios["garbled"]), 0)
    N["garbled-ratio-max"] = fmt(100 * max(ratios["garbled"]), 0)
    N["lost-small-min"] = fmt(100 * min(small_ratios["lost"]), 0)
    N["lost-small-max"] = fmt(100 * max(small_ratios["lost"]), 0)
    no_pass = [d["id"] for d in ablaze if not d["passes"]]
    N["no-pass"] = ", ".join(no_pass)
    for s in ("A16", "A8"):
        lr = [r for r in steps if r["set"] == s and r["mode"] == "lost" and None not in r["large"]]
        if lr:
            N[f"lost-{s}-large-before"] = fmt(float(np.median([r["large"][0] for r in lr])), 1)
            N[f"lost-{s}-large-after"] = fmt(float(np.median([r["large"][1] for r in lr])), 1)
    # read throughput of large files before and after the first lost-file failure (16 GB drives)
    rb, ra = [], []
    for row in steps:
        if row["mode"] != "lost" or row["set"] != "A16" or None in row["large"]:
            continue
        d = D[row["drive"]]
        rb.append(float(np.median([float(r["verify_mbps"]) for r in d["passes"]
                                   if r["workload"] == "large" and r["k"] < row["k1"]])))
        ra.append(float(np.median([float(r["verify_mbps"]) for r in d["passes"]
                                   if r["workload"] == "large" and r["k"] > row["k1"]])))
    N["lost-A16-read-before"] = fmt(float(np.median(rb)), 1)
    N["lost-A16-read-after"] = fmt(float(np.median(ra)), 1)
    # the survivors gained speed as other drives left the hubs
    for s in ("A8U", "S8"):
        g = []
        for d in by_set[s]:
            ws = [float(r["write_mbps"]) for r in d["passes"] if r["workload"] == "large"]
            g.append(float(np.median(ws[-3:])) / float(np.median(ws[:2])))
        N[f"gain-{s}-large"] = fmt(100 * float(np.median(g)), 0)
    # warning signs before the first failure
    pre_slow = sum(1 for d in ablaze for e in d["slow"] if int(e["cycle"]) < d["first"]["cycle"])
    pre_tr = sum(1 for d in ablaze for e in d["events"] if e["type"] == "transient" and int(e["cycle"]) < d["first"]["cycle"])
    N["pre-slow"] = pre_slow
    N["pre-transient"] = pre_tr

    N.write(args.out / "numbers.tex")

    # =====================================================================================
    # figures
    # =====================================================================================
    for d in D.values():
        d["out"] = True  # every drive ran the whole test: draw all IDs alike
    RF.fig_rig(D, R["host"], args.out)
    RF.fig_cycle(args.out)
    F3.fig_timeline(D, R, order, args.out, parse)
    F3.fig_km(sets, km, args.out)
    F3.fig_weibull(sets, lsfits, args.out, johnson_ranks)
    F3.fig_failures(lost, garbled, args.out)
    F3.fig_degradation(D, steps, args.out)
    print("wrote", args.out)
    for k in ("event-h", "event-back-s", "cycles-total", "cycle-failures", "tb-written", "files-verified-m",
              "lr-cap-p", "lreol-cap-p", "logrank-A8-p", "logrank-S8-p", "p-lost-small", "p-garbled-large",
              "theta-S8-g2", "theta-A8U-g2", "lost-ratio-min", "lost-ratio-max", "garbled-ratio-min",
              "garbled-ratio-max"):
        print(f"  {k} = {N.items.get(k)}")
    for tag, store in (("first", fits), ("eol", efits)):
        for name, f in store.items():
            print(f"  {tag} {name}: n={f['n']} r={f['r']} shape={f['shape']:.2f} {f['shape_ci']} "
                  f"scale={f['scale']:.1f} {f['scale_ci']} mttf={f['mttf']:.1f} b10={f['b10']:.1f}")


if __name__ == "__main__":
    main()
