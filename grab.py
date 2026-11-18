#!/usr/bin/env python3
"""Fetch firewall lifecycle data from every vendor, normalize it, and write
data/ + reports/.

Each vendor runs in isolation. If one fails, or returns fewer records than
its min_records threshold in sources.yaml, last week's data for that vendor
is kept and the problem is written to reports/fetch_health.txt. The script
exits 1 in that case (after writing everything) so the GitHub Action is
marked failed and you get an email, while the other vendors still update.

Usage:
  python grab.py                 # all vendors
  python grab.py --only fortinet # one vendor (others reuse saved data)
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import traceback
from datetime import timedelta
from pathlib import Path

import yaml

from eol import cisco, fortinet, meraki, paloalto
from eol.common import now_iso, today

ROOT = Path(__file__).resolve().parent
DATA, RAW, REPORTS = ROOT / "data", ROOT / "raw", ROOT / "reports"
VENDOR_DIR = DATA / "vendors"

FETCHERS = {"fortinet": fortinet, "paloalto": paloalto, "meraki": meraki, "cisco": cisco}
MILESTONE_FIELDS = [
    "announced", "end_of_sale", "end_of_engineering",
    "end_of_security_fixes", "end_of_support", "last_supported_os",
]
CSV_FIELDS = [
    "id", "vendor", "product_line", "type", "category", "name", "models",
    *MILESTONE_FIELDS, "last_os_end_of_engineering", "replacement", "source_url",
]


def load_json(p: Path, default):
    return json.loads(p.read_text()) if p.exists() else default


def write_json(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def run_vendor(key: str, mod, minimum: int) -> dict:
    """Fetch one vendor. Returns a health entry; writes data on success."""
    out_path = VENDOR_DIR / f"{key}.json"
    try:
        result = mod.fetch()
        n = len(result["records"])
        if n < minimum:
            raise RuntimeError(f"only {n} records (minimum {minimum}); keeping previous data")
        for name, text in result.get("raw", {}).items():
            p = RAW / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        recs = sorted(result["records"], key=lambda r: r["id"])
        prev = load_json(out_path, None)
        # Only bump the timestamp when the data actually changed, so a quiet
        # week doesn't produce a noisy commit.
        changed_at = prev["fetched_at"] if prev and prev.get("records") == recs else now_iso()
        write_json(out_path, {
            "vendor": result["vendor"],
            "fetched_at": changed_at,
            "source_urls": result["source_urls"],
            "record_count": n,
            "records": recs,
        })
        return {"vendor": key, "status": "ok", "records": n, "warnings": result.get("warnings", [])}
    except Exception as e:
        traceback.print_exc()
        prev = load_json(out_path, None)
        return {
            "vendor": key,
            "status": "FAILED",
            "error": str(e),
            "kept_previous": bool(prev),
            "previous_fetched_at": prev.get("fetched_at") if prev else None,
            "records": prev.get("record_count", 0) if prev else 0,
        }


def add_os_join(records: list[dict]) -> None:
    """Hardware with a last supported OS gets that OS's end-of-engineering
    date, so 'is this box still getting regular fixes?' is one lookup."""
    sw = {}
    for r in records:
        if r["type"] == "software":
            for m in r["models"]:
                sw[(r["vendor"], m)] = r
    for r in records:
        r["last_os_end_of_engineering"] = None
        if r["type"] == "hardware" and r.get("last_supported_os"):
            os_rec = sw.get((r["vendor"], r["last_supported_os"]))
            if os_rec:
                r["last_os_end_of_engineering"] = os_rec["end_of_engineering"]


def changes_report(old: list[dict], new: list[dict]) -> str:
    old_by, new_by = {r["id"]: r for r in old}, {r["id"]: r for r in new}
    lines = [f"# Lifecycle changes, {today().isoformat()}", ""]
    if not old:
        lines += ["Initial build. No previous data to compare.", ""]
        return "\n".join(lines)
    added = [new_by[i] for i in sorted(new_by.keys() - old_by.keys())]
    removed = [old_by[i] for i in sorted(old_by.keys() - new_by.keys())]
    changed = []
    for i in sorted(new_by.keys() & old_by.keys()):
        diffs = [(f, old_by[i].get(f), new_by[i].get(f)) for f in MILESTONE_FIELDS
                 if old_by[i].get(f) != new_by[i].get(f)]
        if diffs:
            changed.append((new_by[i], diffs))
    if not (added or removed or changed):
        lines += ["No changes since last run.", ""]
        return "\n".join(lines)
    if added:
        lines += ["## New", "", "| Vendor | Product | Type | End of Sale | End of Support |", "|---|---|---|---|---|"]
        lines += [f"| {r['vendor']} | {r['name']} | {r['type']} | {r['end_of_sale'] or ''} | {r['end_of_support'] or ''} |" for r in added]
        lines.append("")
    if changed:
        lines += ["## Changed dates", "", "| Vendor | Product | Field | Was | Now |", "|---|---|---|---|---|"]
        for r, diffs in changed:
            lines += [f"| {r['vendor']} | {r['name']} | {f} | {a or ''} | {b or ''} |" for f, a, b in diffs]
        lines.append("")
    if removed:
        lines += ["## No longer listed by vendor", ""]
        lines += [f"- {r['vendor']}: {r['name']}" for r in removed]
        lines.append("")
    return "\n".join(lines)


def upcoming_report(records: list[dict], days: int = 365) -> str:
    t0, t1 = today(), today() + timedelta(days=days)
    rows = []
    for r in records:
        for field, label in (("end_of_sale", "End of Sale"), ("end_of_engineering", "End of Engineering"),
                             ("end_of_security_fixes", "End of Security Fixes"), ("end_of_support", "End of Support")):
            v = r.get(field)
            if v and t0.isoformat() <= v <= t1.isoformat():
                rows.append((v, r["vendor"], r["name"], r["type"], label))
    rows.sort()
    lines = [f"# Milestones in the next {days} days (from {t0.isoformat()})", "",
             "| Date | Vendor | Product | Type | Milestone |", "|---|---|---|---|---|"]
    lines += [f"| {d} | {v} | {n} | {t} | {m} |" for d, v, n, t, m in rows]
    return "\n".join(lines) + "\n"


def health_report(health: list[dict]) -> str:
    lines = [f"Fetch health, {now_iso()}", ""]
    for h in health:
        if h["status"] == "ok":
            lines.append(f"{h['vendor']:10} OK      {h['records']} records")
            for w in h.get("warnings", [])[:20]:
                lines.append(f"{'':10}   warning: {w}")
        else:
            kept = (f"kept data from {h['previous_fetched_at']}" if h["kept_previous"] else "NO previous data")
            lines.append(f"{h['vendor']:10} FAILED  {h['error']} ({kept})")
    return "\n".join(lines) + "\n"


def build(health: list[dict]) -> None:
    old = load_json(DATA / "eol.json", {}).get("records", [])
    records, vendors_meta = [], []
    for key in FETCHERS:
        v = load_json(VENDOR_DIR / f"{key}.json", None)
        if v:
            records += v["records"]
            vendors_meta.append({"vendor": v["vendor"], "fetched_at": v["fetched_at"], "record_count": v["record_count"]})
    add_os_join(records)
    records.sort(key=lambda r: (r["vendor"], r["type"], r["name"]))

    stamp = max((v["fetched_at"] for v in vendors_meta), default=now_iso())
    write_json(DATA / "eol.json", {"generated_at": stamp, "vendors": vendors_meta, "records": records})

    index: dict[str, list[str]] = {}
    for r in records:
        for m in {r["name"], *r["models"]}:
            index.setdefault(m.upper(), []).append(r["id"])
    write_json(DATA / "index.json", {k: sorted(set(v)) for k, v in sorted(index.items())})

    with open(DATA / "eol.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in records:
            w.writerow({**r, "models": "; ".join(r["models"])})

    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "changes.md").write_text(changes_report(old, records))
    (REPORTS / "upcoming.md").write_text(upcoming_report(records))
    (REPORTS / "fetch_health.txt").write_text(health_report(health))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=FETCHERS.keys(), action="append")
    args = ap.parse_args()
    cfg = yaml.safe_load((ROOT / "sources.yaml").read_text())
    mins = cfg.get("min_records", {})
    health = []
    for key, mod in FETCHERS.items():
        if args.only and key not in args.only:
            continue
        print(f"== {key}")
        h = run_vendor(key, mod, mins.get(key, 1))
        print(f"   {h['status']} {h.get('records')} {h.get('error', '')}")
        health.append(h)
    build(health)
    return 1 if any(h["status"] != "ok" for h in health) else 0


if __name__ == "__main__":
    sys.exit(main())
