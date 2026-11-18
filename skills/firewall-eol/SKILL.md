---
name: firewall-eol
description: End-of-sale, end-of-engineering and end-of-support dates for Fortinet FortiGate/FortiWiFi and FortiOS, Palo Alto PA-Series and PAN-OS, Cisco Firepower/Secure Firewall/ASA and FTD, and Cisco Meraki MX/Z, from the weekly eol-grabber data. Use for "when does the 60F go end of support", "is a PA-3220 still supported", "when does FTD 7.2 stop getting fixes", "is the MX84 EOL", "what firewalls go end of sale in the next 6 months", or any firewall lifecycle, EOL, EOS or LDoS question.
---

# Firewall EOL (v1.0.0, Claude)

Answer firewall lifecycle questions from the eol-grabber dataset, which is rebuilt every Monday from each vendor's official EOL pages. Read-only.

## Data source
All dates come from `jclark1978/eol-grabber` (https://github.com/jclark1978/eol-grabber). The helper `eol.js` does every fetch and match. Never answer an EOL date from memory or a web search, and never fetch or parse the data any other way.

## Step 0: Get and run the helper
1. Download the helper into your working folder (it has no dependencies; needs Node 18+):
   `curl -s -o eol.js https://raw.githubusercontent.com/jclark1978/eol-grabber/main/skills/firewall-eol/scripts/eol.js`
2. Pick the command. Pass each model or version exactly as typed, one argument each; quote names with spaces.

| The user asks | Command |
|---|---|
| One or more models or OS versions | `node eol.js 60F PA-3220 "Firepower 2110" MX84` |
| An OS version | `node eol.js "FortiOS 7.2" "PAN-OS 10.2" "FTD 7.2"` |
| Limit to one vendor (when a bare code is ambiguous) | add `--vendor fortinet` (or `paloalto`, `cisco`, `meraki`) |
| What goes EOL soon: "next 6 months" | `node eol.js --upcoming 180` (add `--vendor X` for one vendor) |
| Status on a future date: "where will the 60F be next June" | `node eol.js --as-of 2027-06-01 60F` |

3. It prints one JSON object. Build the whole answer from it:
   - `results[]`: one per query, with `match` (`exact`, `software`, `core`, `ambiguous`, `not_found`), `records[]`, and sometimes `note`, `suggestions`, `also_listed_in`.
   - Each record: `vendor`, `name`, `type`, `end_of_sale`, `end_of_engineering`, `end_of_security_fixes`, `end_of_support`, `last_supported_os`, `last_os` (that OS's own dates), `replacement`, `bulletin_id` (Cisco), `last_service_extension` (Fortinet), `source_url`, and `status` (`phase`, `next_milestone` with `days_away`).
   - `upcoming.rows[]` for `--upcoming`.
   - `warnings[]`: post every warning in one line each, above the answer.
4. `{"error": ...}` means the data couldn't be fetched. Say so in one line and stop. Never fall back to remembered dates.

## Step 1: Resolve
- Bare codes work: `60F`, `FG-60F`, `FortiGate 60F`, `3220`, `PA-3220`, `2110`, `FPR-2110`, `ASA 5516-X`, `MX84`. A bare FortiGate code means the FortiGate, not the FortiWiFi or Rugged, unless the user said so.
- `ambiguous`: the code matches more than one vendor. Ask which one (multiple-choice question tool when available), then rerun with `--vendor`.
- `not_found`: say it's not in the EOL data and post the `note` as written. If `suggestions` has entries, offer them ("Did you mean the FortiGate-60F-LENC?"). Do not guess dates.

## Step 2: Answer
Post one markdown table:

| Model | Status | End of Sale | End of Engineering | End of Support | Next milestone |
|---|---|---|---|---|---|

- Model: `name` (for long Cisco notice titles, shorten to the product, e.g. "Firepower 2100 Series").
- Status: `status.phase`.
- Dates as `Mon D, YYYY`. A null date shows "not published". Never fill one in.
- End of Engineering for hardware: if the record's own `end_of_engineering` is null and `last_os` exists, show `last_os.end_of_engineering` with "(via <last_os.name>)".
- Cisco records with `end_of_security_fixes`: add that date under End of Engineering as "Security fixes until <date>".
- Next milestone: "<milestone> in <days_away> days".

Under the table, 1 to 3 plain sentences on what it means for the customer. For example: "The 60F is still orderable until Jan 13, 2027 and supported until Jan 13, 2032." Or: "The PA-3220 can't be bought and runs PAN-OS 11.1 at most, which loses standard support May 3, 2027. Palo Alto keeps it on extended support until the hardware's end of life, Aug 31, 2028."

Add these when they apply:
- `replacement` present: "Vendor's recommended replacement: <replacement>."
- Fortinet hardware with `last_service_extension`: "Last date to renew support: <date>."
- `also_listed_in`: one line, "Some <model> bundles or spares also appear in <name> (end of support <date>); the dates above are for the appliance itself."
- Cisco: "<bulletin_id>" next to the source link.
- Competitor hardware past end of sale: one line noting the replacement window. If the user wants the FortiGate that replaces it, hand off to the fortigate-head-to-head skill.

End with one source line per record: "Source: <source_url>". Then: "Data: eol-grabber, last checked <source.health.checked_at as a date>."

## Upcoming milestones (`--upcoming`)
Post a table from `upcoming.rows[]`: Date, Vendor, Product, Milestone, sorted as given. Over 40 rows: group by vendor and show counts per milestone, then offer the full list. Mention `upcoming.count`.

## Rules
- Every date comes from the helper output. Nothing from memory, nothing estimated.
- "End of engineering" for hardware is usually not published (only Cisco publishes it). Say "not published" rather than implying it doesn't exist.
- Fortinet, Palo Alto and Meraki don't list a model until an EOL is announced, so "not in the data" for them means no EOL announced. For Cisco it usually means the same, but Cisco's listings are incomplete; say so.
- Cisco records are per EOL notice and can cover a whole series. Say which notice the dates came from.
