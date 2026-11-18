#!/usr/bin/env node
/*
 * firewall-eol helper (v1.0.0)
 * Looks up firewall end-of-life data from jclark1978/eol-grabber.
 * No dependencies. Node 18+ (uses global fetch).
 *
 *   node eol.js 60F PA-3220 "FTD 7.2" MX84        look up models / OS versions
 *   node eol.js --upcoming 180                      milestones in the next 180 days
 *   node eol.js --upcoming 365 --vendor fortinet    one vendor (fortinet|paloalto|cisco|meraki)
 *   node eol.js --as-of 2027-06-01 60F              evaluate status on another date
 *
 * Prints one JSON object. Everything the answer needs is in it.
 */
"use strict";

const BASE = process.env.EOL_DATA_BASE || "https://raw.githubusercontent.com/jclark1978/eol-grabber/main";
const DATA_URL = `${BASE}/data/eol.json`;
const HEALTH_URL = `${BASE}/reports/fetch_health.txt`;
const REPO_URL = "https://github.com/jclark1978/eol-grabber";

const VENDOR_KEYS = {
  fortinet: "Fortinet",
  paloalto: "Palo Alto Networks",
  palo: "Palo Alto Networks",
  cisco: "Cisco",
  ftd: "Cisco",
  meraki: "Cisco Meraki",
};

const MILESTONES = [
  ["end_of_sale", "End of Sale"],
  ["end_of_engineering", "End of Engineering"],
  ["end_of_security_fixes", "End of Security Fixes"],
  ["end_of_support", "End of Support"],
];

// ---------- args ----------
function parseArgs(argv) {
  const a = { queries: [], upcoming: null, vendor: null, asOf: null };
  for (let i = 0; i < argv.length; i++) {
    const t = argv[i];
    if (t === "--upcoming") a.upcoming = parseInt(argv[++i], 10);
    else if (t === "--vendor") a.vendor = (argv[++i] || "").toLowerCase();
    else if (t === "--as-of") a.asOf = argv[++i];
    else if (t === "-h" || t === "--help") a.help = true;
    else a.queries.push(t);
  }
  return a;
}

// ---------- normalization ----------
const alnum = (s) => String(s).toUpperCase().replace(/[^A-Z0-9.]/g, "");

// Flavor = which product family a bare code belongs to.
function flavorOf(text) {
  const u = String(text).toUpperCase().replace(/[^A-Z0-9]/g, "");
  if (/^(FORTIWIFIVOICE)/.test(u)) return "fortiwifi";
  if (/^(FORTIWIFI|FWF)/.test(u)) return "fortiwifi";
  if (/^(FORTIGATERUGGED|FGR|RUGGED)/.test(u)) return "rugged";
  return "plain";
}

// Strip vendor / family prefixes and noise so "FortiGate 60F", "FG-60F" and
// "60F" all become "60F"; "Firepower 2110" / "FPR-2110" -> "2110";
// "ASA 5516-X" -> "5516"; "MX84-HW" -> "MX84"; "PA-3220" -> "3220".
function coreKey(text) {
  let u = String(text).toUpperCase().replace(/[^A-Z0-9.]/g, "");
  u = u.replace(/^(FORTINET)/, "");
  u = u.replace(/^(FORTIGATERUGGED|FORTIGATEVOICE|FORTIWIFIVOICE|FORTIGATE|FORTIWIFI|FGT|FGR|FWF|FG)/, "");
  u = u.replace(/^(PALOALTONETWORKS|PALOALTO|PANPA|PA)(?=\d)/, "");
  u = u.replace(/^(CISCO)/, "");
  u = u.replace(/^(SECUREFIREWALL|FIREPOWER|FPR)(?=\d)/, "");
  u = u.replace(/^(ASA)(\d{4})X?$/, "$2");
  u = u.replace(/^(MERAKI)/, "");
  u = u.replace(/HW$/, "");
  return u;
}

// Software keys: "FortiOS 7.2.8" -> "FORTIOS7.2" etc.
function softwareKeys(text) {
  const u = String(text).toUpperCase().replace(/\s+/g, " ").trim();
  const m = u.match(/^(FORTIOS|PAN-?OS|FTD|FMC|FXOS|ASA)\s*V?(\d+)\.(\d+)/);
  if (!m) return [];
  const fam = m[1].replace("-", "") === "PANOS" ? "PAN-OS" : m[1];
  const famOut = { FORTIOS: "FortiOS", "PAN-OS": "PAN-OS", FTD: "FTD", FMC: "FMC", FXOS: "FXOS", ASA: "ASA" }[fam];
  return [`${famOut} ${m[2]}.${m[3]}`.toUpperCase()];
}

function buildIndex(records) {
  const exact = new Map();  // uppercase model string -> Set(ids)
  const core = new Map();   // coreKey -> [{id, flavor}]
  const add = (map, k, v) => { if (!k) return; if (!map.has(k)) map.set(k, []); map.get(k).push(v); };
  for (const r of records) {
    const names = new Set([r.name, ...r.models]);
    // Cisco part numbers -> base model (FPR2110-NGFW-K9 -> FPR2110)
    if (r.vendor === "Cisco" && r.type === "hardware") {
      for (const m of r.models) {
        const b = String(m).toUpperCase().match(/^(FPR|ASA)-?(\d{4})/);
        if (b) names.add(`${b[1]}${b[2]}`);
      }
    }
    for (const n of names) {
      const up = String(n).toUpperCase().trim();
      add(exact, up, r.id);
      if (r.type === "hardware") add(core, coreKey(n), { id: r.id, flavor: flavorOf(n), vendor: r.vendor });
    }
  }
  return { exact, core };
}

// ---------- status ----------
function statusOf(r, today) {
  const passed = MILESTONES.filter(([k]) => r[k] && r[k] <= today);
  const next = MILESTONES.filter(([k]) => r[k] && r[k] > today).sort((a, b) => (r[a[0]] < r[b[0]] ? -1 : 1))[0];
  let phase;
  if (r.end_of_support && r.end_of_support <= today) phase = "End of support (no vendor support)";
  else if (r.end_of_security_fixes && r.end_of_security_fixes <= today) phase = "Past end of security fixes";
  else if (r.end_of_engineering && r.end_of_engineering <= today) phase = "Past end of engineering (no regular fixes)";
  else if (r.end_of_sale && r.end_of_sale <= today) phase = "End of sale (still supported)";
  else if (r.end_of_sale || r.end_of_support) phase = "EOL announced, still orderable";
  else phase = "No EOL dates published";
  const daysTo = (d) => Math.round((Date.parse(d) - Date.parse(today)) / 86400000);
  return {
    phase,
    next_milestone: next ? { milestone: next[1], date: r[next[0]], days_away: daysTo(r[next[0]]) } : null,
    passed: passed.map(([k, l]) => l),
  };
}

function slim(r, today, byId, osIndex) {
  const out = {
    id: r.id, vendor: r.vendor, product_line: r.product_line, type: r.type, category: r.category,
    name: r.name,
    models: r.models.length > 12 ? [...r.models.slice(0, 12), `(+${r.models.length - 12} more)`] : r.models,
    announced: r.announced, end_of_sale: r.end_of_sale, end_of_engineering: r.end_of_engineering,
    end_of_security_fixes: r.end_of_security_fixes, end_of_support: r.end_of_support,
    last_supported_os: r.last_supported_os, last_os_end_of_engineering: r.last_os_end_of_engineering,
    replacement: r.replacement, source_url: r.source_url,
    status: statusOf(r, today),
  };
  if (r.vendor === "Fortinet" && r.type === "hardware" && r.vendor_fields && r.vendor_fields["Last Service Extension"]) {
    out.last_service_extension = r.vendor_fields["Last Service Extension"];
  }
  if (r.vendor_fields && r.vendor_fields.bulletin_id) out.bulletin_id = r.vendor_fields.bulletin_id;
  if (r.last_supported_os) {
    const ids = osIndex.get(String(r.last_supported_os).toUpperCase()) || [];
    const os = ids.map((i) => byId.get(i)).find((x) => x && x.vendor === r.vendor && x.type === "software");
    if (os) out.last_os = { name: os.name, end_of_engineering: os.end_of_engineering, end_of_support: os.end_of_support };
  }
  return out;
}

// ---------- resolve one query ----------
function resolve(q, idx, byId, vendorFilter) {
  const keep = (ids) => [...new Set(ids)].map((i) => byId.get(i)).filter((r) => r && (!vendorFilter || r.vendor === vendorFilter));
  const up = q.toUpperCase().trim();

  // 1. exact model / SKU / OS key
  let hits = keep(idx.exact.get(up) || []);
  if (hits.length) return { method: "exact", hits };

  // 2. software family + version (patch trimmed to major.minor)
  for (const k of softwareKeys(q)) {
    hits = keep(idx.exact.get(k) || []);
    if (hits.length) return { method: "software", hits };
  }

  // 3. hardware core key with flavor preference
  const ck = coreKey(q);
  const fl = flavorOf(q);
  let cands = (idx.core.get(ck) || []).filter((c) => !vendorFilter || c.vendor === vendorFilter);
  if (cands.length) {
    const sameFlavor = cands.filter((c) => c.flavor === fl);
    if (sameFlavor.length) cands = sameFlavor;
    // A bare code means the FortiGate (not FortiWiFi/Rugged) when one exists.
    hits = keep(cands.map((c) => c.id));
    const vendors = new Set(hits.map((h) => h.vendor));
    if (vendors.size > 1) return { method: "ambiguous", hits };
    // Cisco: a model's parts can show up in a later series bulletin (bundles,
    // spares). Prefer the bulletin that names the model; list the rest.
    if (hits.length > 1) {
      const named = hits.filter((h) => alnum(h.name).includes(ck));
      if (named.length && named.length < hits.length) {
        return { method: "core", hits: named, also: hits.filter((h) => !named.includes(h)) };
      }
    }
    return { method: "core", hits };
  }

  // 4. suggestions: variants that start with the core key
  const sugg = [];
  if (ck.length >= 2) {
    for (const [k, list] of idx.core) {
      if (k.startsWith(ck) && k !== ck) for (const c of list) if (!vendorFilter || c.vendor === vendorFilter) sugg.push(byId.get(c.id).name);
    }
  }
  return { method: "not_found", hits: [], suggestions: [...new Set(sugg)].slice(0, 10) };
}

async function getText(url) {
  const r = await fetch(url, { headers: { "User-Agent": "firewall-eol-skill" } });
  if (!r.ok) throw new Error(`HTTP ${r.status} for ${url}`);
  return r.text();
}

function parseHealth(txt) {
  const out = { checked_at: null, vendors: {} };
  const m = txt.match(/^Fetch health, (\S+)/m);
  if (m) out.checked_at = m[1];
  for (const line of txt.split("\n")) {
    const v = line.match(/^(fortinet|paloalto|meraki|cisco)\s+(OK|FAILED)\s+(.*)$/);
    if (v) out.vendors[v[1]] = { status: v[2], detail: v[3].trim() };
  }
  return out;
}

async function main() {
  const a = parseArgs(process.argv.slice(2));
  if (a.help || (!a.queries.length && !a.upcoming)) {
    console.log(JSON.stringify({ error: "usage: node eol.js [--vendor X] [--as-of YYYY-MM-DD] [--upcoming DAYS] QUERY..." }));
    return;
  }
  const vendorFilter = a.vendor ? VENDOR_KEYS[a.vendor] : null;
  if (a.vendor && !vendorFilter) {
    console.log(JSON.stringify({ error: `unknown vendor "${a.vendor}" (use fortinet, paloalto, cisco, meraki)` }));
    return;
  }
  const today = a.asOf || new Date().toISOString().slice(0, 10);

  let data, health = null;
  try {
    data = JSON.parse(await getText(DATA_URL));
  } catch (e) {
    const msg = /HTTP 404/.test(e.message)
      ? "eol-grabber data not found (404). The repository may be private or renamed."
      : `Could not reach GitHub for eol-grabber data: ${e.message}`;
    console.log(JSON.stringify({ error: msg }));
    return;
  }
  try { health = parseHealth(await getText(HEALTH_URL)); } catch (_) { /* optional */ }

  const records = data.records;
  const byId = new Map(records.map((r) => [r.id, r]));
  const idx = buildIndex(records);

  const out = {
    source: { repo: REPO_URL, generated_at: data.generated_at, vendors: data.vendors, health },
    as_of: today,
  };
  const warnings = [];
  if (health) {
    for (const [v, h] of Object.entries(health.vendors)) {
      if (h.status !== "OK") warnings.push(`${v}: last weekly fetch FAILED, data may be stale (${h.detail})`);
    }
    if (health.checked_at) {
      const age = (Date.parse(today) - Date.parse(health.checked_at.slice(0, 10))) / 86400000;
      if (age > 10) warnings.push(`Data last checked ${health.checked_at.slice(0, 10)} (${Math.round(age)} days ago); the weekly update may not be running.`);
    }
  }

  if (a.queries.length) {
    out.results = a.queries.map((q) => {
      const res = resolve(q, idx, byId, vendorFilter);
      const base = { query: q, match: res.method };
      if (res.method === "not_found") {
        return {
          ...base,
          records: [],
          suggestions: res.suggestions,
          note: "Not in the EOL data. For Fortinet, Palo Alto and Meraki this means the vendor has not announced an EOL. For Cisco it usually means the same, but Cisco's listings are incomplete.",
        };
      }
      const o = { ...base, records: res.hits.map((r) => slim(r, today, byId, idx.exact)) };
      if (res.method === "ambiguous") {
        o.note = "Matches models from more than one vendor. Ask the user which one they mean.";
      }
      if (res.also && res.also.length) {
        o.also_listed_in = res.also.map((r) => ({ name: r.name, end_of_sale: r.end_of_sale, end_of_support: r.end_of_support, source_url: r.source_url }));
        o.also_note = "Some part numbers for this model (bundles, spares) also appear in these later notices with different dates.";
      }
      return o;
    });
  }

  if (a.upcoming) {
    const end = new Date(Date.parse(today) + a.upcoming * 86400000).toISOString().slice(0, 10);
    const rows = [];
    for (const r of records) {
      if (vendorFilter && r.vendor !== vendorFilter) continue;
      for (const [k, label] of MILESTONES) {
        const d = r[k];
        if (d && d >= today && d <= end) rows.push({ date: d, vendor: r.vendor, name: r.name, type: r.type, category: r.category, milestone: label, source_url: r.source_url });
      }
    }
    rows.sort((x, y) => (x.date < y.date ? -1 : x.date > y.date ? 1 : x.vendor.localeCompare(y.vendor)));
    out.upcoming = { from: today, to: end, count: rows.length, rows };
  }

  if (warnings.length) out.warnings = warnings;
  console.log(JSON.stringify(out, null, 2));
}

main().catch((e) => console.log(JSON.stringify({ error: String(e && e.message || e) })));
