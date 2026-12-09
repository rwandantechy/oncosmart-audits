"""Live source coverage check. Makes public requests and never stages a draft."""
import json
import os
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from src.pipeline.flows.ingest import process_source
from src.pipeline.settings import load_sources
from src.pipeline.validate.checks import validate_alert
from src.scrapers.eligibility import publication_decision


def run(source):
    try:
        drafts = process_source(source)
        decisions = Counter(publication_decision(validate_alert(d).model_dump()).status for d in drafts)
        return {
            "source": source["id"],
            "drafts": len(drafts),
            "with_evidence": sum(d.affected_product is not None for d in drafts),
            "with_batches": sum(bool(d.affected_product and d.affected_product.batches) for d in drafts),
            "decisions": decisions,
        }
    except Exception as error:
        return {"source": source["id"], "error": f"{type(error).__name__}: {error}"}


if __name__ == "__main__":
    os.environ.setdefault("PIPELINE_START_DATE", "2026-11-09")
    os.environ["PIPELINE_SOURCES_FILE"] = "src/pipeline/sources.json"
    with tempfile.TemporaryDirectory() as scratch:
        os.environ["PIPELINE_RAW_DIR"] = scratch
        with ThreadPoolExecutor(max_workers=7) as pool:
            print(json.dumps(list(pool.map(run, load_sources())), indent=2))
