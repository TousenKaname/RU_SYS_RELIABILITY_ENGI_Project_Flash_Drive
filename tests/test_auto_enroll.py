"""One-click enrollment: the plan is read from the sticks that are really plugged in."""

from __future__ import annotations

import dataclasses

import pytest

from flashrel.config import Prior, with_plan
from flashrel.controller import Controller
from flashrel.intake import auto_plan, candidates, enroll, enroll_all, plan_signature
from flashrel.platform.sim import SimPlatform
from flashrel.store import CampaignStore, read_json

from conftest import CONFIG


def _rig_as_delivered(tmp_path, campaign):
    """What the operator has: two A16 sticks were not in the box, so the two spares fill
    their ports and all 20 sticks sit on the hubs."""
    plat = SimPlatform(str(tmp_path / "sim"), speed=1000)
    plat.create_rig(campaign, seed=5)
    by_hint = {d["hint"]: d for d in plat.devices()}
    for unit in by_hint:
        plat.update_device(by_hint[unit]["serial"], fail_after_ops=None)
    for missing, spare in (("A16-11", "A8-09"), ("A16-12", "A8-15")):
        slot = campaign.slot_of(missing)
        plat.unplug(by_hint[missing]["serial"], None)
        plat.move(by_hint[spare]["serial"], slot.hub, slot.port)
    return plat, CampaignStore(tmp_path / "data", campaign.name), {d["hint"]: d for d in plat.devices()}


def test_plan_follows_the_sticks(tmp_path, sim_campaign):
    plat, cs, by_hint = _rig_as_delivered(tmp_path, sim_campaign)
    plan = auto_plan(sim_campaign, cs, plat, plat.inventory())
    assert not plan["problems"] and not plan["skipped"]
    groups = [s["group"] for s in plan["sticks"]]
    assert (groups.count("A16"), groups.count("A8"), groups.count("S8")) == (8, 10, 2)
    assert {h: v["sticks"] for h, v in plan["hubs"].items()} == {"A": 10, "B": 10}
    by_serial = {s["serial"]: s for s in plan["sticks"]}
    for hint, dev in by_hint.items():
        if dev["serial"] not in by_serial:
            continue
        s = by_serial[dev["serial"]]
        assert s["group"] == dev["group"]                      # an 8 GB stick never takes a 16 GB ID
        assert (s["hub"], s["port"]) == (dev["hub"], dev["port"])
        assert sim_campaign.group_of(s["drive"]).id == dev["group"]
    campaign = with_plan(sim_campaign, plan["slots"])
    assert len(campaign.test_drives()) == 20 and not campaign.spares
    result = enroll_all(campaign, cs, plat, plan, plat.inventory())
    assert len(result["enrolled"]) == 20 and not result["failed"]
    for s in plan["sticks"]:
        rec = cs.drive(s["drive"]).load_intake()
        assert (rec["hub"], rec["port"], rec["role"], rec["group"]) == (s["hub"], s["port"], "test", s["group"])

    again = auto_plan(campaign, cs, plat, plat.inventory())   # nothing is formatted twice
    assert {s["action"] for s in again["sticks"]} == {"keep"}
    assert sorted(x[:2] for x in plan_signature(again)) == sorted(x[:2] for x in plan_signature(plan))
    assert enroll_all(campaign, cs, plat, again, plat.inventory())["enrolled"] == []


def test_wrong_manual_enrollment_is_put_right(tmp_path, sim_campaign):
    plat, cs, by_hint = _rig_as_delivered(tmp_path, sim_campaign)
    cands = {c["serial"]: c for c in candidates(sim_campaign, cs, plat)}
    sandisk = cands[by_hint["S8-01"]["serial"]]
    enroll(sim_campaign, cs, plat, "A8-06", guid=sandisk["guid"], serial=sandisk["serial"])  # the old flow allowed it
    plan = auto_plan(sim_campaign, cs, plat, plat.inventory())
    stick = next(s for s in plan["sticks"] if s["serial"] == sandisk["serial"])
    assert stick["group"] == "S8" and stick["drive"].startswith("S8-") and stick["action"] == "enroll"
    campaign = with_plan(sim_campaign, plan["slots"])
    result = enroll_all(campaign, cs, plat, plan, plat.inventory())
    assert not result["failed"] and len(result["enrolled"]) == 20
    a806 = cs.drive("A8-06").load_intake()
    assert a806 and a806["usb_serial"] != sandisk["serial"] and a806["group"] == "A8"
    assert list((cs.dir / "discarded").iterdir())             # the wrong record is kept aside, not lost


def test_run1_sticks_are_known_by_serial_and_strangers_left_alone(tmp_path, sim_campaign):
    plat, cs, by_hint = _rig_as_delivered(tmp_path, sim_campaign)
    prior = {"S8-01": Prior(cycles=26, usb_serial=by_hint["S8-02"]["serial"]),   # crossed on purpose
             "S8-02": Prior(cycles=23, usb_serial="NOT-PLUGGED-IN")}
    campaign = dataclasses.replace(sim_campaign, prior=prior)
    a8 = by_hint["A8-06"]
    plat.update_device(a8["serial"], hub="S", port=1)          # a stick on a third hub
    plan = auto_plan(campaign, cs, plat, plat.inventory())
    by_serial = {s["serial"]: s for s in plan["sticks"]}
    assert by_serial[by_hint["S8-02"]["serial"]]["drive"] == "S8-01"
    reasons = {x["serial"]: x["reason"] for x in plan["skipped"]}
    assert "not one of the run-1 drives" in reasons[by_hint["S8-01"]["serial"]]
    assert "not on one of the 2 hubs" in reasons[a8["serial"]]
    assert len(plan["sticks"]) == 18


def test_controller_enrolls_all_and_keeps_the_plan(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", str(CONFIG.parent.parent / "src"))

    def make():
        plat = SimPlatform(str(tmp_path / "sim"), speed=1000)
        return Controller(config_path=str(CONFIG), data_dir=str(tmp_path / "data"),
                          exports_dir=str(tmp_path / "exp"), platform=plat,
                          package_dir=str(CONFIG.parent.parent), sim_root=str(tmp_path / "sim"),
                          sim_speed=1000, sim_hours=0.01), plat

    def job(ctrl, kind, **args):
        return ctrl._run_job(type("J", (), {"args": args, "kind": kind, "progress": ""})())

    ctrl, plat = make()
    try:
        by_hint = {d["hint"]: d for d in plat.devices()}
        for missing in ("A16-11", "A16-12"):
            plat.unplug(by_hint[missing]["serial"], None)
        plan = job(ctrl, "autoplan")
        assert len(plan["sticks"]) == 18 and len(plan["skipped"]) == 2   # the spares sit on the bench hub
        with pytest.raises(RuntimeError, match="sticks changed"):
            job(ctrl, "enroll_all", expect=[["x", "A8-06", "enroll"]])
        result = job(ctrl, "enroll_all", expect=plan_signature(plan))
        assert len(result["enrolled"]) == 18 and not result["failed"]
        assert len(ctrl.campaign.test_drives()) == 18 and set(ctrl.procs) == set(ctrl.campaign.test_drives())
        ready = ctrl.readiness()
        assert ready["ready"], ready
        snap = ctrl._build_snapshot()
        assert snap["kpi"]["test_drives"] == 18 and snap["host"]["plan_source"] == "auto"
        assert "A16-12" not in snap["drives"] and "A16-11" not in snap["drives"]
        slots = [(s.hub, s.port, s.drive) for s in ctrl.campaign.slots]
    finally:
        ctrl.lock.release()
    ctrl2, _ = make()                                          # a restart before the start keeps the plan
    try:
        assert [(s.hub, s.port, s.drive) for s in ctrl2.campaign.slots] == slots
        assert ctrl2.start_test(force=True)["ok"]
        frozen = read_json(ctrl2.cstore.campaign_json)
        assert len(frozen["slots"]) == 18 and frozen["spares"] == []
    finally:
        ctrl2._stop_all_workers("test over", wait=20.0)
        ctrl2.lock.release()
