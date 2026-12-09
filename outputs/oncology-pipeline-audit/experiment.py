"""Offline replay. No networking, database writes, or imports of API settings."""
from collections import Counter
from urllib.parse import urljoin, parse_qs, urlsplit
import json
import re
import sqlite3
from unittest.mock import patch

from catalogue import ROOT, REF, REPO, BeautifulSoup, OncologyMedicines, normalize_drug_name, read_csv, read_json, save_rows
from src.scrapers.fdausa import FDAUSAScraper
from src.scrapers.healthcanada import HealthCanadaScraper
from src.scrapers.nafdac import NafDacScraper

current = OncologyMedicines.load()
fda_scraper = FDAUSAScraper()
canada_scraper = HealthCanadaScraper()
nafdac_scraper = NafDacScraper()

# Small audited enrichment. Whole product names/aliases only. Drug category and indication
# evidence differ from alias evidence; see reference-notes.md. No patterns trained on reasons.
ALLOW = {
    "dasatinib": ("dasatinib",), "pluvicto": ("lutetium lu 177 vipivotide tetraxetan",),
    "methotrexate": ("methotrexate",), "jamp methotrexate": ("methotrexate",),
    "bexarotene": ("bexarotene",), "herceptin": ("trastuzumab",),
    "darzalex": ("daratumumab",), "jakavi": ("ruxolitinib",),
    "ibrance": ("palbociclib",), "iclusig": ("ponatinib",), "imfinzi": ("durvalumab",),
    "mabthera": ("rituximab",), "rituximab": ("rituximab",),
    "avastin": ("bevacizumab",), "tecentriq": ("atezolizumab",),
    "kadcyla": ("trastuzumab emtansine",), "targretin": ("bexarotene",),
    "phesgo": ("pertuzumab", "trastuzumab"),
    "pertuzumab and trastuzumab": ("pertuzumab", "trastuzumab"),
    "capecitabine": ("capecitabine",), "tegafur": ("tegafur",),
    "5-fluorouracil": ("fluorouracil",), "fluorouracil": ("fluorouracil",),
    "rituxan hycela": ("hyaluronidase human", "rituximab"),
    "teysuno": ("tegafur", "gimeracil", "oteracil"),
    "mito-medac": ("mitomycin",),
}
NEGATIVE = {
    "webcol alcohol prep pad", "medline alcohol prep pad", "lucky ice cool mouthwash",
    "emend", "propranolol hydrochloride", "propranolol", "ondansetron",
    "neupogen", "elitek", "prolia", "ponlimsi", "simulect", "defitelio",
    "dexamethasone moxifloxacin ketorolac", "roactemra", "hemlibra",
}
CONDITIONAL = {"dexamethasone phosphate", "dexamethasone", "leucovorin", "xagrid", "anagrelide"}

def product_key(field):
    # Accept only a delimited product name after source-specific extraction. No text-wide scan.
    return normalize_drug_name(field)

def classify(products):
    ingredients = []
    outcomes = []
    for affected in products:
        name, _, context = affected.partition("|")
        key = product_key(name)
        if key in NEGATIVE or context == "intravitreal":
            outcomes.append("exclude")
        elif key in CONDITIONAL or key not in ALLOW:
            outcomes.append("review")
        else:
            outcomes.append("include")
            ingredients.extend(ALLOW[key])
    decision = "include" if "include" in outcomes else "review" if "review" in outcomes or not outcomes else "exclude"
    return decision, list(dict.fromkeys(ingredients)), outcomes

def fda_records():
    return {r["recall_number"]: r for f in ("fda-case.json", "fda-window.json", "fda-events.json", "fda-100168.json", "fda-holdout.json")
            for r in read_json(REF / f)["results"] if r["recall_number"]}

def baseline(case, raw_fda, raw_ca, raw_ema, pages):
    source, key, fallback = (case[name] for name in ("source", "source_key", "feed_input"))
    if source == "FDA_US":
        record = raw_fda[key]
        with patch.object(fda_scraper, "_fetch_all_openfda", return_value=[record]):
            from datetime import datetime, timezone
            fda_scraper.start_date = datetime(2019, 1, 1, tzinfo=timezone.utc)
            alerts = fda_scraper.standardize()
        return alerts[0].product_name if alerts else ""
    if source == "HEALTH_CANADA" and key in raw_ca:
        record = raw_ca[key]
        with patch.object(canada_scraper, "_fetch_feed", return_value=[record]):
            alerts = canada_scraper.standardize()
        return alerts[0].product_name if alerts else ""
    if source == "NAFDAC_NG":
        cfg = nafdac_scraper.cfg["listing"]
        # Use the real detail HTML with the known official listing row category/date.
        # The live listing HTML was not reliably downloadable.
        assert cfg["item_selector"] == "table tbody tr", cfg["item_selector"]
        cells = ['<td></td>' for _ in range(8)]
        for col, val in ((cfg["link_selector"], f'<a class="ninja_table_permalink" href="{case["notice_url"]}">Notice</a>'),
                         (cfg["date_selector"], "12-Mar-26"), (cfg["fields"]["category"], "Drugs")):
            i = int(re.search(r"nth-child\((\d+)\)", col)[1])-1
            cells[i] = f"<td>{val}</td>"
        listing = BeautifulSoup("<table><tbody><tr>"+"".join(cells)+"</tr></tbody></table>", "html.parser")
        details = BeautifulSoup((REF / f"nafdac-{key}.html").read_bytes(), "html.parser")
        with patch.object(nafdac_scraper, "scrape", return_value={"html": details}):
            alerts = nafdac_scraper._parse_listing_page(listing, nafdac_scraper.cfg["base_url"])
        return alerts[0].product_name if alerts else ""
    if source == "MHRA_UPDATE":
        return ""  # This path is outside the active feed/URL allowlist.
    if source == "EMA_EU":
        record = raw_ema[key]
        value = record["active_substances"] or record["name_of_medicine"]
    elif source in {"WHO", "MHRA_UK", "FDA_GH"}:
        value = pages[source].get(key, fallback)
        if source == "FDA_GH":
            value = re.sub(r"(?<=\w)(injection|tablets?|capsules?)\b", r" \1", value, flags=re.I)
    else:
        value = fallback
    match = current.match(value)
    return match.label if match else ""

def snapshot_rows(db, query):
    with sqlite3.connect(f"{db.as_uri()}?mode=ro&immutable=1", uri=True) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute(query)]

def metrics(rows, field):
    keys = Counter()
    for row in rows:
        if row["manual_scope"] == "review":
            keys["unscored_truth"] += 1
            continue
        if row[field] == "review":
            keys["classified_review"] += 1
        positive = row[field] == "include"
        relevant = row["manual_scope"] == "include"
        keys["tp" if positive and relevant else "fp" if positive else "fn" if relevant else "tn"] += 1
    tp, fp, fn, tn = (keys[k] for k in ("tp", "fp", "fn", "tn"))
    def divide(n, d): return round(n/d, 4) if d else None
    return {"TP": tp, "FP": fp, "FN": fn, "TN": tn, "precision": divide(tp, tp+fp), "recall": divide(tp, tp+fn),
            "false_positive_rate": divide(fp, fp+tn), "false_negative_rate": divide(fn, fn+tp),
            "adjudication_pending_unscored": keys["unscored_truth"], "held_on_scored_cases": keys["classified_review"]}

def corroborated_identity_keys():
    """Nominate candidates from reference agreement, still subject to indication review."""
    categories = {"Chemotherapy", "Biologic therapy (BRM, immunotherapy)", "Hormones and hormonal mechanisms"}
    owners = {}
    for row in read_csv(REF / "seer-drugs.download"):
        for name in (row["Name"], *row["Alternate Name"].split(";")):
            if key := normalize_drug_name(name):
                owners.setdefault(key, set()).add(row["Name"])
    candidates = set()
    for row in read_csv(REF / "seer-drugs.download"):
        if row["Category"] not in categories or row["Do not code"] != "NO" or not row["Primary Site"]:
            continue
        for name in (row["Name"], *row["Alternate Name"].split(";")):
            key = normalize_drug_name(name)
            if len(key) > 4 and key in current.aliases and len(owners[key]) == 1:
                candidates.add(key)
    return candidates

def evaluate_holdout(raw_fda, raw_ca, raw_ema, pages):
    rows = []
    seen = set()
    candidates = corroborated_identity_keys()
    for case in read_csv(ROOT / "fda-holdout-labels.csv"):
        record = raw_fda[case["source_key"]]
        label = baseline({**case, "source": "FDA_US", "feed_input": ""}, raw_fda, raw_ca, raw_ema, pages)
        decision, ingredients, _ = classify([case["affected_product"]])
        corroborated = ""
        if decision == "review":
            generic = (record.get("openfda") or {}).get("generic_name") or []
            identity_keys = {product_key(case["affected_product"]), *(product_key(value) for value in generic)}
            matched = candidates & identity_keys
            if len(matched) == 1:
                corroborated = next(iter(matched))
        rows.append({**case, "event": record["event_id"], "current_decision": "include" if label else "exclude",
                     "current_label": label, "proposed_decision": decision,
                     "proposed_ingredients": ";".join(ingredients),
                     "corroborated_key": corroborated,
                     "reference_candidate_decision": "include" if corroborated else decision})
        seen.add(case["source_key"])
    save_rows(ROOT / "fda-holdout-results.csv", rows)
    feed = read_json(REF / "fda-holdout.json")
    current_hits = Counter()
    for record in feed["results"]:
        number = record["recall_number"]
        if not number:
            continue
        label = baseline({"source": "FDA_US", "source_key": number, "feed_input": ""},
                         raw_fda, raw_ca, raw_ema, pages)
        if label:
            current_hits[label] += 1
    return {"feed_rows": len(feed["results"]), "feed_total": feed["meta"]["results"]["total"],
            "current_inclusion_labels_over_full_feed": dict(current_hits),
            "labeled_subset_count": len(seen), "current": metrics(rows, "current_decision"),
            "frozen_prototype": metrics(rows, "proposed_decision"),
            "corroborated_reference_keys": len(candidates),
            "candidate_only_screen": metrics(rows, "reference_candidate_decision")}

def run():
    raw_fda = fda_records()
    raw_ca = {r["NID"]: r for r in read_json(REF / "canada.json")}
    raw_ema = {r["dhpc_url"]: r for r in read_json(REF / "ema.json")["data"]}
    pages = {}
    for source, path, host, selector in [
        ("WHO", "who.html", "https://www.who.int", ".list-view.vertical-list .list-view--item a[href]"),
        ("MHRA_UK", "mhra.html", "https://www.gov.uk", ".gem-c-document-list__item-title a[href]"),
    ]:
        nodes = BeautifulSoup((REF / path).read_bytes(), "html.parser").select(selector)
        pages[source] = {urljoin(host, a["href"]): (a.select_one(".heading") or a).get_text(" ", strip=True) for a in nodes}
    pages["FDA_GH"] = {row["source_url"]: BeautifulSoup(row["title"]["rendered"], "html.parser").get_text(" ", strip=True)
                       for f in ("ghana.json", "ghana-alert.json") for row in read_json(REF / f)}
    dbs = {"public_snapshot": (REPO / "apps/api/data/v2.db", "alerts"),
           "legacy_recalls": (REPO / "src/data/recalls.db", "recalls"),
           "legacy_review": (REPO / "src/data/recalls.db", "review_queue")}
    stored = {label: snapshot_rows(db, f"select * from {table}") for label, (db, table) in dbs.items()}
    def local_ids(case, table):
        event = raw_fda[case["source_key"]]["event_id"] if case["source"] == "FDA_US" else ""
        rows = stored[table]
        if event:
            return [row["record_id"] for row in rows
                    if row["source_id"] == case["source"]
                    and (parse_qs(urlsplit(row["source_url"]).query).get("Event") == [event]
                         or "event_id:" + event in row["source_url"])
                    and row["product_name"].casefold() == case["stored_name"].casefold()]
        return [row["record_id"] for row in rows if row["source_url"].rstrip("/") == case["notice_url"].rstrip("/")]
    results = []
    for case in read_csv(ROOT / "verified-sample.csv"):
        case["feed_input"] = case["feed_input"].strip()
        label = baseline(case, raw_fda, raw_ca, raw_ema, pages)
        decision, ingredients, outcomes = classify(case["affected_products"].split(";") if case["affected_products"] else [])
        results.append({**case, "current_decision": "include" if label else "exclude", "current_first_label": label,
                        "proposed_decision": decision, "proposed_ingredients": ";".join(ingredients),
                        "proposed_product_states": ";".join(outcomes),
                        **{key+"_ids": ";".join(local_ids(case,key)) for key in stored}})
    save_rows(ROOT / "experiment-results.csv", results)
    alias_rows = []
    for term in ("MabThera", "Jakavi", "Mito-Medac", "Teysuno", "Phesgo",
                 "Pertuzumab and Trastuzumab", "Rituxan Hycela", "Propranolol", "5-FU"):
        match = current.match(term)
        proposed, ingredients, _ = classify([term])
        alias_rows.append({"identity": term, "current": ";".join(match.ingredients) if match else "",
                           "prototype_decision": proposed, "prototype_ingredients": ";".join(ingredients)})
    save_rows(ROOT / "identity-checks.csv", alias_rows)
    summary = {
        "scope": "purposefully selected notices; proposed affected fields manually transcribed; current sources replayed without lookback except route boundary",
        "total": len(results),
        "current": metrics(results, "current_decision"),
        "proposed": metrics(results, "proposed_decision"),
        "for_each_source": {source: {field: metrics([r for r in results if r["source"] == source], field)
                                     for field in ("current_decision", "proposed_decision")}
                            for source in sorted({r["source"] for r in results})},
        "fda_date_window": evaluate_holdout(raw_fda, raw_ca, raw_ema, pages),
        "storage": {key: {"rows": len(items), "by_source": dict(Counter(r["source_id"] for r in items)),
                          "labels_unmatched_by_current_matcher": sum(not current.match(r["product_name"]) for r in items),
                          "distinct_urls": len({r["source_url"] for r in items})}
                    for key, items in stored.items()},
        "legacy_and_public_same_record_ids": len({r["record_id"] for r in stored["public_snapshot"]} &
                                                {r["record_id"] for r in stored["legacy_recalls"]}),
    }
    (ROOT / "experiment-summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))

if __name__ == "__main__":
    run()
