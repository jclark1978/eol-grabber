"""Cisco Meraki: scrape the Meraki EOL Products and Dates page (MX, vMX, Z)."""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from .common import get, parse_date, record

VENDOR = "Cisco Meraki"
URL = "https://documentation.meraki.com/General_Administration/Other_Topics/Meraki_End-of-Life_(EOL)_Products_and_Dates"

# Section heading -> (product_line, category)
SECTIONS = {
    "Routers: MX": ("MX", "firewall"),
    "Routers: vMX": ("vMX", "firewall-virtual"),
    "Routers: Teleworker Gateways (Z-Series)": ("Z", "firewall"),
}


def _models(cell: str) -> list[str]:
    # "Z1-HW (US, UK, EU, AU)" -> region list is not separate models
    cell = re.sub(r"\(.*?\)", "", cell)
    parts = re.split(r",|\band\b", cell)
    return [p.strip() for p in parts if p.strip()]


def fetch() -> dict:
    html = get(URL)
    soup = BeautifulSoup(html, "lxml")
    out = []
    for table in soup.find_all("table"):
        heading = table.find_previous(["h2", "h3", "h4"])
        htext = heading.get_text(" ", strip=True) if heading else ""
        sec = SECTIONS.get(htext)
        if not sec:
            continue
        line, category = sec
        for tr in table.find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            if len(cells) < 4 or cells[0] == "Product":
                continue
            product, ann, eos, eost = cells[:4]
            out.append(
                record(
                    vendor=VENDOR,
                    product_line=line,
                    type="hardware",
                    category=category,
                    name=product,
                    models=_models(product),
                    announced=parse_date(ann),
                    end_of_sale=parse_date(eos),
                    end_of_engineering=None,
                    end_of_support=parse_date(eost),
                    vendor_fields={
                        "section": htext,
                        "Announcement": ann,
                        "End-of-Sale Date": eos,
                        "End-of-Support Date": eost,
                    },
                    source_url=URL,
                )
            )
    if not out:
        raise RuntimeError("No Meraki MX/vMX/Z rows found (page layout changed?)")
    return {"vendor": VENDOR, "source_urls": [URL], "records": out}
