"""Read-only catalogue comparison. Writes only audit outputs beside this script."""
from collections import Counter, defaultdict
from pathlib import Path
import csv
import hashlib
import json
import re
import sys
from urllib.parse import urljoin

ROOT = Path(__file__).resolve().parent
REF = ROOT / "reference"
REPO = ROOT.parents[1] / "oncology-medecine-report-dashboard"
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "src"))
from bs4 import BeautifulSoup
from src.scrapers.oncology import BRAND_LABEL, MIXED_CASE_REGIMENS, OncologyMedicines, _ingredients, _inn
from src.scrapers.utils import normalize_drug_name

def read_json(path):
    return json.loads(path.read_text())

def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))

def counts(rows, key):
    return dict(Counter(row[key] for row in rows).most_common())

def save_rows(path, rows):
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

def nci_links(path, selector):
    soup = BeautifulSoup(path.read_bytes(), "html.parser")
    for a in soup.select(selector):
        href = a["href"]
        if "/about-cancer/treatment/drugs/" in href:
            yield a.get_text(" ", strip=True), urljoin("https://www.cancer.gov", href)

def audit_catalogue():
    source_file = REPO / "src/data/nci_oncology_drugs_catalog.json"
    api_file = REPO / "apps/api/data/nci_oncology_drugs_catalog.json"
    entries = read_json(source_file)
    drugs = OncologyMedicines(entries)
    ids = Counter(row["id"] for row in entries)
    origins = defaultdict(set)
    owners = defaultdict(set)
    brands = set()
    declared = set()
    combos = set()
    skipped = []
    all_labels = []
    for entry in entries:
        for label in [entry["name"], *entry.get("aliases", [])]:
            all_labels.append(label)
            if label.isupper() or label in MIXED_CASE_REGIMENS:
                skipped.append(label)
                continue
            brand = BRAND_LABEL.fullmatch(label)
            ingredient_text = brand[2] if brand else label
            ingredients = frozenset(_inn(part) for part in _ingredients(ingredient_text))
            key = normalize_drug_name(brand[1] if brand else label)
            declared.add(key)
            origins[key].add(tuple(sorted(ingredients)))
            owners[key].add(entry["id"])
            if brand:
                brands.add(key)
            if len(ingredients) > 1:
                combos.add(tuple(sorted(ingredients)))

    seer = read_csv(REF / "seer-drugs.download")
    regimens = read_csv(REF / "seer-regimens.download")
    seer_map = defaultdict(set)
    for row in seer:
        for alias in [row["Name"], *row["Alternate Name"].split(";")]:
            if key := normalize_drug_name(alias):
                seer_map[key].add(row["Name"])
    groups = {"Chemotherapy", "Biologic therapy (BRM, immunotherapy)", "Hormones and hormonal mechanisms"}
    candidate_rows = []
    for row in seer:
        if row["Category"] not in groups or row["Do not code"] != "NO":
            continue
        key = normalize_drug_name(row["Name"])
        if key and key not in drugs.aliases and _inn(key) not in drugs.ingredients:
            candidate_rows.append({
                "seer_name": row["Name"], "category": row["Category"],
                "site": row["Primary Site"], "alternate_name_count": len([a for a in row["Alternate Name"].split(";") if a]),
                "has_catalogue_alias": any(normalize_drug_name(alias) in drugs.aliases for alias in row["Alternate Name"].split(";")),
                "status": "candidate only; check marketed identity and indication",
            })
    save_rows(ROOT / "seer-review-candidates.csv", candidate_rows)
    atc = {}
    for path in sorted(REF.glob("atc-*.html")):
        soup = BeautifulSoup(path.read_bytes(), "html.parser")
        for tr in soup.select("tr"):
            cells = [td.get_text(" ", strip=True) for td in tr.find_all("td", recursive=False)]
            if len(cells) == 6 and re.fullmatch(r"L0[12][A-Z]{2}[0-9]{2}", cells[0]):
                atc[cells[0]] = cells[1]
    atc_unmatched = [code for code, name in atc.items() if normalize_drug_name(name) not in drugs.aliases and _inn(normalize_drug_name(name)) not in drugs.ingredients]
    type_pages = sorted(REF.glob("nci-type-*.html"))
    cancer_links = {link for path in type_pages for link in nci_links(path, "div.usa-prose ul a[href]")}
    az_links = set(nci_links(REF / "nci-a-z.html", "div.usa-prose ul.usa-list--unstyled a[href]"))
    def identities(links):
        return {url.rstrip("/").split("/")[-1].lower() for _, url in links}
    report = {
        "catalogue_entries": len(entries), "catalogue_sha256": hashlib.sha256(source_file.read_bytes()).hexdigest(),
        "catalogues_identical": source_file.read_bytes() == api_file.read_bytes(),
        "unique_record_ids": len(ids), "duplicate_record_ids": sorted(key for key, count in ids.items() if count > 1),
        "declared_label_occurrences": len(all_labels), "duplicate_normalized_label_occurrences": len(all_labels) - len({normalize_drug_name(a) for a in all_labels}),
        "skipped_all_caps_or_regimen_label_occurrences": len(skipped),
        "distinct_parenthetical_brand_keys": len(brands),
        "matcher_alias_keys": len(drugs.aliases), "matcher_unique_ingredient_keys": len(drugs.ingredients),
        "legacy_tokens": len(read_json(REPO / "src/data/nci_oncology_drugs.json")),
        "multi_ingredient_tuples": len(combos),
        "alias_multiple_declared_ingredient_signatures": {key: sorted(values) for key, values in origins.items() if len(values) > 1},
        "keys_with_multiple_source_records": {key: sorted(values) for key, values in owners.items() if len(values) > 1},
        "short_aliases_in_matcher": sorted(k for k in drugs.aliases if len(k) <= 4),
        "seer_drug_rows": len(seer), "seer_regimen_rows": len(regimens),
        "seer_regimens_without_drug_names": sum(not row["Drugs"] for row in regimens),
        "seer_categories": counts(seer, "Category"), "seer_coding_flags": counts(seer, "Do not code"),
        "seer_alias_keys_with_multiple_record_names": sum(len(names) > 1 for names in seer_map.values()),
        "seer_outer_candidate_rows": len(candidate_rows),
        "seer_outer_candidates_with_current_alias": sum(row["has_catalogue_alias"] for row in candidate_rows),
        "atc_l01_l02_codes": len(atc), "atc_l01_l02_distinct_normalized_names": len({normalize_drug_name(x) for x in atc.values()}),
        "atc_unmatched_codes": len(atc_unmatched),
        "nci_downloaded_type_pages": len(type_pages), "nci_cancer_type_distinct_label_url_pairs": len(cancer_links),
        "nci_cancer_type_distinct_url_slugs": len(identities(cancer_links)),
        "nci_cancer_type_slugs_not_in_local": sorted(identities(cancer_links) - set(ids)),
        "nci_current_az_distinct_label_url_pairs": len(az_links),
        "nci_current_az_distinct_url_slugs": len(identities(az_links)),
        "nci_current_az_slugs_not_in_local": sorted(identities(az_links) - set(ids)),
    }
    (ROOT / "catalogue-comparison.json").write_text(json.dumps(report, indent=2) + "\n")
    return report

if __name__ == "__main__":
    print(json.dumps(audit_catalogue(), indent=2))
