# eol-grabber

Firewall end-of-life data for **Fortinet, Palo Alto Networks, Cisco (Firepower / Secure Firewall / ASA / FTD) and Cisco Meraki (MX, vMX, Z)**, normalized into one schema and refreshed every Monday by GitHub Actions.

Built so an AI (or a person) can answer "when does X go end of sale / end of engineering / end of support?" with one lookup.

## Files

| File | What it is |
|---|---|
| `data/eol.json` | Every record, all vendors. Start here. |
| `data/index.json` | `MODEL OR SKU (uppercase)` → list of record ids. Fast lookup. |
| `data/eol.csv` | Same as eol.json, flat, for spreadsheets. |
| `data/vendors/<vendor>.json` | One vendor's records, if you only need one. |
| `reports/upcoming.md` | Every milestone in the next 365 days, sorted by date. |
| `reports/changes.md` | What changed since the previous run (new EOL notices, moved dates). |
| `reports/fetch_health.txt` | Per-vendor status and record counts for the last run. |
| `raw/` | Fortinet's lifecycle RSS feeds as fetched. |

Raw URLs for agents:

```
https://raw.githubusercontent.com/jclark1978/eol-grabber/main/data/eol.json
https://raw.githubusercontent.com/jclark1978/eol-grabber/main/data/index.json
https://raw.githubusercontent.com/jclark1978/eol-grabber/main/reports/upcoming.md
```

## Record schema

```json
{
  "id": "palo-alto-networks:hardware:pa-3200-series",
  "vendor": "Palo Alto Networks",
  "product_line": "PA-Series",
  "type": "hardware",                 // hardware | software
  "category": "firewall",             // firewall | firewall-virtual | firewall-accessory | firewall-os
  "name": "PA-3200 Series",
  "models": ["PA-3220", "PA-3250", "PA-3260", "..."],
  "announced": null,                  // EOL notice date, when the vendor publishes it
  "end_of_sale": "2023-08-31",
  "end_of_engineering": null,         // see mapping below; null = vendor doesn't publish one
  "end_of_security_fixes": null,      // Cisco only
  "end_of_support": "2028-08-31",
  "last_supported_os": "PAN-OS 11.1",
  "last_os_end_of_engineering": "2027-05-03",  // that OS's end of engineering (joined)
  "replacement": "PA-3400 Series",
  "vendor_fields": { "...": "the vendor's own labels and raw values" },
  "source_url": "https://..."
}
```

All dates are ISO `YYYY-MM-DD`. **A null milestone means the vendor does not publish it. It is never guessed.**

## How each vendor's milestones map

| Normalized field | Fortinet | Palo Alto | Cisco (FTD/Firepower/ASA) | Meraki |
|---|---|---|---|---|
| `end_of_sale` | End of Order (EOO) | End-of-Sale | End-of-Sale Date | End-of-Sale Date |
| `end_of_engineering` | FortiOS: End of Engineering Support. Hardware: none | PAN-OS: end of Standard Support. Hardware: none | End of SW Maintenance Releases | none |
| `end_of_security_fixes` | none | none | End of Vulnerability/Security Support | none |
| `end_of_support` | End of Support (EOS) | Hardware: End-of-Life. PAN-OS: end of Extended Support (or Standard if none) | Last Date of Support | End-of-Support Date |
| `last_supported_os` | Last Supported Software Version (when listed) | Last Supported OS | not published as a field | n/a (cloud managed) |
| Kept in `vendor_fields` | Last Service Extension Date (last renewal) | Standard/Extended Support text | every milestone, bulletin ID (EOLxxxxx) | announcement section |

"End of engineering" is mostly a software milestone. For hardware, use `last_os_end_of_engineering`: the date the last OS that box can run stops getting regular fixes.

## Answering common questions

- **"When does a FortiGate-60F go EOS?"** Look up `FORTIGATE-60F` in `index.json`, then read `end_of_support` from the record.
- **"Is a PA-3220 still getting fixes?"** Record `pa-3200-series`: hardware `end_of_support` 2028-08-31, `last_supported_os` PAN-OS 11.1, `last_os_end_of_engineering` 2027-05-03. Palo Alto keeps the Last Supported OS in extended support until the hardware's EOL.
- **"When does FTD 7.2 stop getting updates?"** `FTD 7.2` is an index key. Read `end_of_engineering` and `end_of_security_fixes`.
- **Not in the data?** For Fortinet, Palo Alto and Meraki that means the vendor hasn't announced an EOL for it (their pages say so). For Cisco it usually means the same, but Cisco's listings aren't complete; see Known gaps.

## Sources

| Vendor | Source | Method |
|---|---|---|
| Fortinet | `support.fortinet.com/rss/Hardware.xml`, `Software.xml` | Official RSS. Firewall categories only (FortiGate, FortiGateVoice, FortiWiFiVoice, FortiGateModule) and FortiOS. |
| Palo Alto | Hardware End-of-Life Dates page, End-of-Life Summary page | HTML tables. PA firewalls and PAN-OS. Skips ION, Panorama M-, WildFire. |
| Cisco | EoL listing pages in `sources.yaml` and each linked bulletin | Crawls listings, parses each bulletin's milestone and part-number tables. Skips subscription-only and license bulletins. |
| Meraki | documentation.meraki.com EOL Products and Dates | HTML tables, MX / vMX / Z sections. |

## Weekly run and safeguards

`.github/workflows/grab.yml` runs Mondays at ~6:29 AM ET, on manual dispatch (optionally for one vendor), and whenever the fetcher code or `sources.yaml` changes.

- Each vendor is fetched independently. If one errors, or returns fewer records than its `min_records` in `sources.yaml`, **last week's data for that vendor is kept**, the problem is written to `reports/fetch_health.txt`, the other vendors still update, and the run is marked failed so GitHub emails you.
- Timestamps only change when a vendor's data changes, so quiet weeks don't create noise.

## Known gaps

- **Cisco listing pages are incomplete.** Some hardware bulletins (ASA 5506-X, 5508-X/5516-X, 5525-X/5545-X/5555-X) aren't linked from Cisco's listings, so they're in `sources.yaml` → `cisco.extra_bulletins`. Add any other bulletin URL there.
- **Cisco may block GitHub's runners.** Cisco's CDN rejects browser-style user agents from datacenter IPs. The fetcher uses a plain client string, which works today. If Cisco starts failing in `fetch_health.txt`, this is the likely cause.
- **Cisco bulletins are per announcement, not per model.** One record can cover a whole series. All its part numbers are in `models` and in the index.
- **Fortinet `announced`** comes from the feed's item date. It's null for products loaded on the feed's 2017-01-14 start date and for entries whose date is after End of Order (later edits).
- **Meraki MX firmware** lifecycle isn't covered (cloud managed).
- **FTD 7.4 / 7.6 and newer** have no EOL bulletin yet, so they don't appear.

## Run locally

```bash
pip install -r requirements.txt
python grab.py                 # all vendors
python grab.py --only cisco    # one vendor
```
