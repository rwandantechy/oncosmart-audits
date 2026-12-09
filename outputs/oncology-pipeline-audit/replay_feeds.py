"""Current collectors on captured public responses, with network and storage replaced."""
from collections import Counter
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch
import json

from catalogue import ROOT, REF, REPO, BeautifulSoup, OncologyMedicines, read_json
from src.pipeline.collectors import regulator_notices as notices
from src.scrapers.fdausa import FDAUSAScraper
from src.scrapers.healthcanada import HealthCanadaScraper

def run():
    catalogue = OncologyMedicines.load()
    start = date(2020, 1, 1)
    definitions = {row["id"]: row for row in read_json(REPO / "src/pipeline/sources.json")}
    status = {}
    def capture(url):
        return SimpleNamespace(source_url=url, collected_at="2026-12-09T00:00:00+00:00",
                               body_path="research-fixture", meta={"total_pages": 1})

    def collect_html(source, url):
        file = "mhra.html" if source["id"] == "MHRA_UK" else "who.html"
        soup = BeautifulSoup((REF / file).read_bytes(), "html.parser")
        if source["id"] == "MHRA_UK":
            for control in soup.select(".govuk-pagination__next"):
                control.decompose()
        return capture(url), soup

    def collect_json(*, source_id, source_org, url, params=None):
        if source_id == "EMA_EU":
            data = read_json(REF / "ema.json")
        else:
            data = read_json(REF / ("ghana-alert.json" if params["search"] == "alert" else "ghana.json"))
        return capture(url), data

    def inspect(name, get):
        try:
            results = get()
            status[name] = {"result": "ok", "drafts": len(results),
                            "labels": dict(Counter(item.product_name for item in results)),
                            "distinct_ids": len({item.record_id for item in results})}
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            status[name] = {"result": "error", "type": type(error).__name__, "error": str(error)}

    with patch.object(notices, "_html_page", collect_html), patch.object(notices, "collect_api", collect_json):
        for key, reader in [("MHRA_UK", notices._mhra), ("WHO", notices._who),
                            ("EMA_EU", notices._ema), ("FDA_GH", notices._ghana)]:
            inspect(key, lambda: reader(definitions[key], start, catalogue))
    ca = HealthCanadaScraper(start_date=datetime(2020, 1, 1, tzinfo=timezone.utc))
    canada = read_json(REF / "canada.json")
    with patch.object(ca, "_fetch_feed", return_value=canada):
        inspect("HEALTH_CANADA", ca.standardize)
    fda = FDAUSAScraper(start_date=datetime(2026, 10, 1, tzinfo=timezone.utc))
    rows = [row for file in ("fda-holdout.json", "fda-window.json") for row in read_json(REF / file)["results"]]
    with patch.object(fda, "_fetch_all_openfda", return_value=rows):
        inspect("FDA_US", fda.standardize)
    status["limitations"] = {"FDA_US": "200 rows across two captured report-date windows",
                             "MHRA_UK": "first 50 rows only, pagination link stripped in fixture",
                             "FDA_GH": "one response page per query; no HTTP pagination headers replayed",
                             "WHO": "single full listing, cutoff 2020 based on displayed dates",
                             "HEALTH_CANADA": "captured full feed, cutoff 2020 based on Last updated",
                             "NAFDAC_NG": "see verified sample: live listing unavailable to downloader; two detail pages replayed"}
    (ROOT/"collector-replays.json").write_text(json.dumps(status, indent=2)+"\n")
    print(json.dumps(status, indent=2))

if __name__ == "__main__":
    run()
