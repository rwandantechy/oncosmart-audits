# Reproduce the post-implementation assessment

The application under test is the exact merge commit `0c8bdb0240a86bd639fef3f2a258d9b76d6c6673` in `rwandantechy/oncosmart-app`. The audit code runs against that checkout. Use an application clone and a separate audit clone. The captures contain public regulatory responses and the app's public alert listing. The archive has no private workspace records or database credentials. File sources, content hashes and unavailable fetches are recorded in [capture-manifest.json](capture-manifest.json).

From the application clone, with `AUDIT_DIR` set to the absolute directory containing this file, run the following.

```sh
git switch --detach 0c8bdb0240a86bd639fef3f2a258d9b76d6c6673
uv sync --frozen
captures=$(mktemp -d)
tar -xzf "$AUDIT_DIR/public-captures.tar.gz" -C "$captures"
env -u MONGODB_URI -u MONGODB_DATABASE PYTHONPATH=.:src \
  uv run --frozen python "$AUDIT_DIR/assess.py" "$captures"
```

The replay rewrites the CSV output and metrics beside the audit script. To include the original SEER row counts in the generated metrics, append `--seer /path/to/original/audit/reference` with both `seer-drugs.download` and `seer-regimens.download` present. These counts are also recorded in the [original audit catalogue comparison](../oncology-pipeline-audit/catalogue-comparison.json). No MongoDB or network connection is required for the offline replay after dependency installation.

The FDA sample excludes three exact recall numbers checked against the original and implementation-era FDA captures. Product truth overrides, including borderline cases, are in [truth-overrides.csv](truth-overrides.csv). Other products in the restricted windows were reviewed from their official descriptions as outside direct use. EMA's official 2025 feed was archived before this assessment, so those cases are reported as a separate probe. UK replay uses the saved listing and details. The targeted mercaptopurine probe uses the saved official detail page. For historical Canada and Nigeria, only unambiguous official product matches feed disposition. Some NAFDAC detail pages were unavailable and remain unresolved.

For a new live smoke check, run the public collection and validation functions without staging or approving anything.

```sh
env -u MONGODB_URI -u MONGODB_DATABASE PYTHONPATH=.:src \
  PIPELINE_START_DATE=2026-11-09 \
  uv run --frozen python "$AUDIT_DIR/source_probe.py"
```

The report contains the original capture's metrics. Live feeds, the public listing and network availability can change. The test log used a disposable loopback MongoDB and local SQLite data. For a full suite rerun, set `EDM_TEST_MONGO_URI` to a disposable **localhost** MongoDB, use a clean application checkout, and run the repository test suite in its development environment.
