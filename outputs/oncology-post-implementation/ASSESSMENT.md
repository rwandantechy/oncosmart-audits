# EveryDoseMatters oncology pipeline post-implementation assessment

9 December 2026 · merged application main [0c8bdb0](https://github.com/rwandantechy/oncosmart-app/commit/0c8bdb0240a86bd639fef3f2a258d9b76d6c6673) · implementation PR #1

The system is a conservative publication gate with a partially verified catalogue. General matching worked on fresh notices, but unfamiliar products frequently became review work. The main readiness gaps are catalogue maintenance, extracting evidence consistently across regulators, and resolving existing public history. This assessment used public GET requests and isolated replays with merged code. No application files, deployment, or production records were changed.

## 1. Medicine catalogue

| Measure | Observed |
| --- | ---: |
| Catalogue entries | 415 |
| Eligible product/presentation entries with at least one evidence URL | 99 |
| Unique normalized ingredient labels across eligible entries | 97 |
| Explicit normalized aliases on eligible entries, including added verified aliases | 114 |
| Explicitly verified aliases on eligible entries | 14 |
| Runtime match keys associated with eligible entries | 348 |
| Eligible match keys shared by multiple catalogue entries | 8 |
| All explicit normalized aliases / runtime match keys | 392 / 1,262 |
| Excluded entries | 28 |
| Explicitly conditional / no eligibility annotation | 13 / 275 |
| Unresolved total / unresolved indexed by runtime | 288 / 233 |

Ingredients are exactly the matcher’s normalized component labels. This measures catalogue contents, with no independent re-verification of all 99 indications or chemical normalization beyond the application representation. The 55 unindexed rows are skipped uppercase or named regimen entries. Explicit aliases count stored strings after normalization. Runtime keys also include canonical labels, derived generic names, and brand parts. The two bundled catalogue copies are byte-identical. [Measured catalogue details](metrics.json) · [Runtime catalogue index](https://github.com/rwandantechy/oncosmart-app/blob/0c8bdb0/src/scrapers/eligibility.py#L87-L120).

The downloaded SEER*Rx export contains 1,808 drug rows and 458 regimen rows. Four named alias crosswalks were checked against the drug export: MabThera, Jakavi, Zoladex, and Mito-Medac. Three have explicit SEER URL metadata in their eligibility evidence. Mito-Medac is checked in the builder and its product evidence points to the regulatory label. Zero SEER regimen rows were imported and the builder does not assign eligibility from SEER flags. The six catalogue additions over the pre-implementation 409-entry baseline came from curated references. [SEER purpose](https://seer.cancer.gov/tools/seerrx/) · [Crosswalk and eligibility builder](https://github.com/rwandantechy/oncosmart-app/blob/0c8bdb0/integrations/oncology/seed_eligibility.py).

## 2. General rules and curated evidence

The matcher first looks at the affected product, including structured generic names when supplied. It tries whole names plus deterministic forms with dose, suffix, and dosage form removed. It checks conflicting identities, known route or name restrictions, and the catalogue status. For the same catalogue and evidence the result is repeatable. A new lot or notice for an eligible identity needs no new clinical classification. The FDA Nelarabine results and EMA manufacturer-suffixed Lenalidomide Mylan show generalization to different notices and product strings.

The catalogue determines clinical scope. Unknown names, conflicting structured generics, absent product evidence and many ordinary negatives become conditional. Eligibility is still assigned through manually curated rules, including a short list of restrictions for known non-oncology presentations. Established direct uses can remain unresolved, as with ribociclib. Ingredient-based approval can still be too broad for a dual-use medicine whose excluded presentation is undocumented in the rules. A combination works best when it has an explicit catalogue identity or a compatible structured name. The implementation does not infer a product authorization from its therapeutic class. [Product match and restrictions](https://github.com/rwandantechy/oncosmart-app/blob/0c8bdb0/src/scrapers/eligibility.py#L73-L202).

The server recomputes the decision before Mongo approval and local SQLite approval. The gate requires matching source hosts and an agreeing display identity, but source-host agreement alone does not prove that the cited notice actually names the product. Evidence verification is still an administrative responsibility. The gate also does not retroactively reclassify the public snapshot. [Mongo approval and overlay](https://github.com/rwandantechy/oncosmart-app/blob/0c8bdb0/apps/api/services/publication.py#L88-L121) · [SQLite route and approval](https://github.com/rwandantechy/oncosmart-app/blob/0c8bdb0/src/pipeline/review/service.py).

## 3. Automatic reference updates

The Drug Database workflow runs January 1 and July 1 and accepts manual dispatch. It refreshes names and aliases available on NCI A–Z, preserves prior IDs and eligibility metadata, and copies the updated files. A new NCI entry defaults to unresolved. It does not run the SEER builder, discover brands from regulatory product registers, or promote new medicines to eligible. Retired or delisted entries are preserved and need periodic evidence review.

As a freshness check, neither the ingredient nor brand for three recent FDA announcements was recognized: tirabrutinib/Velexbru, bezuclastinib/Ekitna, and giredestrant/Wilserdly. These probes test catalogue coverage and are separate from the recall benchmark. The refresh also runs Atlas sync before copying the new bundle, which can synchronize older API-side data when that path takes precedence. It reads the database name from a GitHub secret, while collection reads a repository variable. Use one consistent configuration and verify the running catalogue version after a refresh. [NCI refresh code](https://github.com/rwandantechy/oncosmart-app/blob/0c8bdb0/src/scrapers/base.py#L142-L207) · [Scheduled refresh](https://github.com/rwandantechy/oncosmart-app/blob/0c8bdb0/.github/workflows/drug_database.yaml) · [FDA oncology approval notifications](https://www.fda.gov/drugs/cancer-approvals/oncology-cancerhematologic-malignancies-approval-notifications).

## 4. Independent validation

The fresh FDA set took every openFDA drug enforcement record with a reporting date from January through March 2025. The capture contained 137 rows. Three exact recall numbers overlapped with the original audit or first implementation validation captures and were excluded. Four of the remaining 134 were unresolved at reference review: three levothyroxine products and one bulk chlorambucil record without finished product details. Both verified positive rows were separate recall numbers in the same Nelarabine event. The source data was supplied at the network boundary. The merged FDA collector, validator and publication decision ran unchanged. Reference labels are audit assessments, with the positive and ambiguous evidence recorded explicitly. The mostly negative set and two related positive rows limit the strength of its accuracy estimate. [FDA endpoint](https://open.fda.gov/apis/drug/enforcement/) · [Nelarabine prescribing information](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=651bf4d2-75b0-4a60-8014-7006ffe61084) · [FDA row results](fda-benchmark.csv).

The EMA 2025 human DHPC subset used 18 notices and 19 product rows. Its records were present in the original archived feed, but the three positive notices checked here were outside the original labelled examples. Treat it as a supplemental product-level probe. The MHRA November–December window used actual captured listing and detail pages. Bexarotene was in the original audit, so the MHRA window is a regression and coverage probe, separate from the independent FDA result. An additional targeted replay on the previously unscored May 2025 mercaptopurine recall used its official detail page. It reproduced the extraction failure and lost lot P0010384. This targeted positive was held and is reported separately from the window metrics. [Mercaptopurine notice](https://www.gov.uk/drug-device-alerts/class-2-medicines-recall-mercaptopurine-50mg-tablets-aspen-pharma-trading-limited-el-25-a-slash-23) · [NCI mercaptopurine indication](https://www.cancer.gov/about-cancer/treatment/drugs/mercaptopurine).

| Sample | Scored | TP | FP | FN | TN | Binary gate accuracy | Negatives held for review |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Fresh FDA Jan–Mar 2025 | 130 | 2 | 0 | 0 | 128 | 100% | 125 |
| EMA 2025 supplementary probe | 19 | 2 | 0 | 1 | 16 | 94.7% | 15 |
| MHRA last-30-day coverage probe | 7 | 0 | 0 | 1 | 6 | 85.7% | 6 |

A held direct-treatment product counts as a miss. A held negative is correctly prevented from publication for binary scoring and still adds reviewer work. Only 9 of the 134 FDA rows matched the three-way reference status exactly, including four ambiguous rows. This is the clearest distinction between filtering publication and actually identifying unrelated material. Observed false positives were zero in these sets. The samples establish no population-wide rate and did not have second-review adjudication. [EMA results](ema-probe.csv) · [MHRA results](mhra-benchmark.csv) · [Metrics](metrics.json).

Two different failure modes were verified. EMA supplied Kisqali and ribociclib together. The catalogue recognized them and held the notice because ribociclib lacked an eligibility annotation. MHRA provided the bexarotene name and batch 5GJ0551 under the Medicine Details and Affected Lot Batch Numbers headings. The captured GOV.UK markup uses `gem-c-govspeak`. The collector searches for `.govspeak h3`, so the draft had no affected-product evidence. The Prostap PD DCS 1.88 mg notice was also held. The exact preparation is for central precocious puberty. It is a useful test against assigning a direct-treatment indication to every product sharing leuprorelin. [Kisqali notice](https://www.ema.europa.eu/en/medicines/dhpc/kisqali) · [Bexarotene notice](https://www.gov.uk/drug-device-alerts/class-3-medicines-recall-mercury-pharmaceuticals-limited-bexarotene-75-mg-soft-capsules-el-26-a-slash-51) · [Bexarotene SmPC](https://www.medicines.org.uk/emc/product/15532/smpc) · [Prostap SmPC](https://www.medicines.org.uk/emc/product/15819/smpc).

## 5. Published history

Captured all four pages of the public API, checked 192 unique IDs against the advertised total, then used original source product fields when an unambiguous link could be recovered. FDA recovery used the 114 public event IDs and the stored description and lot text to match all 141 public FDA rows to exact recall numbers. Canada and NAFDAC required a clearly matching affected-product section parsed from official HTML. The audit carried one archived NAFDAC page forward after live detail requests failed. Legacy display text alone never establishes eligibility.

| Public source | Records | Valid under current gate | Outside direct-use scope | Uncertain |
| --- | ---: | ---: | ---: | ---: |
| FDA US | 141 | 68 | 20 | 53 |
| Health Canada | 38 | 6 | 1 | 31 |
| NAFDAC Nigeria | 13 | 1 | 0 | 12 |
| **Total** | **192** | **75** | **21** | **96** |

The uncertain category includes 39 rows with no matched source product, plus rows with recovered evidence that did not satisfy catalogue or identity rules. The supported exclusions include propranolol, supportive-care agents, intravitreal bevacizumab and unrelated prep pads. These are proposed dispositions and the public API still served them at capture. There were no public rows from the other four configured sources in this capture. That does not establish whether those sources have drafts pending. [Public API](https://oncosmart-app.vercel.app/api/alerts) · [Full published reconciliation](published-reconciliation.csv).

The bounded match found **23 potentially missing product records**: 17 FDA exact recall numbers within already published events, three EMA notices, two UK notices, and one NAFDAC sibling product. For example, FDA event 96291 includes D-0255-2025 and D-0256-2025. The latter matches the one published row. The mixed NAFDAC Avastin/Tecentriq notice has a public Avastin row and source evidence for a distinct Tecentriq lot. Treat the list as candidates for individual review. Source coverage, overlap and correct batch associations still need editorial confirmation. [Potentially missing rows](potentially-missing.csv) · [NAFDAC notice](https://nafdac.gov.ng/public-alert-no-015-2026-alert-on-confirmed-counterfeit-of-avastin-400mg-16ml-and-tecentriq-1200mg-20ml-in-nigeria/).

## 6. Seven-source coverage

All seven enabled sources enter the same validator and gate through the scheduled ingest flow. Mongo stages eligible and conditional drafts for manual approval and skips exclusions. The SQLite route performs a separate validation before local publication. The live smoke check ran only the collection and classification functions, with Mongo credentials removed. A source returning zero drafts was not counted as successful end-to-end coverage.

| Source | Drafts / evidence / batches since Nov 9 | Gaps |
| --- | --- | --- |
| FDA US | 77 / 77 / 77 | OpenFDA enforcement reports only. FDA separate safety communications and biologics feeds are outside the adapter. Exact name parsing and label conflict holds still need monitoring. |
| Health Canada | 16 / 16 / 0 | Detail fetching is conditional on an older match or split name. Tables need exact Product Name header, but some actual notices use Brand Name, Product, or text-only affected sections. The configured recall filter is narrower than all advisories. |
| Ghana FDA | 0 / 0 / 0 | WordPress PDF search by alert/recall and attachment title. Main-text product identities, multi-product PDFs, batch tables, scans and other publishing routes can be missed. |
| NAFDAC Nigeria | 0 / 0 / 0 | One configured listing page and strict drug-category selection. Live direct detail fetches returned HTTP 406 and another client timed out. An empty run does not establish feed freshness. Archived evidence reproduced the mixed-product path. |
| MHRA UK | 7 / 1 / 0 | Package detail selector fails on captured GOV.UK notice pages. The safety route uses the cancer filter and parses names before a colon, with no product or batch extraction from detail pages on that route. |
| EMA EU | 1 / 1 / 0 | DHPC feed only. Split brands lose shared active-substance fields because reliable pairing is unavailable. Pack/lot data in PDF communications are omitted. |
| WHO | 0 / 0 / 0 | Listing titles only, with narrow falsified/substandard patterns. Detail text, attachments and affected batches remain unparsed. |

The test suite passed **167 tests**, with **2 expected NAFDAC failures**, against the merged revision using a disposable localhost MongoDB. Smoke observations are counts, while the test suite exercises stored drafts and the API publication gate. Neither proves all seven production paths work over time. [Smoke output](source-smoke.json) · [Test log](tests.txt) · [Source registry](https://github.com/rwandantechy/oncosmart-app/blob/0c8bdb0/src/pipeline/sources.json) · [Common ingest flow](https://github.com/rwandantechy/oncosmart-app/blob/0c8bdb0/src/pipeline/flows/ingest.py#L84-L140).

## 7. Readiness and order of work

1. **Fix observed collection defects first.** Cover live MHRA markup and independently verify captured product and lot pairs. Add fresh fixtures for Health Canada’s alternate sections. Track zero-output and evidence-loss alerts for each source, plus last successful collection and pagination coverage. Ensure an outage can be replayed beyond the default lookback.
2. **Maintain a reviewed eligibility queue.** Keep the existing catalogue and assign ownership. Schedule candidate lists from FDA approvals, EMA and national product registers and SEER aliases. Have designated reviewers verify current product/route/indication evidence before allowing publication. Start with ribociclib, recent approvals, and dual-use presentations. Version and review evidence and withdrawals, and test distinct aliases and ambiguous combinations.
3. **Make evidence traceable and reviews manageable.** Retain raw regulatory evidence across runs, show source identity and lot in the existing review drawer and allow evidence correction there. Put ordinary unknown negatives in a searchable triage channel and monitor review load. Require the product decision to reference the actual notice and preserve provenance through correction.
4. **Run a controlled historical correction review.** Prioritize the 21 outside-scope rows and the 23 missing candidates. Resolve legacy multi-product and batch mappings before correction or withdrawal. Run prospective checks on multiple regulators with blinded second-review labels and publish separate precision, recall, and hold rates.

These are incremental changes to the existing workflow. A practical readiness checkpoint is a successful scheduled replay for each source, a reproducible recovery run after source failure, confirmed catalogue update ownership, and reviewed treatment of high-priority historical discrepancies. Estimated effort remains roughly **10–17 engineering days** for targeted fixes and operating checks, plus time for clinical and regulatory review. The estimate assumes the existing architecture and access to the relevant regulator feeds.
