"""Palo Alto Networks: scrape the Hardware EOL Dates and EOL Summary pages."""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from .common import get, parse_date, record

VENDOR = "Palo Alto Networks"
HW_URL = "https://www.paloaltonetworks.com/services/support/end-of-life-announcements/hardware-end-of-life-dates"
SW_URL = "https://www.paloaltonetworks.com/services/support/end-of-life-announcements/end-of-life-summary"

# Firewall hardware: PA-xxxx, PAN-PA-xxxx, K2-Series.
FW_RE = re.compile(r"\b(?:PAN-)?PA-\d[0-9A-Z]*(?:-[0-9A-Z]+)*|\bK2-Series\b")
# Firewall parts sold under PAN- part numbers (drives, optics).
ACCESSORY_RE = re.compile(r"^PAN-(?!PA-)")
# Rows that aren't firewalls: SD-WAN ION, Panorama M-, WildFire, GP, LightCyber.
SKIP_RE = re.compile(r"^(ION\b|M-\d|WF-|GP-|LightCyber)", re.I)


def _cell_lines(cell) -> list[str]:
    return [s for s in (x.strip(" ,()") for x in cell.get_text("\n", strip=True).split("\n")) if s]


def _hardware(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    table = next((t for t in soup.find_all("table") if "End-of-Sale Product" in t.get_text()), None)
    if table is None:
        raise RuntimeError("Palo Alto hardware table not found (page layout changed?)")
    out = []
    for tr in table.find_all("tr"):
        cells = tr.find_all(["td", "th"])
        if len(cells) < 5 or "End-of-Sale Product" in cells[0].get_text():
            continue
        lines = _cell_lines(cells[0])
        if not lines:
            continue
        name = lines[0]
        full = " ".join(lines)
        if SKIP_RE.match(name):
            continue
        models = sorted({m for m in FW_RE.findall(full)})
        if models:
            category = "firewall"
        elif ACCESSORY_RE.match(name):
            category, models = "firewall-accessory", lines
        else:
            continue
        lsos_lines = _cell_lines(cells[4])
        lsos_text = " ".join(lsos_lines)
        m = re.search(r"PAN-OS\s+\d+\.\d+", lsos_text)
        lsos = m.group(0) if m else None
        replacement = " ".join(_cell_lines(cells[5])) if len(cells) > 5 else None
        out.append(
            record(
                vendor=VENDOR,
                product_line="PA-Series",
                type="hardware",
                category=category,
                name=name,
                models=models,
                end_of_sale=parse_date(cells[1].get_text(" ", strip=True)),
                end_of_engineering=None,
                end_of_support=parse_date(cells[2].get_text(" ", strip=True)),
                last_supported_os=lsos,
                replacement=replacement or None,
                vendor_fields={
                    "End-of-Sale Product": full,
                    "End-of-Sale Date": cells[1].get_text(" ", strip=True),
                    "End-of-Life Date": cells[2].get_text(" ", strip=True),
                    "Last Supported OS": lsos_text,
                    "Recommended Replacement": replacement,
                },
                source_url=HW_URL,
            )
        )
    return out


def _software(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    table = next((t for t in soup.find_all("table") if "PAN-OS & Panorama" in t.get_text()), None)
    if table is None:
        raise RuntimeError("PAN-OS table not found (page layout changed?)")
    out = []
    for tr in table.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
        if len(cells) < 3 or not re.match(r"^\d+\.\d+", cells[0]):
            continue
        version = cells[0]
        release, standard = cells[1], cells[2]
        extended = cells[4] if len(cells) > 4 else ""
        std_iso, ext_iso = parse_date(standard), parse_date(extended)
        # "PAN-OS 11.1" joins to hardware Last Supported OS. Variants keep
        # their full label ("PAN-OS 9.0-XFR (VM-Series only)") so they don't
        # collide with the plain release.
        key = f"PAN-OS {version}"
        out.append(
            record(
                vendor=VENDOR,
                product_line="PAN-OS",
                type="software",
                category="firewall-os",
                name=f"PAN-OS {version}",
                models=[key],
                end_of_engineering=std_iso,   # end of Standard Support
                end_of_support=ext_iso or std_iso,  # Extended Support if offered
                vendor_fields={
                    "Version": version,
                    "Release Date": release,
                    "Standard Support End": standard,
                    "Extended Support End": extended or None,
                    "note": "Last Supported OS on a hardware model stays supported until that model's EOL.",
                },
                source_url=SW_URL,
            )
        )
    return out


def fetch() -> dict:
    hw_html = get(HW_URL)
    sw_html = get(SW_URL)
    return {
        "vendor": VENDOR,
        "source_urls": [HW_URL, SW_URL],
        "records": _hardware(hw_html) + _software(sw_html),
    }
