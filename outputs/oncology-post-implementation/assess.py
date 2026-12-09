"""Read-only replay against the checked-out application. Run from app root."""
import argparse
import csv
import json
import os
import tempfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup
from integrations.oncology.reconcile import evaluate
from src.pipeline.flows.ingest import process_source
from src.pipeline.settings import load_sources
from src.pipeline.validate.checks import validate_alert
from src.scrapers.eligibility import (
    AffectedProduct, key, load_eligibility, publication_decision,
)
from src.scrapers.fdausa import FDAUSAScraper
from src.scrapers.healthcanada import HealthCanadaScraper
from src.scrapers.nafdac import NafDacScraper
from src.scrapers.oncology import OncologyMedicines


def read(path):
    return json.loads(path.read_text())


def write(path, items):
    if not items:
        return
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(items[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(items)


def catalog_counts(seer):
    matcher = load_eligibility()
    groups = defaultdict(list)
    for entry in matcher.entries.values():
        groups[entry.get("oncology_eligibility", {}).get("status", "unreviewed")].append(entry)
    eligible = groups["eligible"]
    eligible_ids = {entry["id"] for entry in eligible}
    ingredients = {ingredient for id in eligible_ids for ingredient in matcher.ingredients[id]}
    keys = {alias for alias, ids in matcher.aliases.items() if ids & eligible_ids}
    explicit = {
        key(alias) for row in eligible for alias in row.get("aliases", []) + row.get("verified_aliases", [])
    }
    stats = {
        "entries": len(matcher.entries),
        "stored_status": {status: len(rows) for status, rows in groups.items()},
        "eligible_with_evidence": sum(bool(x["oncology_eligibility"].get("evidence")) for x in eligible),
        "eligible_ingredient_labels": sorted(ingredients),
        "eligible_ingredient_groups": len({matcher.ingredients[id] for id in eligible_ids}),
        "eligible_explicit_aliases": len(explicit),
        "eligible_verified_aliases": sorted({alias for row in eligible for alias in row.get("verified_aliases", [])}),
        "eligible_match_keys": len(keys),
        "eligible_keys_shared_with_other_entries": sum(len(matcher.aliases[alias]) > 1 for alias in keys),
        "all_explicit_aliases": len({key(alias) for row in matcher.entries.values() for alias in row.get("aliases", []) + row.get("verified_aliases", [])}),
        "all_verified_aliases": len({key(alias) for row in matcher.entries.values() for alias in row.get("verified_aliases", [])}),
        "all_match_keys": len(matcher.aliases),
        "all_unique_ingredient_labels": len({part for value in matcher.ingredients.values() for part in value}),
        "unindexed_entries": len(matcher.entries) - len(matcher.ingredients),
        "unresolved_indexed": sum(row["id"] in matcher.ingredients for status in ("conditional", "unreviewed") for row in groups[status]),
        "seer_crosswalks": ["MabThera", "Jakavi", "Zoladex", "Mito-Medac"],
        "new_approval_probes": {name: sorted(matcher.identify(name)) for name in
                               ("tirabrutinib", "Velexbru", "bezuclastinib", "Ekitna", "giredestrant", "Wilserdly")},
    }
    if seer:
        for filename in ("seer-drugs", "seer-regimens"):
            with (seer / f"{filename}.download").open(encoding="utf-8-sig", newline="") as file:
                stats[filename] = sum(1 for _ in csv.DictReader(file))
    return stats


def replay_fda(rows, source):
    with patch.object(FDAUSAScraper, "_fetch_all_openfda", return_value=rows):
        return process_source(source)


def graded(source, inputs, drafts):
    by_key = defaultdict(list)
    for draft in drafts:
        product = draft.affected_product
        source_key = (product.source_key if product else None) if source == "FDA_US" else draft.source_url
        by_key[source_key].append(draft)
    results = []
    for id, url, label, truth, evidence, explanation in inputs:
        candidates = by_key[id]
        if source == "EMA_EU":
            candidates = [d for d in candidates if d.affected_product and d.affected_product.name == label]
        draft, = candidates or [None]
        if draft is not None:
            checked = validate_alert(draft)
            decision = publication_decision(checked.model_dump())
        else:
            decision = None
        results.append(dict(source=source, id=id, label=label, truth=truth,
                            decision=decision.status if decision else "missing",
                            decision_reason=decision.reason if decision else "No output draft",
                            source_url=url, indication_reference=evidence, note=explanation,
                            record_id=draft.record_id if draft else "",
                            batch_evidence=bool(draft and draft.affected_product and draft.affected_product.batches)))
    return results


def benchmarks(path, sources, out):
    old_fda = {"D-0285-2025", "D-0286-2025", "D-0248-2025"}
    all_fda = [r for f in sorted(path.glob("fda-2025-0[123].json")) for r in read(f)["results"]]
    rows = [r for r in all_fda if r["product_type"] == "Drugs" and r["recall_number"] not in old_fda]
    labels = {r["id"]: r for r in csv.DictReader((out / "truth-overrides.csv").open())}
    fda_inputs = []
    for r in rows:
        id = r["recall_number"]
        label = labels.get(id, {})
        url = "https://api.fda.gov/drug/enforcement.json?search=recall_number%3A%22" + id + "%22"
        fda_inputs.append((id, url, r["product_description"], label.get("truth", "excluded"),
                           label.get("reference", url), label.get("reason", "No direct anticancer use identified for this stated product.")))
    fda = graded("FDA_US", fda_inputs, replay_fda(rows, sources["FDA_US"]))
    ema_url = sources["EMA_EU"]["url"]
    ema_rows = [r for r in read(path / "ema-feed.json")["data"]
                if r["category"] == "Human" and r["first_published_date"].endswith("2025")]
    ema_inputs = []
    for r in ema_rows:
        url = r["dhpc_url"]
        for name in r["name_of_medicine"].split(" / "):
            label = labels.get((url + "|" + name), {})
            ema_inputs.append((url, url, name, label.get("truth", "excluded"),
                               label.get("reference", url), label.get("reason", "Outside direct anticancer treatment on official product identification.")))
    def offline_ema(**kwargs):
        from types import SimpleNamespace
        return SimpleNamespace(source_url=ema_url, body_path=None, collected_at="2026-12-09T00:00:00Z"), {"data": ema_rows}

    with patch.dict(os.environ, {"PIPELINE_START_DATE": "2025-01-01"}):
        with patch("src.pipeline.collectors.regulator_notices.collect_api", side_effect=offline_ema):
            ema = graded("EMA_EU", ema_inputs, process_source(sources["EMA_EU"]))
    write(out / "fda-benchmark.csv", fda)
    write(out / "ema-probe.csv", ema)
    return fda, ema


def mhra_benchmark(path, source, out):
    from types import SimpleNamespace

    captures = read(path / "mhra-capture-index.json")
    def offline_page(_source, url):
        raw = (path / captures[url]).read_bytes()
        capture = SimpleNamespace(source_url=url, body_path=None, collected_at="2026-12-09T00:00:00Z")
        return capture, BeautifulSoup(raw, "html.parser")

    with patch.dict(os.environ, {"PIPELINE_START_DATE": "2026-11-09"}):
        with patch("src.pipeline.collectors.regulator_notices._html_page", side_effect=offline_page):
            drafts = process_source(source)
    labels = {r["id"]: r for r in csv.DictReader((out / "truth-overrides.csv").open())}
    inputs = []
    for url in sorted({draft.source_url for draft in drafts}):
        label = labels.get(url, {})
        inputs.append((url, url, next(d.reason for d in drafts if d.source_url == url),
                       label.get("truth", "excluded"), label.get("reference", url),
                       label.get("reason", "Outside direct anticancer treatment on official product identification.")))
    results = graded("MHRA_UK", inputs, drafts)
    write(out / "mhra-benchmark.csv", results)
    return results


def mhra_targeted_probe(path):
    from src.pipeline.collectors.regulator_notices import _mhra_affected

    url = ("https://www.gov.uk/drug-device-alerts/class-2-medicines-recall-"
           "mercaptopurine-50mg-tablets-aspen-pharma-trading-limited-el-25-a-slash-23")
    html = BeautifulSoup((path / "mhra-mercaptopurine.html").read_bytes(), "html.parser")
    products = _mhra_affected(html, url)
    matching = [p for p in products if "mercaptopurine" in p.name.casefold()]
    product = matching[0] if len(matching) == 1 else None
    decision = publication_decision({
        "source_url": url, "product_name": "Mercaptopurine",
        "affected_product": product.model_dump() if product else None,
    })
    return dict(source="MHRA_UK", label="Mercaptopurine 50 mg tablets, lot P0010384",
                source_url=url, truth="eligible", decision=decision.status,
                decision_reason=decision.reason, captured_batches=product.batches if product else [])

def source_event(url):
    fields = parse_qs(urlsplit(url).query)
    return next(iter(fields.get("Event", [])), "")


def historic(path, sources, out, benchmarks):
    public = read(path / "public-snapshot.json")
    matcher = load_eligibility()
    legacy = OncologyMedicines.load(include_verified_aliases=False)
    fda = {}
    for file in path.glob("history-fda-*.json"):
        for row in read(file)["results"]:
            fda[row["recall_number"]] = row
    by_event = defaultdict(list)
    for row in fda.values():
        by_event[str(row["event_id"])].append(row)
    seen_ids = set()
    ambiguous_events = set()
    decisions = []
    discoveries = []
    candidates = []
    canada = HealthCanadaScraper(datetime(2020, 1, 1))
    nafdac = NafDacScraper(datetime(2020, 1, 1))
    for row in public:
        sid = row["source_id"]
        url = row["source_url"]
        id = row["record_id"]
        raw = row["more_info"] or ""
        html = path / f"history-{id}.html"
        names = []
        product = None
        why = "No unambiguous affected-product evidence could be recovered."
        if sid == "FDA_US":
            event = source_event(url)
            hits = [r for r in by_event[event] if raw.startswith(r["product_description"])]
            if len(hits) > 1:
                lot_hits = [r for r in hits if r.get("code_info") and r["code_info"] in raw]
                if len(lot_hits) == 1:
                    hits = lot_hits
            if len(hits) == 1:
                r, = hits
                product = AffectedProduct(name=r["product_description"][:6000], source_url=url,
                                          source_key=r["recall_number"],
                                          generic_names=(r.get("openfda") or {}).get("generic_name", []),
                                          batches=[r["code_info"]] if r.get("code_info") else [])
                seen_ids.add(product.source_key)
                why = "FDA exact product description with recall number."
            else:
                ambiguous_events.add(event)
        elif html.exists() and sid in {"HEALTH_CANADA", "NAFDAC_NG"}:
            parsed = BeautifulSoup(html.read_bytes(), "html.parser")
            if sid == "HEALTH_CANADA":
                with patch.object(canada, "scrape", return_value={"html": parsed}):
                    names = canada._affected_table(url)
            else:
                names = nafdac._affected_rows(parsed)
            label = key(row["product_name"] or "")
            matched = [(name, lots) for name, lots in names
                       if key(name) == label or ((match := legacy.match(name)) and key(match.label) == label)]
            if len(matched) == 1:
                name, lots = matched[0]
                product = AffectedProduct(name=name, source_url=url, batches=lots)
                why = "Official product details uniquely agree with published label."
            for name, lots in names:
                if product is not None and key(product.name) != key(name):
                    candidate = AffectedProduct(name=name, source_url=url, batches=lots)
                    if matcher.classify(candidate).status == "eligible":
                        candidates.append((sid, url, "", name, "Eligible sibling product missing from this notice's public row."))
        decision = publication_decision({**row, "affected_product": product.model_dump() if product else None})
        decisions.append(dict(id=id, source=sid, published_name=row["product_name"],
                              disposition=dict(eligible="valid", excluded="unrelated", conditional="uncertain")[decision.status],
                              source_url=url, source_product=product.name if product else "",
                              exact_recall_number=product.source_key if product else "",
                              reason=decision.reason, provenance=why))
    full = {r["recall_number"]: r for file in path.glob("fda-2025-0[123].json") for r in read(file)["results"]}
    full.update(fda)
    public_events = {source_event(row["source_url"]) for row in public if row["source_id"] == "FDA_US"}
    for draft in replay_fda(list(full.values()), sources["FDA_US"]):
        product = draft.affected_product
        decision = publication_decision(validate_alert(draft).model_dump())
        if decision.status == "eligible" and product.source_key not in seen_ids:
            event = source_event(draft.source_url)
            if event in ambiguous_events:
                note = "Potential sibling. A public row could not be joined to an exact product in this event."
            elif event in public_events:
                note = "Exact recall number absent in an already published event."
            else:
                note = "Event absent from the captured public API."
            candidates.append(("FDA_US", draft.source_url, product.source_key, product.name, note))
    public_ema = {(r["source_id"], r["source_url"]) for r in public}
    for r in benchmarks:
        if r["truth"] == "eligible" and (r["source"], r["source_url"]) not in public_ema:
            candidates.append((r["source"], r["source_url"], "", r["label"], f"Labelled direct-use notice absent; gate status {r['decision']}."))
    for source, url, number, name, note in sorted(set(candidates)):
        discoveries.append(dict(source=source, source_url=url, exact_recall_number=number, name=name, basis=note))
    assert len(public) == len(decisions)
    write(out / "published-reconciliation.csv", decisions)
    write(out / "potentially-missing.csv", discoveries)
    return decisions, discoveries


def score(rows):
    metrics = evaluate(rows)
    scored = len(rows) - metrics["unscored"]
    metrics.update(rows=len(rows), scored=scored, binary_accuracy=(metrics["tp"]+metrics["tn"])/scored,
                   exact_status_accuracy=sum(r["truth"] == r["decision"] for r in rows)/len(rows),
                   decisions=Counter(r["decision"] for r in rows),
                   held_scored_negatives=sum(r["truth"] == "excluded" and r["decision"] == "conditional" for r in rows))
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path)
    parser.add_argument("--seer", type=Path)
    args = parser.parse_args()
    out = Path(__file__).resolve().parent
    path = args.captures.resolve()
    with tempfile.TemporaryDirectory() as temporary:
        with patch.dict(os.environ, {"PIPELINE_RAW_DIR": temporary,
                                     "PIPELINE_SOURCES_FILE": "src/pipeline/sources.json",
                                     "PIPELINE_START_DATE": "2025-01-01"}):
            sources = {r["id"]: r for r in load_sources()}
            fda, ema = benchmarks(path, sources, out)
            mhra = mhra_benchmark(path, sources["MHRA_UK"], out)
            targeted = mhra_targeted_probe(path)
            public, discoveries = historic(path, sources, out, ema + mhra + [targeted])
    metrics = dict(catalog=catalog_counts(args.seer), fda=score(fda), ema=score(ema), mhra=score(mhra),
                   mhra_targeted=targeted,
                   public_by_source={source: Counter(row["disposition"] for row in public if row["source"] == source)
                                     for source in sorted({row["source"] for row in public})},
                   potentially_missing_by_source=Counter(r["source"] for r in discoveries))
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")


if __name__ == "__main__":
    main()
