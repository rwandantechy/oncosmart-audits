"""Fetch public reference pages and a bounded source fixture set."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode, urljoin
import hashlib
import json
import re
import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent / "reference"
FDA = "https://api.fda.gov/drug/enforcement.json?"
urls = {
    "nci-a-z.html": "https://www.cancer.gov/about-cancer/treatment/drugs/cancer-drugs",
    "canada.json": "https://recalls-rappels.canada.ca/sites/default/files/opendata-donneesouvertes/HCRSAMOpenData.json",
    "who.html": "https://www.who.int/teams/regulation-prequalification/incidents-and-SF/full-list-of-who-medical-product-alerts",
    "ema.json": "https://www.ema.europa.eu/en/documents/report/dhpc-output-json-report_en.json",
    "mhra.html": "https://www.gov.uk/drug-device-alerts?alert_type%5B%5D=medicines-recall-notification&alert_type%5B%5D=national-patient-safety",
    "ghana.json": "https://fdaghana.gov.gh/wp-json/wp/v2/media?search=recall&mime_type=application%2Fpdf&per_page=100&_fields=date_gmt,title,source_url",
    "nafdac.html": "https://nafdac.gov.ng/category/recalls-and-alerts/",
    "fda-case.json": FDA + urlencode({"search": 'recall_number:"D-0194-2027"', "limit": 10}),
    "fda-window.json": FDA + urlencode({"search": "report_date:[20261112 TO 20261208] AND product_type:Drugs", "limit": 1000}),
    "fda-events.json": FDA + urlencode({"search": "event_id:(89450 OR 98239 OR 98503 OR 98181 OR 97110 OR 96306 OR 95420 OR 98113 OR 96325 OR 86219 OR 99617 OR 98233)", "limit": 1000}),
}
for group in ("L01A","L01B","L01C","L01D","L01E","L01F","L01X","L02A","L02B"):
    urls[f"atc-{group.lower()}.html"] = f"https://atcddd.fhi.no/atc_ddd_index/?code={group}&showdescription=no"
def download(item):
    name, url = item
    try:
        response = requests.get(url, timeout=25)
        result = {"url": url, "status": response.status_code, "final_url": response.url}
        if response.ok:
            (ROOT/name).write_bytes(response.content)
            result["sha256"] = hashlib.sha256(response.content).hexdigest()
            result["bytes"] = len(response.content)
        return name, result
    except requests.RequestException as error:
        return name, {"url": url, "error": str(error)}
def batch(items):
    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(pool.map(download, items.items()))
if __name__ == "__main__":
    additional = json.loads((ROOT / "additional-inputs.json").read_text())
    additional_results = batch(additional)
    results = batch(urls)
    subgroups = {}
    for name in urls:
        if name.startswith("atc-") and (ROOT/name).exists():
            page = (ROOT/name).read_text(encoding="latin-1")
            for code in set(re.findall(r'code=(L0[12][A-Z][A-Z])(?:&|")', page)):
                subgroups[f"atc-{code.lower()}.html"] = f"https://atcddd.fhi.no/atc_ddd_index/?code={code}&showdescription=no"
    soup = BeautifulSoup((ROOT/"nci-by-cancer.html").read_bytes(), "html.parser")
    pages = {}
    for a in soup.select("main a[href]"):
        ref = a["href"]
        if re.fullmatch(r"/about-cancer/treatment/drugs/[^/]+", ref) and a.get_text(strip=True).lower().startswith("drugs approved"):
            pages["nci-type-" + ref.split("/")[-1] + ".html"] = urljoin("https://www.cancer.gov", ref)
    results.update(batch({**subgroups, **pages}))
    (ROOT/"download-manifest.json").write_text(json.dumps(results, indent=2) + "\n")
    (ROOT/"additional-download-results.json").write_text(json.dumps(additional_results, indent=2) + "\n")
    all_results = {**results, **additional_results}
    print(len(all_results), "requests,", sum("sha256" in row for row in all_results.values()), "successful")
