# Authoritative LGD district registry

## Source discovery (checked 6 December 2026)

Publisher: Ministry of Panchayati Raj, Government of India. The official
[LGD home page](https://lgdirectory.gov.in/) described LGD as the authoritative
directory and displayed **790 districts** and “Data last updated on 06 Dec
2026, 12:00 PM”. That is a portal-reported count/update time, not an imported
registry count.

| Resource | URL | Finding |
| --- | --- | --- |
| Official LGD district listing | <https://lgdirectory.gov.in/globalviewdistrictforcitizen.do> | The listing prompts for a CAPTCHA before state selection. Use the site manually; this application does not solve or bypass it. |
| Ministry LGD overview | <https://panchayat.gov.in/lgd/> | Confirms LGD is maintained under the Ministry of Panchayati Raj and assigns location codes. |
| data.gov.in LGD catalog | <https://data.gov.in/catalog/local-government-directory-lgd> | Request returned HTTP 403 from the available retrieval environment. |
| Pack-referenced district resource | <https://data.gov.in/resource/local-government-directory-lgd-districts> | Request returned HTTP 403 from the available retrieval environment. A usable machine-readable export/API was not established. |

During the source check, no district export could be retrieved through the
CAPTCHA-protected listing. The workbook subsequently supplied by the user was
validated locally; the portal's 790 figure is not used as a substitute for
workbook row validation.

## Workbook snapshot and import result

The preserved source workbook is
`raw/LGD - Local Government Directory, Government of IndiaUX4G Accessibility Tool.xlsx`.
It was received as a user-provided attachment, not independently downloaded by
the application. Its SHA-256 is
`214ff0ac1da3409ad769acbdd7f3a1b1de5be7512e8154cc580f8341a5c5e771`.
The single worksheet was safely converted to
`raw/india_lgd_districts_source.csv` without changing the original workbook or
dropping its 15 source columns. The UTF-8 CSV SHA-256 is
`042fd48a53adc9b8ad062a4af21d34bea2e3b1314218319381967ab03adbc0b1`.

The dry run found **790 rows**, **790 unique district LGD codes**, no missing
English names, no invalid or missing parent State codes, and all 36 State/UT
codes represented. All rows passed validation and were promoted to
`normalized/india_lgd_districts_current.csv`. The workbook does not supply
administrative status or effective dates; those fields remain empty. It has 35
missing local-name cells and 17 missing short-name cells; supplied values are
preserved verbatim.

The import recorded `retrieved_at=2026-12-06T14:08:42.295+05:30`, the time the
attachment was received for this task. `source_updated_at=2026-12-06T12:00:00+05:30`
comes from the LGD home page's displayed update time, not from a timestamp
embedded in the workbook. The source URL is the official
[LGD district listing](https://lgdirectory.gov.in/globalviewdistrictforcitizen.do).

Candidate results use the exact State LGD code and a unique exact district
label match. Only a terminal “District” descriptor is removed before matching;
no fuzzy matching is performed. The district LGD code is taken directly from
the validated registry:

| Candidate | State code | District code | Result |
| --- | ---: | ---: | --- |
| Nuh | 6 | 604 | Resolved |
| Dharwad | 29 | 536 | Resolved |
| Udham Singh Nagar | 5 | 56 | Resolved |
| Ranga Reddy | 36 | 518 | Resolved |
| Mahabubnagar | 36 | 512 | Resolved |
| Kancheepuram | 33 | 574 | Resolved |
| Gautam Buddha Nagar | 9 | 144 | Resolved |
| YSR District | 28 | — | Unresolved; no exact label match |
| Tiruvallur District | 33 | — | Unresolved; no exact label match |

This resolves district identities only. It creates no supplier, site, port,
logistics, BOM, or risk-propagation relationships.

## Manual download and import workflow

1. Open the official LGD district listing in a browser. Complete its CAPTCHA
   yourself and use only a download/export option offered by the site. If the
   portal does not offer an export, request an authorized file from the
   Ministry/LGD data owner; do not scrape the protected listing.
2. Save the original workbook or CSV unchanged under `raw/`, retaining its
   original filename.
3. If the source is XLSX, convert its one worksheet locally using the
   standard-library OOXML parser. The parser rejects multiple/hidden sheets,
   formulas, malformed headers, unsafe or oversized archives, and refuses to
   overwrite a converted CSV:

   ```json
   {
     "lgd_district_code": "District LGD Code",
     "district_name": "District Name (In English)",
     "district_name_local": "District Name (In Local language)",
     "district_short_name": "Short Name of District",
     "state_lgd_code": "State Code",
     "state_name": "State Name",
     "administrative_status": "",
     "effective_from": "",
     "effective_to": "",
     "source_record_id": "District LGD Code"
   }
   ```

   The exact workbook mapping is also stored in
   `column-map.lgd-workbook.json`. The source's `(State)`/`(UT)` display suffix
   is removed for label validation only; the numeric State LGD code remains the
   canonical parent identity. The normalized `state_name` is the canonical
   label from `states_uts.csv`; the unmodified source label remains in the raw
   CSV.
4. Run a dry run first. `retrieved_at` must represent when the source file was
   actually received or downloaded; do not present attachment receipt as a
   direct application download. Supply `source_updated_at` only when the
   official export or its source page provides that timestamp.

   ```powershell
   py -3.13 -m src.regional_intelligence.lgd_district_registry `
     --source-file data/india_geography/lgd/raw/india_lgd_districts_source.csv `
     --column-map data/india_geography/lgd/column-map.lgd-workbook.json `
     --source-url https://lgdirectory.gov.in/globalviewdistrictforcitizen.do `
     --retrieved-at 2026-12-06T14:08:42.295+05:30 `
     --source-updated-at 2026-12-06T12:00:00+05:30 `
     --expected-row-count 790 `
     --source-workbook-name "LGD - Local Government Directory, Government of IndiaUX4G Accessibility Tool.xlsx" `
     --source-workbook-sha256 214ff0ac1da3409ad769acbdd7f3a1b1de5be7512e8154cc580f8341a5c5e771 `
     --scope current
   ```

5. Review the JSON report, errors, historical rows, code/name changes, and
   source hashes. Only after a clean report, repeat with `--promote`. Promotion
   writes validated current rows to
   `normalized/india_lgd_districts_current.csv` and refuses to overwrite an
   existing snapshot. Archive the old snapshot before preparing a replacement.
   The original source file remains in `raw/`.
6. Candidate matches are not based on district name alone: an automatic match
   requires the official source URL, project ID, exact State LGD code, and a
   unique exact district name in that State. Changed or ambiguous names remain
   unresolved. Use
   `normalized/district_candidate_mappings.csv` for separately reviewed
   code-based overrides; approved entries require the exact state and district
   codes, reviewer, timezone-aware review time, and official source reference.
   Such mappings still create no supplier, port, logistics, or BOM graph edges.

The converter and importer use the Python standard library; no spreadsheet
dependency or third-party service is required.

## Normalized registry contract

`normalized/india_lgd_districts_template.csv` documents the current registry
columns. The stored registry includes LGD codes, English/local/short names,
State names/codes, administrative status, effective dates, source publisher/URL,
retrieval time, source update time, source row/record provenance, workbook and
CSV SHA-256 digests, and record temporality. The application loads only
validated `CURRENT` rows. Historical
and inactive source rows stay in the unchanged raw export and are reported by
the dry run, not promoted as current districts.

