"""Cisco Secure Firewall / Firepower / ASA: crawl EoL listing pages and parse
each End-of-Sale and End-of-Life bulletin."""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urljoin

import yaml
from bs4 import BeautifulSoup

from .common import get, parse_date, record

VENDOR = "Cisco"
BASE = "https://www.cisco.com"
CONFIG = Path(__file__).resolve().parent.parent / "sources.yaml"

# Translated copies of bulletins (…-eol-fr.html etc.)
LANG_RE = re.compile(r"-(fr|ja|jp|zh|cn|tw|ko|kr|de|es|pt|br|it|ru)\.html$", re.I)
# Bulletins that are only licenses/subscriptions/programs, not firewalls or FTD.
SKIP_TITLE_RE = re.compile(
    r"(\bYR Sub|Subscription|SVP\b|Volume Purchasing|SPLA|IntelliShield|Defense Orchestrator|"
    r"NGIPSv|ASA CX|Prime Security|ASA 1000V|license)",
    re.I,
)
# ...unless the subscription bulletin also retires the appliance itself.
KEEP_TITLE_RE = re.compile(r"Appliances?(/Modules)?\s*&", re.I)
# Software bulletins name the OS. ("ASA5506 ... with ASA software" is hardware.)
SOFTWARE_RE = re.compile(r"Threat Defense|\bFTD|FXOS|Operating System", re.I)

MILESTONES = {
    "end-of-life announcement date": "announced",
    "end-of-sale date": "end_of_sale",
    "end of sw maintenance releases date": "end_of_engineering",
    "end of sw maintenance releases": "end_of_engineering",
    "end of vulnerability/security support": "end_of_security_fixes",
    "last date of support": "end_of_support",
}


def _config() -> dict:
    with open(CONFIG) as f:
        return yaml.safe_load(f).get("cisco", {})


def _clean_title(t: str) -> str:
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"^End-of-Sale and End-of-Life Announcement for the\s*", "", t, flags=re.I)
    return re.sub(r"^Cisco\s+", "", t).strip()


def _bulletin_links(listing_urls: list[str]) -> dict[str, str]:
    links: dict[str, str] = {}
    for lu in listing_urls:
        try:
            html = get(lu, delay=0.5)
        except Exception as e:  # one dead listing page shouldn't kill the rest
            print(f"  cisco: listing failed {lu}: {e}")
            continue
        soup = BeautifulSoup(html, "lxml")
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if "/collateral/" not in href or "eol" not in href.lower():
                continue
            if LANG_RE.search(href) or not href.endswith(".html"):
                continue
            title = a.get_text(" ", strip=True)
            if SKIP_TITLE_RE.search(title) and not KEEP_TITLE_RE.search(title):
                continue
            links[urljoin(BASE, href)] = title
    return links


_ALIAS_LABELS = [
    (re.compile(r"Threat Defense|\bFTD", re.I), "FTD"),
    (re.compile(r"Management Center|\bFMC", re.I), "FMC"),
    (re.compile(r"[Ee]xtensible Operating System|\bFXOS", re.I), "FXOS"),
    (re.compile(r"Adaptive Security (Virtual )?Appliance|\bASA\b", re.I), "ASA"),
]
_TOKEN_RE = re.compile(
    r"Threat Defense|\bFTD\w*|Management Center|\bFMC\w*|[Ee]xtensible Operating System|\bFXOS|"
    r"Adaptive Security (?:Virtual )?Appliance|\bASA\w*|\b\d+\.\d+(?:\.\d+)?"
)


def _version_aliases(name: str) -> list[str]:
    """'FTD/FTDv 7.2(x), FMC 7.2(x) and FXOS 2.12(x)' -> FTD 7.2, FMC 7.2, FXOS 2.12
    so an AI can look up 'FTD 7.2' directly."""
    out, label = [], None
    for tok in _TOKEN_RE.findall(name):
        if re.match(r"\d", tok):
            if label:
                parts = tok.split(".")
                out.append(f"{label} {parts[0]}.{parts[1]}")
                if len(parts) > 2:
                    out.append(f"{label} {tok}")
        else:
            label = next((lab for rx, lab in _ALIAS_LABELS if rx.search(tok)), label)
    return out


def _parse_bulletin(url: str, html: str, listing_title: str) -> dict | None:
    soup = BeautifulSoup(html, "lxml")
    title = soup.title.get_text(" ", strip=True) if soup.title else listing_title
    title = re.sub(r"\s*-\s*Cisco\s*$", "", title)
    name = _clean_title(title or listing_title)
    is_sw = bool(SOFTWARE_RE.search(name))
    prefer = ("app sw", "sw") if is_sw else ("hw",)

    tables = soup.find_all("table")
    mtable = next((t for t in tables if "Milestone" in t.get_text()[:200]), None)
    if mtable is None:
        return None
    dates: dict[str, tuple[int, str, str]] = {}  # field -> (rank, raw label, iso)
    raw_milestones = {}
    for tr in mtable.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
        if len(cells) < 3 or cells[0] == "Milestone":
            continue
        label, value = cells[0], cells[-1]
        raw_milestones[label] = value
        base, _, applies = label.partition(":")
        key = MILESTONES.get(re.sub(r"\s+", " ", base.strip().lower()))
        if not key:
            continue
        applies_l = applies.lower()
        rank = 0 if any(p in applies_l for p in prefer) else (1 if not applies_l.strip() else 2)
        iso = parse_date(value)
        if iso and (key not in dates or rank < dates[key][0]):
            dates[key] = (rank, label, iso)

    models: list[str] = []
    ptable = next((t for t in tables if "Product Part Number" in t.get_text()[:300]), None)
    if ptable is not None:
        for tr in ptable.find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            if cells and "Part Number" not in cells[0] and re.match(r"^[A-Z0-9][A-Z0-9.\-/+=]*$", cells[0]):
                models.append(cells[0].rstrip("="))
    bulletin = re.search(r"\bEOL\d{4,6}\b", soup.get_text(" "))

    if is_sw:
        line, category = "Secure Firewall Threat Defense (FTD)", "firewall-os"
    elif re.search(r"\bASA\b", name):
        line, category = "ASA", "firewall"
    else:
        line, category = "Firepower / Secure Firewall", "firewall"
    if not is_sw and re.search(r"Module|Network Module|Power Supply|Kit|Accessor", name, re.I) and not re.search(r"Appliance", name, re.I):
        category = "firewall-accessory"

    def d(k):
        return dates[k][2] if k in dates else None

    return record(
        vendor=VENDOR,
        product_line=line,
        type="software" if is_sw else "hardware",
        category=category,
        name=name,
        models=(_version_aliases(name) if is_sw else []) + (models or [name]),
        announced=d("announced"),
        end_of_sale=d("end_of_sale"),
        end_of_engineering=d("end_of_engineering"),
        end_of_security_fixes=d("end_of_security_fixes"),
        end_of_support=d("end_of_support"),
        vendor_fields={"bulletin_id": bulletin.group(0) if bulletin else None, "milestones": raw_milestones},
        source_url=url,
    )


def fetch() -> dict:
    cfg = _config()
    links = _bulletin_links(cfg.get("listing_pages", []))
    for extra in cfg.get("extra_bulletins", []) or []:
        links.setdefault(extra, "")
    out, failures = [], []
    for url, title in sorted(links.items()):
        try:
            html = get(url, delay=0.5)
        except Exception as e:
            failures.append(f"{url}: {e}")
            continue
        rec = _parse_bulletin(url, html, title)
        if rec:
            out.append(rec)
        else:
            failures.append(f"{url}: no milestone table")
    if not out:
        raise RuntimeError("No Cisco bulletins parsed. " + "; ".join(failures[:5]))
    return {
        "vendor": VENDOR,
        "source_urls": cfg.get("listing_pages", []),
        "records": out,
        "warnings": failures,
    }
