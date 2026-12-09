# Reproduce the oncology pipeline audit

Run from the OncoSmart parent checkout. Both sibling application worktrees are read directly. The audit folder is `outputs/oncology-pipeline-audit`.

## Offline capture verification and replay

```bash
(cd outputs/oncology-pipeline-audit/reference && shasum -a 256 -c SHA256SUMS)

AUDIT=outputs/oncology-pipeline-audit
PY=oncology-medecine-report-dashboard/.venv/bin/python
"$PY" -B "$AUDIT/catalogue.py"
"$PY" -B "$AUDIT/experiment.py"
"$PY" -B "$AUDIT/replay_feeds.py"
```

The scripts use the repository’s installed Python dependencies and write only audit outputs. The experiment reads local SQLite with immutable read-only connection strings. Its collector calls have source responses substituted with captures. It does not run the ingest workflow or connect to Atlas.

- `catalogue-comparison.json` counts stored entries, key normalization, source overlaps and candidate gaps. `seer-review-candidates.csv` lists unmatched rows for human review. It contains comparison keys from the public CSV, so keep it local until distribution rights are confirmed.
- `verified-sample.csv` and `fda-holdout-labels.csv` are the inputs recording manual decisions. For FDA, the exact recall number maps to the public JSON. For other regulators, the URL is the evidence. Affected products in the development set are manually transcribed and separated by semicolons. The pipe delimiter introduces an explicit route qualifier where applicable.
- `experiment-results.csv` produces historical membership and proposed/current decisions. For FDA, historical matches use event plus the expected stored label because the public schema lacks a product recall number. The exact FDA product identity comes from the separate regulator record. This lookup may undercount rows stored under different labels and cannot prove live publication.
- `experiment-summary.json` separates the purposive development data from the FDA window. A held case is treated as unpublished. Cases without adjudicated truth are counted separately. In the separate reference-agreement candidate screen only, a candidate nomination counts as a positive outcome for comparison. It does not confer publication eligibility. The second labelled set is outside the alias tuning set. The larger FDA date-window feed also contains the compounded dexamethasone case from development, which is excluded from the labelled holdout subset. The 12 labelled holdout product rows themselves are disjoint from the 33 development cases.
- `collector-replays.json` is a separate coverage diagnostic and does not compute accuracy. The MHRA replay strips the pagination control to bound it to the downloaded first page. The Ghana replays use one captured page per term. The NAFDAC experiment uses real detail HTML and reconstructs the reviewed listing rows using the official date/type.
- `identity-checks.csv` exercises combination and international spellings without treating alias tests as additional regulatory notices.

The captured reference bytes and their original hash manifest are local research inputs. `download_public.py` can refresh the corresponding public inputs. Run it only in a copy of the audit folder if you want to retain these exact captures. Live references may change, and a refresh is not expected to pass the old checksum manifest. The NAFDAC listing did not download reliably through the network client even though the two detail pages and the browser listing were available. The full commercial ATC bundle was outside the download.

## Test environment used for this audit

The audit ran the existing pytest suite with plugins autoload disabled, the process environment cleared of credentials, temporary SQLite copies supplied as `V2_DATABASE` and `PIPELINE_DB`, and `EDM_TEST_MONGO_URI` pointed at a disposable loopback MongoDB. If the repository virtual environment lacks pytest, install the documented development/test extras in a disposable environment or use a compatible Python 3.12 pytest already installed locally. Never use a shared MongoDB connection for this suite because the product tests remove their isolated test database afterward.

For the frontend, run `npm run build -- --outDir /absolute/temporary/dist` from `frontend`. Both the backend test and frontend build outputs are in this folder.

## Verify the release path after implementation approval

Using a fresh staging database and fixture or approved source record, collect a direct-treatment recall, confirm raw evidence and the new product-level identity, review and approve it, query anonymous public search by brand and ingredient, open the regulator link, and repeat collection. Then apply a correction and withdrawal, checking ID and history throughout. Follow with one unsupported or unknown product to verify it remains unpublished and recoverable for reprocessing.
