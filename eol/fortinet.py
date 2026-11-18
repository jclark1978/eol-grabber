"""Fortinet: official lifecycle RSS feeds (hardware + software)."""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

from .common import get, parse_date, record

VENDOR = "Fortinet"
HW_URL = "https://support.fortinet.com/rss/Hardware.xml"
SW_URL = "https://support.fortinet.com/rss/Software.xml"
LIFECYCLE_PAGE = "https://support.fortinet.com/Information/ProductLifeCycle.aspx"

# Hardware feed categories that are firewalls (or firewall parts).
HW_CATEGORIES = {
    "FortiGate": "firewall",
    "FortiGateVoice": "firewall",
    "FortiWiFiVoice": "firewall",
    "FortiGateModule": "firewall-accessory",
}
# Software feed titles that are firewall operating systems.
SW_PREFIXES = ("FortiOS ",)


def _fields(desc: str) -> dict:
    text = html.unescape(desc).replace("<br/>", "\n").replace("<br>", "\n")
    out = {}
    for part in re.split(r",?\s*\n", text):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip()] = v.strip().rstrip(",").strip()
    return out


def _items(xml_text: str):
    root = ET.fromstring(xml_text)
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        pub = it.findtext("pubDate")
        try:
            pub_iso = parsedate_to_datetime(pub).date().isoformat() if pub else None
        except (TypeError, ValueError):
            pub_iso = None
        yield title, _fields(it.findtext("description") or ""), pub_iso


def _lssv(v: str | None) -> str | None:
    if not v or v.upper() == "N/A":
        return None
    m = re.match(r"(\d+\.\d+)", v)
    return f"FortiOS {m.group(1)}" if m else v


def _announced(pub: str | None, eoo: str | None) -> str | None:
    """pubDate is the EOL notice date for notices from 2017 on. It is not an
    announcement date when it is the feed's 2017-01-14 bulk-load date, or
    when it falls after End of Order (a later edit of the entry)."""
    if not pub or pub == "2017-01-14":
        return None
    if eoo and pub > eoo:
        return None
    return pub


def fetch() -> dict:
    hw_xml = get(HW_URL)
    sw_xml = get(SW_URL)
    records: dict[str, dict] = {}

    # Hardware. Amended notices appear as "<model> #1"; keep the newest.
    for title, f, pub in _items(hw_xml):
        cat = f.get("Category", "")
        if cat not in HW_CATEGORIES:
            continue
        base = re.sub(r"\s*#\d+$", "", title)
        rec = record(
            vendor=VENDOR,
            product_line=cat,
            type="hardware",
            category=HW_CATEGORIES[cat],
            name=base,
            models=[base],
            announced=_announced(pub, parse_date(f.get("End of Order"))),
            end_of_sale=parse_date(f.get("End of Order")),
            end_of_engineering=None,
            end_of_support=parse_date(f.get("End of Support")),
            last_supported_os=_lssv(f.get("Last Supported Software Version")),
            vendor_fields={
                "Category": cat,
                "End of Order": f.get("End of Order"),
                "Last Service Extension": f.get("Last Service Extension"),
                "End of Support": f.get("End of Support"),
                "Last Supported Software Version": f.get("Last Supported Software Version"),
                "feed_pubDate": pub,
                "amended": title != base,
            },
            source_url=LIFECYCLE_PAGE,
        )
        prev = records.get(rec["id"])
        if prev is None or (pub or "") >= (prev["vendor_fields"].get("feed_pubDate") or ""):
            if prev is not None:
                rec["vendor_fields"]["amended"] = True
            records[rec["id"]] = rec

    # Software (FortiOS).
    for title, f, pub in _items(sw_xml):
        if not title.startswith(SW_PREFIXES):
            continue
        rec = record(
            vendor=VENDOR,
            product_line="FortiOS",
            type="software",
            category="firewall-os",
            name=title,
            models=[title],
            announced=None,
            end_of_sale=None,
            end_of_engineering=parse_date(f.get("End of Engineering Support")),
            end_of_support=parse_date(f.get("End of Support")),
            vendor_fields={
                "Release": f.get("Release"),
                "End of Engineering Support": f.get("End of Engineering Support"),
                "End of Support": f.get("End of Support"),
                "feed_pubDate": pub,
            },
            source_url=LIFECYCLE_PAGE,
        )
        records[rec["id"]] = rec

    return {
        "vendor": VENDOR,
        "source_urls": [HW_URL, SW_URL],
        "raw": {"fortinet_hardware.xml": hw_xml, "fortinet_software.xml": sw_xml},
        "records": list(records.values()),
    }
