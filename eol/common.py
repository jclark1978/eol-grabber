"""Shared helpers: HTTP, date parsing, record construction."""
from __future__ import annotations

import re
import time
from datetime import date, datetime, timezone

import requests
from dateutil import parser as dtparser

# Some vendor CDNs (Cisco/Akamai) block browser-looking user agents from
# datacenter IPs but allow a plain client string, so keep this honest.
USER_AGENT = "eol-grabber/1.0 (+https://github.com/jclark1978/eol-grabber)"

_session = requests.Session()
_session.headers.update({"User-Agent": USER_AGENT})


def get(url: str, *, retries: int = 3, timeout: int = 60, delay: float = 0.0) -> str:
    """GET a URL and return text, retrying transient failures."""
    last_err = None
    for attempt in range(retries):
        try:
            if delay:
                time.sleep(delay)
            r = _session.get(url, timeout=timeout)
            if r.status_code == 200:
                # Servers often omit or mislabel the charset (Fortinet sends a
                # UTF-8 BOM with a latin-1 default). Decode as UTF-8 first.
                try:
                    return r.content.decode("utf-8-sig")
                except UnicodeDecodeError:
                    return r.content.decode(r.encoding or "latin-1", errors="replace")
            last_err = RuntimeError(f"HTTP {r.status_code} for {url}")
            if r.status_code in (403, 404):
                break
        except requests.RequestException as e:  # network blip
            last_err = e
        time.sleep(2 * (attempt + 1))
    raise last_err  # type: ignore[misc]


_NON_DATES = {"", "n/a", "na", "tbd", "latest", "-", "—", "none"}


def parse_date(text: str | None) -> str | None:
    """Turn the many vendor date spellings into ISO YYYY-MM-DD, or None.

    Handles 'July 30th, 2026', 'Oct, 29, 2026', 'Mar 21, 2032 (EOL)',
    'March 31, 2027^', '2026-10-13'. Returns None for N/A, TBD, 'Latest',
    'Until Hardware EOL' and anything without a full day-month-year.
    """
    if text is None:
        return None
    t = text.strip()
    if t.lower() in _NON_DATES:
        return None
    t = re.sub(r"\(.*?\)", " ", t)          # (EOL), (Hotfixes end ...)
    t = re.sub(r"[\^*+†‡]", " ", t)          # footnote markers
    t = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", t)
    t = t.replace(",", " ")
    t = re.sub(r"\s+", " ", t).strip()
    if not re.search(r"\b(19|20)\d{2}\b", t) or not re.search(r"\b\d{1,2}\b", re.sub(r"\b(19|20)\d{2}\b", "", t)):
        return None  # needs a year and a day number
    try:
        d = dtparser.parse(t, fuzzy=True, default=datetime(1900, 1, 1))
    except (ValueError, OverflowError):
        return None
    if d.year < 1990:
        return None
    return d.date().isoformat()


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def record(
    *,
    vendor: str,
    product_line: str,
    type: str,
    category: str,
    name: str,
    models: list[str] | None = None,
    announced: str | None = None,
    end_of_sale: str | None = None,
    end_of_engineering: str | None = None,
    end_of_security_fixes: str | None = None,
    end_of_support: str | None = None,
    last_supported_os: str | None = None,
    replacement: str | None = None,
    vendor_fields: dict | None = None,
    source_url: str,
) -> dict:
    """Build one normalized record. Unknown milestones stay None on purpose:
    a vendor that doesn't publish a milestone must not get a guessed one."""
    models = sorted({m.strip() for m in (models or [name]) if m and m.strip()})
    return {
        "id": f"{slug(vendor)}:{type}:{slug(name)}",
        "vendor": vendor,
        "product_line": product_line,
        "type": type,
        "category": category,
        "name": name,
        "models": models,
        "announced": announced,
        "end_of_sale": end_of_sale,
        "end_of_engineering": end_of_engineering,
        "end_of_security_fixes": end_of_security_fixes,
        "end_of_support": end_of_support,
        "last_supported_os": last_supported_os,
        "replacement": replacement,
        "vendor_fields": vendor_fields or {},
        "source_url": source_url,
    }


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def today() -> date:
    return datetime.now(timezone.utc).date()
