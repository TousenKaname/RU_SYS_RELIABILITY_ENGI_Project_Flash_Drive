"""Intake: find candidate drives, format them, write identity and sentinel, record a baseline.

Safety comes first, because formatting the wrong disk destroys data. A volume is
formatted only when every check passes: it sits on the USB bus, it is not on the
system disk, it has a file system Windows can read (a RAW, BitLocker-locked or foreign
volume tells nothing about itself, so it is never formatted by the rig), its size fits
the drive's group (+-15 % of the nominal capacity), it is not already enrolled as
another drive, and the operator picked exactly this volume (its USB serial number) for
exactly this drive ID. A reused run-1 drive must also show its run-1 serial number.
The format names the volume by its GUID path, and the result is accepted only from the
same volume and the same USB serial number.
"""

from __future__ import annotations

import base64
import os
import secrets
from typing import Any

from flashrel import __version__
from flashrel.config import Campaign
from flashrel.failure import DriveState, Status
from flashrel.payload import identity_bytes, sentinel_bytes
from flashrel.platform import Platform, Unsupported, Volume
from flashrel.sentinel import (IDENTITY_FILE, SENTINEL_FILE, SentinelChecker, intake_baseline,
                               read_identity, sha256)
from flashrel.store import CampaignStore, atomic_write_json, read_json
from flashrel.timeutil import iso

SIZE_TOLERANCE = 0.15


class IntakeError(RuntimeError):
    pass


def enrolled_drives(campaign: Campaign, cstore: CampaignStore) -> dict[str, dict[str, Any]]:
    out = {}
    for unit in campaign.all_units():
        intake = read_json(cstore.dir / "drives" / unit / "intake.json")
        if intake:
            out[unit] = intake
    return out


def _inventory_by_serial(cstore: CampaignStore) -> dict[str, dict[str, Any]]:
    inv = read_json(cstore.host_dir / "inventory.json", {}) or {}
    return {d.get("serial", ""): d for d in inv.get("disks", []) if d.get("serial")}


def candidates(campaign: Campaign, cstore: CampaignStore, platform: Platform,
               disks: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """USB volumes that could be enrolled, with every fact the operator needs to decide.

    With ``disks`` (a fresh USB inventory) the location of each stick is taken from its
    disk number, which also works when the sticks of a lot share one serial number."""
    enrolled = enrolled_drives(campaign, cstore)
    tokens = {i.get("token"): d for d, i in enrolled.items()}
    serials = {i.get("usb_serial"): d for d, i in enrolled.items()
               if i.get("usb_serial") and i.get("serial_unique", True)}
    inv = _inventory_by_serial(cstore)
    out = []
    for vol in platform.list_volumes():
        info = platform.storage_info(vol.root)
        if info is None or info.bus != "USB" or info.system_disk:
            continue
        ident = read_identity(vol) if vol.fs else None
        enrolled_as = ""
        if ident and ident.get("campaign") == campaign.name and ident.get("token") in tokens:
            enrolled_as = tokens[ident["token"]]
        elif info.serial and info.serial in serials and not vol.fs:
            enrolled_as = serials[info.serial]  # lost its file system: known by serial only
        if disks is not None:
            disk = match_disk(disks, info.disk_number, info.serial) or {}
        else:
            disk = inv.get(info.serial, {})
        out.append({
            "root": vol.root, "letter": vol.letter, "guid": vol.guid, "label": vol.label,
            "fs": vol.fs, "total": vol.total, "free": vol.free, "cluster": vol.cluster,
            "serial": info.serial, "vendor": info.vendor, "product": info.product,
            "removable": info.removable_media, "enrolled_as": enrolled_as,
            "disk_number": info.disk_number, "model": disk.get("model", ""),
            "old_identity": (ident or {}).get("drive_id", "") if not enrolled_as else "",
            "hub_key": disk.get("hub_key", ""), "port_chain": disk.get("port_chain", ""),
            "removal_policy": disk.get("removal_policy"),
        })
    return out


def _find_volume(platform: Platform, guid: str, root: str) -> Volume | None:
    for vol in platform.list_volumes():
        if (guid and vol.guid == guid) or (root and vol.root == root):
            return vol
    return None


def preflight(campaign: Campaign, cstore: CampaignStore, platform: Platform, drive_id: str,
              vol: Volume, serial: str) -> tuple[list[str], list[str]]:
    """(blocking problems, warnings) for enrolling ``vol`` as ``drive_id``."""
    problems: list[str] = []
    warnings: list[str] = []
    if drive_id not in campaign.all_units():
        problems.append(f"{drive_id} is not a unit of campaign {campaign.name}")
        return problems, warnings
    info = platform.storage_info(vol.root)
    if info is None:
        problems.append("cannot query the storage device (bus type, serial number)")
        return problems, warnings
    if info.bus != "USB":
        problems.append(f"not a USB device (bus {info.bus})")
    if info.system_disk:
        problems.append("this volume is on the system disk")
    if serial and info.serial != serial:
        problems.append("the selected volume changed (serial number differs); pick it again")
    if not vol.fs:
        problems.append("Windows cannot read a file system on this volume (RAW, BitLocker-locked or a "
                        "foreign format), so its size and content cannot be checked: if it really is a "
                        "new test stick, format it by hand first (exFAT), then retry")
    elif not vol.total:
        problems.append("the size of this volume cannot be read; unplug it, plug it in again and retry")
    else:
        problems.extend(_size_problems(campaign, drive_id, vol.total))
    enrolled = enrolled_drives(campaign, cstore)
    ident = read_identity(vol) if vol.fs else None
    for other, intake in enrolled.items():
        if other == drive_id:
            continue
        if ident and ident.get("campaign") == campaign.name and ident.get("token") == intake.get("token"):
            problems.append(f"this stick is already enrolled as {other}")
        elif info.serial and intake.get("usb_serial") == info.serial:
            warnings.append(f"USB serial {info.serial} was also reported by {other}: serial numbers "
                            "of this lot are not unique, so drives are told apart by identity file "
                            "and port only")
    prior = campaign.prior.get(drive_id)
    if prior and prior.usb_serial and info.serial and prior.usb_serial != info.serial:
        problems.append(f"{drive_id} is a run-1 drive with USB serial {prior.usb_serial}, but this "
                        f"stick reports {info.serial}: wrong stick?")
    if drive_id in enrolled:
        warnings.append(f"{drive_id} is already enrolled; enrolling again replaces its baseline")
    if not platform.supports_format or not platform.is_admin():
        if vol.fs != "exFAT" or (vol.cluster and vol.cluster != 32768):
            problems.append("no administrator rights to format: format it by hand first "
                            "(exFAT, allocation unit 32 KB, quick format), then retry")
    return problems, warnings


def _size_problems(campaign: Campaign, drive_id: str, size: int) -> list[str]:
    nominal = campaign.nominal_bytes(drive_id)
    if (1 - SIZE_TOLERANCE) * nominal <= size <= (1 + SIZE_TOLERANCE) * nominal:
        return []
    return [f"size {size / 1e9:.2f} GB does not fit a {nominal / 1e9:.3g} GB drive "
            f"({campaign.group_of(drive_id).id}): is this the stick labelled {drive_id}?"]


def enroll(campaign: Campaign, cstore: CampaignStore, platform: Platform, drive_id: str, *,
           guid: str = "", root: str = "", serial: str = "", progress=lambda text: None,
           disks: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    vol = _find_volume(platform, guid, root)
    if vol is None:
        raise IntakeError("the selected volume is no longer present")
    problems, warnings = preflight(campaign, cstore, platform, drive_id, vol, serial)
    if problems:
        raise IntakeError("; ".join(problems))
    info = platform.storage_info(vol.root)
    assert info is not None
    fmt: dict[str, Any] = {"method": "none"}
    if platform.supports_format and platform.is_admin():
        progress("formatting (exFAT, 32 KiB clusters, quick)")
        try:
            fmt = {"method": "format-volume", **platform.format_volume(vol, drive_id)}
        except (Unsupported, OSError, RuntimeError) as exc:
            raise IntakeError(f"format failed: {exc}") from None
        vol = _wait_volume(platform, vol, info.serial)
        late = _size_problems(campaign, drive_id, vol.total)
        if late:
            raise IntakeError(f"after the format: {late[0]} (the stick is formatted but not enrolled)")
    else:
        leftovers = [n for n in os.listdir(vol.root) if n.lower() not in ("system volume information",)]
        if leftovers:
            raise IntakeError(f"the volume is not empty ({', '.join(leftovers[:5])}); format it by hand")
        fmt = {"method": "manual (no administrator rights)"}
    if vol.fs != "exFAT":
        warnings.append(f"file system is {vol.fs!r}, not exFAT")
    group = campaign.group_of(drive_id)
    token = secrets.token_hex(8)
    identity = {"drive_id": drive_id, "campaign": campaign.name, "group": group.id,
                "token": token, "enrolled_at": iso(), "software": f"flashrel {__version__}",
                "nominal_gb": group.capacity_gb}
    ident_bytes = identity_bytes(identity)
    sentinel_size = campaign.sentinel.file_size
    sent_bytes = sentinel_bytes(drive_id, token, sentinel_size)
    progress("writing identity and sentinel files")
    platform.write_file(os.path.join(vol.root, IDENTITY_FILE), [ident_bytes], sync=True)
    platform.write_file(os.path.join(vol.root, SENTINEL_FILE),
                        [sent_bytes[i:i + 1024 * 1024] for i in range(0, len(sent_bytes), 1024 * 1024)],
                        sync=True)
    vol = _find_volume(platform, vol.guid, vol.root) or vol
    slot = campaign.slot_of(drive_id)
    prior = campaign.prior.get(drive_id)
    record: dict[str, Any] = {
        "drive_id": drive_id, "campaign": campaign.name, "group": group.id, "brand": group.brand,
        "model": group.model, "capacity_gb": group.capacity_gb, "role": campaign.role(drive_id),
        "hub": slot.hub if slot else "", "port": slot.port if slot else 0,
        "enrolled_at": iso(), "software": __version__, "token": token,
        "identity_b64": base64.b64encode(ident_bytes).decode("ascii"),
        "identity_sha256": sha256(ident_bytes), "sentinel_size": sentinel_size,
        "sentinel_sha256": sha256(sent_bytes), "volume": vol.to_json(), "usable_bytes": vol.total,
        "usb_serial": info.serial, "serial_unique": True, "vendor": info.vendor,
        "product": info.product, "revision": info.revision, "bus": info.bus,
        "disk_number": info.disk_number, "format": fmt,
        "prior": prior.__dict__ if prior else None, "warnings": warnings,
    }
    progress("reading the files back around the cache")
    checker = SentinelChecker(platform, {**record, "exfat": {}}, campaign.sentinel)
    first = checker.check(vol)
    if not first.ok:
        raise IntakeError(f"the files just written do not read back correctly: {first.detail}")
    progress("recording the exFAT baseline")
    record["exfat"] = intake_baseline(platform, vol) if campaign.sentinel.raw_checks else {"ok": False,
                                                                                           "error": "disabled"}
    if not record["exfat"].get("ok"):
        warnings.append(f"raw file-system checks off for this drive: {record['exfat'].get('error')}")
    progress("reading USB location and removal policy")
    record.update(_device_facts(platform, platform.storage_info(vol.root) or info, warnings, disks))
    _hub_consistency(campaign, cstore, record, warnings)
    _mark_duplicate_serials(campaign, cstore, record)
    ds = cstore.drive(drive_id)
    ds.save_intake(record)
    state = DriveState(drive_id, status=Status.ENROLLED.value)
    ds.save_state(state.to_json())
    ds.event("enrolled", 0, role=record["role"], hub=record["hub"], port=record["port"],
             usb_serial=info.serial, usable_bytes=vol.total, removal_policy=record.get("removal_policy"),
             hub_key=record.get("hub_key"), raw_checks=record["exfat"].get("ok"), warnings=warnings)
    cstore.operator("enroll", drive=drive_id, serial=info.serial, letter=vol.letter, warnings=warnings)
    return record


def _wait_volume(platform: Platform, before: Volume, serial: str, timeout: float = 60.0) -> Volume:
    """The formatted volume: the same GUID path (a format keeps the partition), on the stick
    with the same USB serial number. A letter alone proves nothing: it moves between sticks."""
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for vol in platform.list_volumes():
            if vol.guid != before.guid or not vol.fs:
                continue
            info = platform.storage_info(vol.root)
            if serial and (info is None or info.serial != serial):
                raise IntakeError("after the format a different stick answers at this volume: "
                                  "nothing was enrolled; check which stick was formatted")
            return vol
        time.sleep(1.0)
    raise IntakeError("the volume did not come back after the format")


def _same_serial(a: str, b: str) -> bool:
    """Windows reports one serial number through two interfaces; they may differ in case or blanks."""
    def norm(x: str) -> str:
        return "".join(str(x).split()).upper()
    return norm(a) == norm(b)


def match_disk(disks: list[dict[str, Any]], disk_number: int | None, serial: str) -> dict[str, Any] | None:
    """The inventory entry of a stick: by disk number (unique at this moment), the serial
    only as a cross-check; by serial alone only when exactly one disk carries it."""
    if disk_number is not None:
        disk = next((d for d in disks if d.get("number") == disk_number), None)
        if disk is not None and (not serial or not disk.get("serial") or _same_serial(disk["serial"], serial)):
            return disk
        return None
    same = [d for d in disks if serial and _same_serial(d.get("serial") or "", serial)]
    return same[0] if len(same) == 1 else None


def _device_facts(platform: Platform, info, warnings: list[str],
                  disks: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if not platform.supports_inventory:
        return {}
    if disks is None:
        try:
            disks = platform.inventory()
        except Exception as exc:  # PowerShell missing or blocked: the rig still works
            warnings.append(f"USB location unavailable: {exc}")
            return {}
    disk = match_disk(disks, info.disk_number, info.serial)
    if disk is None:
        warnings.append("this stick could not be matched in the USB inventory (location unknown; "
                        "the recovery protocol will not restart it)")
        return {}
    policy = disk.get("removal_policy")
    if policy not in (None, 3):
        warnings.append(f"Windows removal policy is {policy}, not 3 (quick removal): this port "
                        "is treated differently (see run 1, port W3); move the hub to another port")
    return {k: disk.get(k) for k in ("usb_instance", "disk_instance", "hub_instance", "hub_name",
                                     "location_info", "location_paths", "hub_key", "port_chain",
                                     "removal_policy", "vid_pid", "model")}


def _hub_consistency(campaign: Campaign, cstore: CampaignStore, record: dict[str, Any],
                     warnings: list[str]) -> None:
    """Drives planned for one hub must share one hub key; the two hubs must differ."""
    key = record.get("hub_key")
    if not key or not record.get("hub"):
        return
    for other, intake in enrolled_drives(campaign, cstore).items():
        if other == record["drive_id"] or not intake.get("hub_key") or not intake.get("hub"):
            continue
        same_hub = intake["hub"] == record["hub"]
        same_key = intake["hub_key"] == key
        if same_hub and not same_key:
            warnings.append(f"{other} (also hub {record['hub']}) sits behind another PC port "
                            f"({intake['hub_key']}): is this drive in the right hub?")
            return
        if not same_hub and same_key:
            warnings.append(f"{other} (hub {intake['hub']}) sits behind the same PC port: are both "
                            "hubs plugged into the same port or daisy-chained?")
            return


def _mark_duplicate_serials(campaign: Campaign, cstore: CampaignStore, record: dict[str, Any]) -> None:
    serial = record.get("usb_serial")
    if not serial:
        record["serial_unique"] = False
        return
    for other, intake in enrolled_drives(campaign, cstore).items():
        if other != record["drive_id"] and intake.get("usb_serial") == serial:
            record["serial_unique"] = False
            intake["serial_unique"] = False
            atomic_write_json(cstore.dir / "drives" / other / "intake.json", intake)


# -- automatic plan -------------------------------------------------------------------------
# The operator plugs every stick into the hubs in any order. The rig then reads what each
# stick is (a reused run-1 drive by its USB serial number, the brand from the device
# strings, 16 GB or 8 GB from the size) and where it sits (which hub from the PC port the
# hub hangs on, which port from the path through the hub), and writes the plan from that.

def _chain_key(chain: str) -> tuple:
    return tuple(int(p) if p.isdigit() else 10**6 for p in (chain or "").split(".") if p != "")


def _classify(campaign: Campaign, cand: dict[str, Any]) -> tuple[str, str, str]:
    """(group id, fixed drive id or "", reason when it cannot be used)."""
    by_serial = {p.usb_serial: unit for unit, p in campaign.prior.items() if p.usb_serial}
    serial = cand.get("serial") or ""
    if serial and serial in by_serial:
        unit = by_serial[serial]
        return campaign.group_of(unit).id, unit, ""
    if not cand.get("fs"):
        return "", "", "Windows reads no file system on it (RAW): format it by hand (exFAT) first"
    if not cand.get("total"):
        return "", "", "its size cannot be read: unplug it and plug it in again"
    text = " ".join(str(cand.get(k) or "") for k in ("vendor", "product", "model")).lower()
    reused = {g.id for g in campaign.groups.values()
              if g.units and all(campaign.prior.get(u) and campaign.prior[u].usb_serial for u in g.units)}
    branded = [g for g in campaign.groups.values() if g.brand and g.brand.lower() in text]
    for g in branded:
        if g.id in reused:
            return "", "", (f"a {g.brand} stick, but its USB serial number {serial or '(none)'} is not one "
                            f"of the run-1 drives ({', '.join(g.units)})")
    pool = [g for g in (branded or campaign.groups.values()) if g.id not in reused]
    size = cand["total"]
    fit = [g for g in pool if abs(size / (g.capacity_gb * 1000**3) - 1) <= SIZE_TOLERANCE]
    if not fit:
        want = ", ".join(sorted({f"{g.capacity_gb:g} GB" for g in pool}))
        return "", "", f"size {size / 1e9:.2f} GB fits no group of this test ({want})"
    return fit[0].id, "", ""


def auto_plan(campaign: Campaign, cstore: CampaignStore, platform: Platform,
              disks: list[dict[str, Any]]) -> dict[str, Any]:
    """The plan read from the sticks that are plugged in. Nothing is written."""
    enrolled = enrolled_drives(campaign, cstore)
    sticks: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    problems: list[str] = []
    warnings: list[str] = []

    def skip(cand: dict[str, Any], reason: str) -> None:
        skipped.append({k: cand.get(k) for k in ("letter", "label", "fs", "total", "serial", "vendor",
                                                 "product", "hub_key", "port_chain", "enrolled_as")}
                       | {"reason": reason})

    for cand in candidates(campaign, cstore, platform, disks):
        group, fixed, reason = _classify(campaign, cand)
        if reason:
            skip(cand, reason)
        elif not cand.get("hub_key"):
            skip(cand, "its USB location cannot be read (which hub it is on is unknown)")
        elif not cand.get("port_chain"):
            skip(cand, "it is plugged into the PC itself, not into a hub")
        else:
            sticks.append({**cand, "group": group, "fixed": fixed})

    # Which hub: sticks on one hub share the PC port the hub hangs on. Two hubs behind one
    # PC port (a hub inside the PC, or one hub plugged into the other) are told apart one
    # level further down.
    def split(items: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        out: dict[str, list[dict[str, Any]]] = {}
        for s in items:
            out.setdefault(s["hub_key"], []).append(s)
        for key in [k for k, v in out.items() if len(v) > campaign.ports_per_hub]:
            for s in out.pop(key):
                first, _, rest = s["port_chain"].partition(".")
                if not rest:
                    out.setdefault(key, []).append(s)
                    continue
                s["hub_key"], s["port_chain"] = f"{key}#USB({first})", rest
                out.setdefault(s["hub_key"], []).append(s)
        return out

    by_key = split(sticks)
    keys = sorted(by_key, key=lambda k: (-len(by_key[k]), k))
    for key in keys[len(campaign.hubs):]:
        for s in by_key.pop(key):
            sticks.remove(s)
            skip(s, f"it is not on one of the {len(campaign.hubs)} hubs with the most sticks")
    names: dict[str, str] = {}
    for unit, rec in enrolled.items():  # a hub keeps the name it already has
        key = rec.get("hub_key")
        if key in by_key and rec.get("hub") in campaign.hubs and key not in names \
                and rec["hub"] not in names.values():
            names[key] = rec["hub"]
    free = [h for h in campaign.hubs if h not in names.values()]
    for key in sorted(k for k in by_key if k not in names):
        names[key] = free.pop(0)
    for key, items in by_key.items():
        if len(items) > campaign.ports_per_hub:
            problems.append(f"{len(items)} sticks sit behind one PC port, more than the "
                            f"{campaign.ports_per_hub} ports of a hub: plug each hub into its own PC port")
        items.sort(key=lambda s: (_chain_key(s["port_chain"]), s["port_chain"]))
        for port, s in enumerate(items, start=1):
            s["hub"], s["port"] = names[key], port
    order = {h: i for i, h in enumerate(campaign.hubs)}
    sticks.sort(key=lambda s: (order[s["hub"]], s["port"]))

    # Which ID: a reused run-1 drive has its own; a stick that is already enrolled in the
    # right group keeps its ID; the others take the free IDs of their group in plan order.
    taken: dict[str, dict[str, Any]] = {}
    for s in sticks:
        if s["fixed"]:
            if s["fixed"] in taken:
                problems.append(f"two sticks report the serial number of {s['fixed']}")
            taken[s["fixed"]] = s
            s["drive"] = s["fixed"]
    for s in sticks:
        old = s.get("enrolled_as")
        if "drive" not in s and old and old not in taken and campaign.group_of(old).id == s["group"] \
                and not (campaign.prior.get(old) and campaign.prior[old].usb_serial):
            taken[old] = s
            s["drive"] = old
    for s in sticks:
        if "drive" in s:
            continue
        unit = next((u for u in campaign.groups[s["group"]].units if u not in taken
                     and not (campaign.prior.get(u) and campaign.prior[u].usb_serial)), None)
        if unit is None:
            problems.append(f"more {s['group']} sticks are plugged in than the "
                            f"{len(campaign.groups[s['group']].units)} IDs of that group")
            s["drive"] = ""
            continue
        taken[unit] = s
        s["drive"] = unit
    for s in sticks:
        s["action"] = "keep" if s["drive"] and s.get("enrolled_as") == s["drive"] else "enroll"

    mix = {h: {g: 0 for g in campaign.groups} for h in campaign.hubs}
    for s in sticks:
        mix[s["hub"]][s["group"]] += 1
    for g in campaign.groups:
        counts = [mix[h][g] for h in campaign.hubs]
        if max(counts) - min(counts) > 1:
            warnings.append(f"{g} sticks are not balanced between the hubs ("
                            + ", ".join(f"hub {h}: {mix[h][g]}" for h in campaign.hubs)
                            + "): move sticks so each hub carries the same mix, then read the sticks again")
    if not sticks:
        problems.append("no stick on a hub can be used")
    if not platform.supports_format or not platform.is_admin():
        bad = [s["drive"] for s in sticks if s["action"] == "enroll"
               and (s.get("fs") != "exFAT" or (s.get("cluster") and s["cluster"] != 32768))]
        if bad:
            problems.append("no administrator rights to format: start the rig as administrator")
    stale = sorted(u for u in enrolled if u not in taken)
    keep = ("drive", "group", "hub", "port", "action", "letter", "label", "fs", "total", "serial",
            "vendor", "product", "guid", "root", "hub_key", "port_chain", "enrolled_as", "old_identity")
    return {"time": iso(), "sticks": [{k: s.get(k) for k in keep} for s in sticks], "skipped": skipped,
            "problems": problems, "warnings": warnings, "stale": stale,
            "hubs": {names[k]: {"hub_key": k, "sticks": len(v), "mix": mix[names[k]]}
                     for k, v in by_key.items()},
            "slots": [{"hub": s["hub"], "port": s["port"], "drive": s["drive"]} for s in sticks if s["drive"]]}


def plan_signature(plan: dict[str, Any]) -> list[list[str]]:
    """What the operator confirmed: which volume becomes which drive, and how."""
    return sorted([s["guid"] or s["root"], s["drive"], s["action"]] for s in plan["sticks"])


def discard(cstore: CampaignStore, unit: str) -> None:
    """Put the records of an enrollment that no longer holds aside (before the start only)."""
    import shutil
    import time

    src = cstore.dir / "drives" / unit
    if not src.is_dir():
        return
    dst = cstore.dir / "discarded" / f"{unit}-{time.strftime('%Y%m%d-%H%M%S')}"
    dst.parent.mkdir(exist_ok=True)
    n = 1
    while dst.exists():
        n += 1
        dst = dst.with_name(f"{dst.name}-{n}")
    shutil.move(str(src), str(dst))


def enroll_all(campaign: Campaign, cstore: CampaignStore, platform: Platform, plan: dict[str, Any],
               disks: list[dict[str, Any]], progress=lambda text: None) -> dict[str, Any]:
    """Carry out ``plan`` (``campaign`` already carries its slots). One stick that fails
    does not stop the others; running it again retries only what is missing."""
    for unit in plan["stale"]:
        discard(cstore, unit)
    kept, done, failed = [], [], []
    todo = [s for s in plan["sticks"] if s["drive"]]
    for s in todo:
        if s["action"] != "keep":
            if read_json(cstore.dir / "drives" / s["drive"] / "intake.json"):
                discard(cstore, s["drive"])  # its ID goes to another stick now
            continue
        path = cstore.dir / "drives" / s["drive"] / "intake.json"
        rec = read_json(path) or {}
        where = {"hub": s["hub"], "port": s["port"], "hub_key": s["hub_key"], "port_chain": s["port_chain"],
                 "role": campaign.role(s["drive"])}
        if any(rec.get(k) != v for k, v in where.items()):
            rec.update(where)
            atomic_write_json(path, rec)
            cstore.drive(s["drive"]).event("enrolled", 0, role=rec["role"], hub=s["hub"], port=s["port"],
                                           hub_key=s["hub_key"], note="plan read again")
        kept.append(s["drive"])
    new = [s for s in todo if s["action"] != "keep"]
    for i, s in enumerate(new, start=1):
        where = f"{s['drive']} (hub {s['hub']} port {s['port']}" + (f", {s['letter']}:)" if s["letter"] else ")")
        try:
            rec = enroll(campaign, cstore, platform, s["drive"], guid=s["guid"], root=s["root"],
                         serial=s["serial"] or "", disks=disks,
                         progress=lambda text, where=where, i=i: progress(f"{i}/{len(new)} {where}: {text}"))
            done.append(s["drive"])
            if rec.get("hub_key") and (rec["hub_key"], rec.get("port_chain")) != (s["hub_key"], s["port_chain"]):
                rec.update(hub_key=s["hub_key"], port_chain=s["port_chain"])  # two hubs behind one PC port
                atomic_write_json(cstore.dir / "drives" / s["drive"] / "intake.json", rec)
        except Exception as exc:  # the next stick still gets its turn
            failed.append({"drive": s["drive"], "letter": s["letter"], "error": str(exc)[:400]})
    cstore.operator("enroll_all", enrolled=done, kept=kept, failed=[f["drive"] for f in failed],
                    discarded=plan["stale"])
    return {"enrolled": done, "kept": kept, "failed": failed, "skipped": plan["skipped"],
            "warnings": plan["warnings"], "hubs": plan["hubs"], "discarded": plan["stale"]}
