#!/usr/bin/env python3
"""
ni_map_probe.py - can a Northern Ireland electricity map be fed? Log-only.

Nothing is stored and no file is written. The run always exits 0 so a dead
feed is a finding, not a failure. Standalone: imports nothing from build.py.

QUESTIONS, answered in a verdict block at the end:
  Q1 LISTING    does the DPuG_ID filter work, and what is kept for how long?
  Q2 METERED    which NI units report half-hourly metered output, how late?
  Q3 COVERAGE   do availability and dispatch quantity cover NI wind?
  Q4 DISPATCH   does availability minus metered give a sane dispatch-down?
  Q5 NORTH-SOUTH  is the tie-line flow published, or only a residual?
  Q6 LIVE       how much of NI can be drawn within the hour?
  Q7 PLACES     does NIE Networks give coordinates for every station?

CONFIRMED BY HAND, 31 Dec 2026, before this was written:
  BM-086 metered generation by unit, half-hourly, D+1, carries Jurisdiction
  BM-096 dispatch quantity by unit, half-hourly, D+1
  BM-101 average outturn availability by unit, half-hourly, D+1
  BM-160 dispatch instructions by unit, hourly file, same day
  BM-086 listing began at trade date 1 Nov 2026: about two months kept.

Usage: python3 scripts/ni_map_probe.py [--date YYYY-MM-DD]
"""
import argparse
import collections
import datetime as dt
import random
import re
import sys
import time
import xml.etree.ElementTree as ET

import requests

VERSION = "0.1.0"
UA = {"User-Agent": f"causeway-ni-map-probe/{VERSION} (contact@causewaygt.com)"}
TIMEOUT, RETRIES = 90, 3

SEMO = "https://reports.sem-o.com/api/v1/documents/static-reports"
SEMO_DOC = "https://reports.sem-o.com/documents/"
EIRGRID = "https://www.smartgriddashboard.com/api/chart/"
NIE = "https://nienetworks.opendatasoft.com/api/explore/v2.1/catalog/datasets"

REPORTS = {
    "BM-086": "metered generation by unit",
    "BM-096": "dispatch quantity by unit",
    "BM-101": "average outturn availability by unit",
    "BM-160": "dispatch instructions by unit",
    "BM-159": "outturn availability by unit",
    "BM-023": "final physical notifications",
    "BM-087": "interconnector flows",
    "BM-026": "imbalance price, 30 min",
}

# Unit register: name | code | GU id | connection station | technology.
# First four columns: SEMO "2026-27 NI CLAF Publication v1", re-issued yearly.
# Technology is NOT in that document. It is assigned here from the unit name
# and is a judgement (dagger); "?" where the name does not settle it.
REGISTER_TXT = """
Ballylumford BGT1|BGT1|GU_500283|Ballylumford 110kV|gas
Ballylumford BGT2|BGT2|GU_500284|Ballylumford 110kV|gas
Ballylumford B10|B10|GU_503740|Ballylumford 110kV|gas
Ballylumford B31|B31|GU_503720|Ballylumford 275kV|gas
Ballylumford B32|B32|GU_503730|Ballylumford 275kV|gas
Coolkeeragh C30|C30|GU_500040|Coolkeeragh 275kV|gas
Coolkeeragh CGT8|CGT8|GU_500041|Coolkeeragh 110kV|gas
Kilroot NIKG6|NIKG6|GU_504110|Kilroot 275kV|gas
Kilroot NIKG7|NIKG7|GU_504120|Kilroot 275kV|gas
Kilroot KGT1|KGT1|GU_500824|Kilroot 275kV|gas
Kilroot KGT2|KGT2|GU_500825|Kilroot 275kV|gas
Kilroot KGT3|KGT3|GU_500820|Kilroot 275kV|gas
Kilroot KGT4|KGT4|GU_500821|Kilroot 275kV|gas
Slieve Kirk|SLK|GU_501160|Slieve Kirk 110kV|wind
Brockaghboy|BKY|GU_501670|Brockaghboy 110kV|wind
Drumkee BESS|NIDK1|GU_503950|Tamnamore 110kV|battery
Mullavilly BESS|NIMZ1|GU_503960|Tandragee 110kV|battery
Castlereagh BESS|NICSB|GU_503350|Castlereagh 110kV|battery
Kells BESS|NIKEB|GU_503980|Kells 110kV|battery
Altahullion 1|ALT|GU_504060|Limavady 110kV|wind
Altahullion 2|AL2|GU_504160|Limavady 110kV|wind
Callagheen|CAL|GU_500020|Enniskillen 110kV|wind
Crockagarran|CRO|GU_501050|Dungannon 110kV|wind
Hunter's Hill|HUN|GU_501040|Omagh 110kV|wind
Lendrums Bridge 1|LEN|GU_504070|Omagh 110kV|wind
Lendrums Bridge 2|LEN1|GU_504050|Omagh 110kV|wind
Slieve Rushen 2|NISL2|GU_503900|Aghyoule 110kV|wind
Snugborough|SNU|GU_504230|Aghyoule 110kV|wind
Tappaghan|TAP|GU_500010|Omagh 110kV|wind
Slieve Divena|SD1|GU_500740|Omagh 110kV|wind
Garves|GAR|GU_500720|Coleraine 110kV|wind
Gruig|GRU|GU_504240|Coleraine 110kV|wind
Screggagh|SCR|GU_503850|Omagh 110kV|wind
Curryfree|CUR|GU_501150|Lisaghmore 110kV|wind
Crighshane|CRI|GU_503830|Magherakeel 110kV|wind
Church Hill|CHU|GU_503840|Magherakeel 110kV|wind
Carrickatane|CKT|GU_501190|Killymallaght 110kV|wind
Carn Hill|CNH|GU_501210|Carnmoney 110kV|wind
Dunmore|DMR|GU_501250|Coleraine 110kV|wind
Dunbeg|DBG|GU_503920|Coleraine 110kV|wind
Thornog|TNG|GU_503820|Magherakeel 110kV|wind
Molly Mountain|MYM|GU_503860|Aghyoule 110kV|wind
Monnaboy|MBY|GU_501360|Coolkeeragh 110kV|wind
Seegronan|SRN|GU_503780|Magherakeel 110kV|wind
Cloonty|CNY|GU_501390|Loguestown 110kV|wind
Tievenameenta|TMA|GU_501500|Magherakeel 110kV|wind
Ora More|ORA|GU_501520|Enniskillen 110kV|wind
Eglish|EGL|GU_501440|Killymallaght 110kV|wind
Long Mountain|LMT|GU_503810|Rasharkin 110kV|wind
Cregganconroe|CNR|GU_503940|Tremoge 110kV|wind
Gortfinbar|GFB|GU_503800|Tremoge 110kV|wind
Corby Knowe|CBY|GU_501410|Antrim 110kV|wind
Slieve Divena 2|SV1|GU_501550|Gort 110kV|wind
Altamuskin|AKN|GU_503790|Gort 110kV|wind
Inishative|INT|GU_503930|Tremoge 110kV|wind
Crockandun|CDN|GU_501710|Tremoge 110kV|wind
Shantavny Scotch|STS|GU_501700|Gort 110kV|wind
Altaveedan|AVN|GU_501620|Rasharkin 110kV|wind
Crockdun|CKD|GU_501430|Tremoge 110kV|wind
Rathsherry|RHY|GU_501680|Ballymena 110kV|wind
Elginny Hill|EGH|GU_501720|Ballymena 110kV|wind
Cornavarrow|CNV|GU_501750|Curraghmulkin 110kV|wind
Castlecraig|CCG|GU_501730|Curraghmulkin 110kV|wind
Teiges|TGS|GU_501740|Gort 110kV|wind
Craiggore|NICGR|GU_504030|Garvagh 110kV|wind
Evishagaran|NIEVG|GU_504040|Garvagh 110kV|wind
Rasharkin PV (Bann Road)|BNP|GU_501630|Rasharkin 110kV|solar
Lough Road PV|LRP|GU_504090|Lisburn 110kV|solar
Ballinderry Road PV|NIBDP|GU_501660|Lisburn 110kV|solar
Maghaberry Road PV|MRP|GU_503400|Lisburn 110kV|solar
Lisahally|LPS|GU_501350|Coolkeeragh 110kV|biomass
Ballykeel|NIBKL|GU_504200|Larne 110kV|?
Murley Mountain|NIMUR|GU_504260|Gort 110kV|wind
Ballydown BESS|NIBLD|GU_504250|Banbridge 110kV|battery
Carnmeen|CMN|GU_504340|Newry 110kV|?
Corlacky|NICKY|GU_504460|Garvagh 110kV|wind
Caherty|CHT|GU_504320|Ballymena 110kV|?
Contour Global APTG|NICG2|GU_500900|Lisburn 110kV|gas
Contour Global AGU|CGA|GU_500904|Lisburn 110kV|aggregated
Empower AGU|EMP|GU_501230||aggregated
iPower AGU||GU_501130||aggregated
"""
Unit = collections.namedtuple("Unit", "name code gu station tech")
REGISTER = {u.gu: u for u in (Unit(*line.split("|"))
            for line in REGISTER_TXT.strip().splitlines())}

VERDICTS = []


# ------------------------------------------------------------- utilities
def log(*a):
    print(f"[{dt.datetime.now(dt.timezone.utc):%H:%M:%S}]", *a, flush=True)


def verdict(q, state, text):
    """state: YES, PARTIAL, NO or NOT ANSWERED. A feed that failed to respond
    is NOT ANSWERED - silence from an endpoint is not evidence of absence."""
    VERDICTS.append((q, state, text))


def http_get(url, params=None):
    last = None
    for attempt in range(1, RETRIES + 1):
        try:
            r = requests.get(url, params=params, timeout=TIMEOUT, headers=UA)
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            last = e
            code = getattr(e.response, "status_code", None)
            if attempt == RETRIES or (code and code < 500 and code != 429):
                break
            time.sleep(2 ** attempt + random.uniform(0, 1.5))
    raise last


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def parse_xml(content):
    """SEMO documents are one flat list of elements, all data in attributes."""
    return [dict(el.attrib) for el in ET.fromstring(content)]


def semo_list(report, order="DESC", size=200):
    j = http_get(SEMO, {"DPuG_ID": report, "page": 1, "page_size": size,
                        "sort_by": "PublishTime", "order_by": order}).json()
    return j.get("items") or [], (j.get("pagination") or {}).get("totalItems")


def semo_doc(name):
    return parse_xml(http_get(SEMO_DOC + name).content)


def latest_by_date(items):
    """Newest publication per trade date. BM-086 is issued more than once."""
    out = {}
    for it in sorted(items, key=lambda i: str(i.get("PublishTime"))):
        if it.get("Date"):
            out[str(it["Date"])[:10]] = it
    return out


def unit_series(rows, field):
    """{unit: {start: MW}}. Nulls are dropped, never read as zero."""
    out = collections.defaultdict(dict)
    for r in rows:
        v = num(r.get(field))
        if v is not None and r.get("ResourceName") and r.get("StartTime"):
            out[r["ResourceName"]][r["StartTime"][:16]] = v
    return dict(out)


def ni_units(series):
    return {u for u in series if u.startswith("GU_5")}


def spilled(avail, actual):
    """MWh below availability over half-hours present in BOTH series, and the
    MWh above it. The second is the sanity check: it should be near zero."""
    both = avail.keys() & actual.keys()
    below = sum(max(0, avail[t] - actual[t]) for t in both) / 2
    above = sum(max(0, actual[t] - avail[t]) for t in both) / 2
    return below, above, len(both)


def eir_time(s):
    for f in ("%d-%b-%Y %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return dt.datetime.strptime(str(s)[:20].strip(), f)
        except ValueError:
            pass
    return None


def station_key(s):
    s = re.sub(r"\d+\s*/?\s*\d*\s*kv", " ", str(s).lower())
    s = re.sub(r"\b(main|gsp|bsp|central|substation|primary)\b", " ", s)
    return re.sub(r"[^a-z]", "", s)


# ---------------------------------------------------------------- probes
def probe_listing():
    listing, broken = {}, []
    for rid, what in REPORTS.items():
        try:
            items, total = semo_list(rid)
            old, _ = semo_list(rid, "ASC", 1)
            wrong = {i.get("DPuG_ID") for i in items} - {rid}
            if wrong or not items:
                broken.append(rid)
                log(f"Q1 {rid} filter ignored or empty: {len(items)} items, "
                    f"other IDs {sorted(map(str, wrong))[:5]}")
                continue
            listing[rid] = items
            log(f"Q1 {rid} {what}: {total} documents, oldest "
                f"{old[0].get('Date') if old else '?'}, newest "
                f"{items[0].get('Date')} published {items[0].get('PublishTime')}")
        except Exception as e:
            broken.append(rid)
            log(f"Q1 {rid} {e.__class__.__name__}: {str(e)[:120]}")
    verdict("Q1 LISTING",
            "NOT ANSWERED" if not listing else "PARTIAL" if broken else "YES",
            f"{len(listing)}/{len(REPORTS)} reports list by ID"
            + (f"; not usable: {', '.join(broken)}" if broken else "")
            + ". 'Oldest' above is the backfill limit")
    return listing


def probe_daily(listing, want=None):
    """Q2-Q4, on one trade date held by all three daily reports."""
    ids = ("BM-086", "BM-096", "BM-101")
    maps = {r: latest_by_date(listing.get(r, [])) for r in ids}
    common = set(maps["BM-086"]) & set(maps["BM-096"]) & set(maps["BM-101"])
    day = want or (max(common) if common else None)
    if not day or day not in common:
        for q in ("Q2 METERED", "Q3 COVERAGE", "Q4 DISPATCH"):
            verdict(q, "NOT ANSWERED", f"no trade date in all three ({want or 'any'})")
        return None, {}
    versions = [i for i in listing["BM-086"] if str(i.get("Date"))[:10] == day]
    log(f"Q2 trade date {day}; BM-086 issued {len(versions)}x: "
        + ", ".join(str(v.get("PublishTime")) for v in versions))
    if 3 < int(day[5:7]) < 11:
        log("Q2 WARNING summer date: check SEMO clock (UTC or local) before "
            "joining to EirGrid, which is local")

    rows, s = {}, {}
    for rid, field in zip(ids, ("MeteredMW", "DispatchQuantity", "AvgOutturnAvail")):
        try:
            rows[rid] = semo_doc(maps[rid][day]["ResourceName"])
            s[rid] = unit_series(rows[rid], field)
            log(f"Q2 {rid} {len(rows[rid])} rows, {len(s[rid])} units with "
                f"values, {len(ni_units(s[rid]))} NI")
            if rows[rid] and not s[rid]:
                log(f"Q2 {rid} field {field} missing; attributes are "
                    f"{sorted(rows[rid][0])}")
        except Exception as e:
            s[rid] = {}
            log(f"Q2 {rid} {e.__class__.__name__}: {str(e)[:120]}")

    meter, dq, av = (s[r] for r in ids)
    got = ni_units(meter)
    missing = sorted(set(REGISTER) - got)
    unknown = sorted(got - set(REGISTER))
    clash = {r["ResourceName"] for r in rows.get("BM-086", [])
             if r.get("ResourceName") and r.get("ResourceType") == "GEN"
             and (r.get("Jurisdiction") == "NI")
             != r["ResourceName"].startswith("GU_5")}
    if missing:
        log("Q2 in register, no metered row: "
            + ", ".join(f"{REGISTER[g].name} ({g})" for g in missing))
    if unknown:
        log("Q2 metered but not in register, needs naming: " + ", ".join(unknown))
    if clash:
        log("Q2 GU_5 prefix disagrees with Jurisdiction for: "
            + ", ".join(sorted(clash)))
    short = [g for g in got if len(meter[g]) < 46]
    verdict("Q2 METERED",
            "NOT ANSWERED" if not meter else "NO" if not got
            else "YES" if not missing and not unknown else "PARTIAL",
            f"{len(got & set(REGISTER))}/{len(REGISTER)} register units metered "
            f"on {day}; {len(unknown)} unnamed; {len(short)} with under 46 "
            "half-hours")

    wind = [u for u in REGISTER.values() if u.tech == "wind" and u.gu in got]
    ready = [u for u in wind if u.gu in av]
    with_dq = [u for u in wind if u.gu in dq]
    no_av = [u.name for u in wind if u.gu not in av]
    if no_av and av:
        log("Q3 wind with no availability, cannot show dispatch-down: "
            + ", ".join(no_av))
    verdict("Q3 COVERAGE",
            "NOT ANSWERED" if not (av and wind) else "NO" if not ready
            else "YES" if len(ready) == len(wind) else "PARTIAL",
            f"of {len(wind)} metered NI wind units, {len(ready)} have "
            f"availability and {len(with_dq)} have dispatch quantity")

    if not ready:
        verdict("Q4 DISPATCH", "NOT ANSWERED", "no wind unit has both series")
        return day, meter
    res, stations = [], collections.Counter()
    for u in ready:
        below, above, n = spilled(av[u.gu], meter[u.gu])
        by_dq = spilled(av[u.gu], dq[u.gu])[0] if u.gu in dq else None
        res.append((below, above, by_dq, u, sum(av[u.gu].values()) / 2, n))
        stations[u.station] += below
    res.sort(key=lambda r: -r[0])
    log("Q4 MWh below availability: by meter | by dispatch qty | above avail")
    for below, above, by_dq, u, a, n in res[:12]:
        log(f"Q4   {u.name:<20}{u.station:<22}{below:8.1f} | "
            f"{'-' if by_dq is None else format(by_dq, '.1f'):>8} | {above:6.1f}"
            f"   ({n} half-hours)")
    log("Q4 by station: " + ", ".join(f"{k} {v:.0f}"
                                      for k, v in stations.most_common(8)))
    tb, ta = sum(r[0] for r in res), sum(r[1] for r in res)
    tav = sum(r[4] for r in res)
    tdq = sum(r[2] for r in res if r[2] is not None)
    if tav <= 0:
        verdict("Q4 DISPATCH", "NOT ANSWERED", "no wind available that day")
        return day, meter
    # 5% is a judgement threshold: metered output should not exceed
    # availability, so a large overshoot means the two are not comparable.
    ok = ta / tav <= 0.05
    verdict("Q4 DISPATCH", "YES" if ok else "PARTIAL",
            f"{tb:.0f} MWh below {tav:.0f} available ({100 * tb / tav:.1f}%) by "
            f"meter, {tdq:.0f} MWh by dispatch quantity; {100 * ta / tav:.1f}% "
            "above availability (should be near 0). One day only; includes "
            "losses and forecast error; does not split constraint from "
            "curtailment")
    return day, meter


def eirgrid(chart, areas, day):
    """NI rows for one day. Month range as in build.py, then filtered."""
    d = dt.date.fromisoformat(day)
    fmt = lambda x: x.strftime("%d-%b-%Y")
    p = {"region": "NI", "chartType": chart, "dateRange": "month",
         "dateFrom": fmt(d - dt.timedelta(days=2)),
         "dateTo": fmt(d + dt.timedelta(days=1)), "areas": areas}
    for attempt in (1, 2):              # zero rows once is flakiness, not absence
        rows = (http_get(EIRGRID, p).json() or {}).get("Rows") or []
        if rows:
            break
        time.sleep(1.5)
    out = collections.defaultdict(list)
    for r in rows:
        t, v = eir_time(r.get("EffectiveTime")), num(r.get("Value"))
        if t and t.date() == d and v is not None:
            out[str(r.get("FieldName") or areas)].append(v)
    return {k: (sum(v) / len(v), len(v)) for k, v in out.items()}


def probe_north_south(day, meter):
    if not day:
        verdict("Q5 NORTH-SOUTH", "NOT ANSWERED", "no trade date to test")
        return
    got = {}
    for chart, areas in (("demand", "demandactual"),
                         ("generation", "generationactual"),
                         ("wind", "windactual"), ("solar", "solaractual"),
                         ("interconnection", "interconnection")):
        try:
            got[chart] = eirgrid(chart, areas, day)
            log(f"Q5 EirGrid NI {chart}: " + (", ".join(
                f"{k} mean {m:.0f} MW over {n} rows"
                for k, (m, n) in got[chart].items()) or "0 rows, twice"))
        except Exception as e:
            log(f"Q5 EirGrid NI {chart} {e.__class__.__name__}: {str(e)[:120]}")
    fields = got.get("interconnection") or {}
    direct = [k for k in fields
              if re.search(r"NORTH|TIE|N_?S\b|LOUTH|TANDRAGEE", k, re.I)]
    moyle = next((m for k, (m, _) in fields.items() if "MOYLE" in k.upper()), None)
    semo_m = next((v for k, v in meter.items() if "MOYLE" in k.upper()), None)
    if semo_m:
        sm = sum(semo_m.values()) / len(semo_m)
        same = "" if moyle is None else (
            "signs agree" if moyle * sm >= 0 else "SIGNS DISAGREE")
        log(f"Q5 SEMO metered Moyle mean {sm:.0f} MW {same}")
    first = lambda c: next(iter((got.get(c) or {}).values()), (None,))[0]
    dem, gen = first("demand"), first("generation")
    metered = sum(sum(v.values()) / len(v) for k, v in meter.items()
                  if k.startswith("GU_5") and v)
    if gen is not None and metered:
        log(f"Q5 NI generation {gen:.0f} MW against {metered:.0f} MW metered by "
            f"unit: {gen - metered:.0f} MW is embedded or unmetered")
    if direct:
        verdict("Q5 NORTH-SOUTH", "YES", f"published directly as {direct}")
    elif None not in (dem, gen, moyle):
        verdict("Q5 NORTH-SOUTH", "PARTIAL",
                f"no direct field; residual {dem - gen - moyle:+.0f} MW mean on "
                f"{day} (demand {dem:.0f} - generation {gen:.0f} - Moyle "
                f"{moyle:.0f}; positive = into NI). Absorbs every error in the "
                "three terms")
    else:
        verdict("Q5 NORTH-SOUTH", "NOT ANSWERED",
                "needs NI demand, generation and Moyle together; fields seen: "
                f"{list(fields) or 'none'}")


def probe_live(listing):
    """Dispatch instructions are EVENTS, not levels. A unit with no recent
    instruction is holding its last one, so a live map must carry it forward."""
    now = dt.datetime.now(dt.timezone.utc)
    seen, docs = collections.defaultdict(set), 0
    for it in listing.get("BM-160", [])[:24]:
        try:
            for r in semo_doc(it["ResourceName"]):
                if str(r.get("ResourceName", "")).startswith("GU_5"):
                    seen[r["ResourceName"]].add(str(r.get("InstructionCode")))
            docs += 1
        except Exception as e:
            log(f"Q6 {it.get('ResourceName')} {e.__class__.__name__}")
    if not docs:
        verdict("Q6 LIVE", "NOT ANSWERED", "no dispatch instruction file read")
        return
    pub = str(listing["BM-160"][0].get("PublishTime"))[:19]
    log(f"Q6 now {now:%Y-%m-%dT%H:%M:%S}Z, newest file {pub} (clock unstated)")
    tech = collections.Counter(REGISTER[g].tech if g in REGISTER else "unnamed"
                               for g in seen)
    codes = collections.Counter(c for v in seen.values() for c in v)
    log(f"Q6 instruction codes, by units using them: {dict(codes)}")
    verdict("Q6 LIVE", "PARTIAL" if seen else "NO",
            f"{len(seen)} NI units instructed across {docs} hourly files "
            f"({dict(tech)}). The rest need D+1 metered data or a share of the "
            "NI wind total")


def probe_places():
    try:
        ds, total = [], None
        while total is None or len(ds) < total:
            j = http_get(NIE, {"limit": 100, "offset": len(ds)}).json()
            page, total = j.get("results") or [], j.get("total_count") or 0
            ds += page
            if not page:
                break
    except Exception as e:
        log(f"Q7 NIE catalogue {e.__class__.__name__}: {str(e)[:120]}")
        verdict("Q7 PLACES", "NOT ANSWERED", "NIE Networks catalogue not read")
        return
    log(f"Q7 NIE Networks catalogue: {len(ds)} datasets")
    for d in ds:
        m = (d.get("metas") or {}).get("default") or {}
        if re.search(r"live|load|demand|generat|flow|capacity|line|site",
                     f"{d.get('dataset_id')} {m.get('title')}", re.I):
            log(f"Q7   {d.get('dataset_id')}: {m.get('records_count')} records, "
                f"modified {str(m.get('modified'))[:10]}, licence "
                f"{m.get('license')}, fields "
                f"{[f.get('name') for f in d.get('fields') or []][:14]}")
    site = next((d for d in ds if "grid-bulk-and-primary-sites"
                 in str(d.get("dataset_id"))), None)
    if not site:
        verdict("Q7 PLACES", "NO", "combined sites dataset not in catalogue")
        return
    try:
        recs = http_get(f"{NIE}/{site['dataset_id']}/exports/json").json()
    except Exception as e:
        log(f"Q7 sites {e.__class__.__name__}: {str(e)[:120]}")
        verdict("Q7 PLACES", "NOT ANSWERED", "sites dataset not read")
        return
    geo = [f.get("name") for f in site.get("fields") or []
           if f.get("type") in ("geo_point_2d", "geo_shape")]
    located = [r for r in recs if any(r.get(g) for g in geo)]
    names = {station_key(v) for r in located for v in r.values()
             if isinstance(v, str)}
    want = sorted({u.station.rsplit(" ", 1)[0]
                   for u in REGISTER.values() if u.station})
    miss = [w for w in want if station_key(w) not in names]
    if miss:
        log("Q7 no located match, place by hand: " + ", ".join(miss))
    n = len(want) - len(miss)
    verdict("Q7 PLACES", "YES" if not miss else "PARTIAL" if n else "NO",
            f"{n}/{len(want)} connection stations matched to a located site "
            f"({len(located)}/{len(recs)} records have {geo or 'no geo field'}). "
            "This places a unit at its grid node, not at the wind farm")


def guarded(q, fn, *a, default=None):
    """A bug or an unexpected shape in one probe must not lose the others."""
    try:
        return fn(*a)
    except Exception as e:
        log(f"{q} UNEXPECTED {e.__class__.__name__}: {str(e)[:200]}")
        verdict(q, "NOT ANSWERED", f"probe failed: {e.__class__.__name__}")
        return default


def main(argv=None):
    ap = argparse.ArgumentParser(description="NI electricity map feed probe")
    ap.add_argument("--date", help="trade date, YYYY-MM-DD (default: latest)")
    args = ap.parse_args(argv)
    if args.date:
        dt.date.fromisoformat(args.date)
    VERDICTS.clear()
    log(f"ni_map_probe {VERSION}; register {len(REGISTER)} units; log-only")
    listing = guarded("Q1 LISTING", probe_listing, default={})
    day, meter = guarded("Q2-Q4", probe_daily, listing, args.date,
                         default=(None, {}))
    guarded("Q5 NORTH-SOUTH", probe_north_south, day, meter)
    guarded("Q6 LIVE", probe_live, listing)
    guarded("Q7 PLACES", probe_places)
    log("=" * 24, "VERDICTS", "=" * 24)
    for q, state, text in VERDICTS:
        log(f"{q:<15}{state:<13}{text}")
    log("NOT TESTED: reuse terms. Read SEMO's and EirGrid's website terms by "
        "hand before publishing; NIE licences are logged per dataset under Q7")
    return 0


if __name__ == "__main__":
    sys.exit(main())
