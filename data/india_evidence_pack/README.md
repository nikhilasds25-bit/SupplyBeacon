# SupplyBeacon — India Supply-Chain Evidence Pack

**Snapshot date:** 2026-12-06  
**Purpose:** a source-attributed starter directory for India electronics-manufacturing geography, ports/logistics, semiconductor projects and official disruption evidence sources.

This is a curated research pack, not a claim that every supplier, port, district boundary or live alert in India has been exhaustively collected. It deliberately separates confirmed government records from unresolved geography and live-feed catalog entries.

## What's included

| File | Records | What it contains |
|---|---:|---|
| `data/india_ports.csv` | 86 | 12 operational major ports, 68 operational OTMPs, 2 notified major ports not in the 12-port operational list, and 4 Andhra Pradesh ports reported under construction |
| `data/india_emc_2_0_projects.csv` | 13 | 11 approved Electronics Manufacturing Clusters and 2 Common Facility Centres |
| `data/india_semiconductor_projects_ism.csv` | 12 | 12 approved India Semiconductor Mission projects (10 from the 2025 government factsheet + 2 from May 2026 PIB update) |
| `data/india_electronics_sez_approvals.csv` | 5 | 5 semiconductor/electronics SEZ approval/notification records from the April 2026 PIB release |
| `data/district_name_seeds_from_emc.csv` | 9 | District strings explicitly present in EMC project descriptions; not canonical LGD entities yet |
| `data/sachet_state_ut_feed_regions.csv` | 36 | State/UT labels listed on NDMA SACHET RSS page; no LGD codes implied |
| `data/official_disruption_sources.csv` | 15 | Official IMD, NDMA, CWC and INCOIS warning/forecast source catalogue (not live alert observations) |
| `data/infrastructure_location_registry.csv` | 111 | Combined review-friendly node registry for cluster, semiconductor and port records |
| `data/source_catalog.csv` | 13 | Provenance, source scope and limitations |

## Critical data-quality rules

1. **No fabricated coordinates.** Latitude and longitude are blank because the cited government annexures do not supply coordinates for each port/site. Do not geocode and then call the result verified without recording the geocoder and review process.
2. **No guessed districts.** Ports are state-only unless the source explicitly identifies a district. Most semiconductor projects are city/state only in the cited source. District fields remain blank rather than being inferred from a familiar city name.
3. **Approved is not operational.** EMC and semiconductor projects are approvals/announcements. The source does not identify project-by-project operational readiness for every record. Do not create active supplier-site edges based only on project approval.
4. **A facility is not automatically a supplier.** These records identify industrial ecosystem nodes. They do not prove that a named company supplies a particular component, brand or BOM line.
5. **Port classes are distinct.** The 68 OTMPs are taken from the government list of operational Other Than Major Ports. The two notified major ports and four ports under construction are kept separate from operational ports.
6. **Do not fuzzy-join locations.** Match only after an exact LGD district code/name crosswalk and preserve unresolved strings.
7. **Forecast is not actual disruption.** IMD/CWC/INCOIS forecasts and warnings must keep issue time, valid-from, valid-to, source, severity and evidence class. State-wide warning should not be propagated to districts or supplier sites without a supported spatial link.

## Current district directory (important)

The official Local Government Directory (LGD) is the canonical source for state/district codes and is refreshed regularly. OGD India lists the LGD district resource and monthly update cadence; its catalog displayed an update date of 17-Nov-2026 when checked. The dynamic CSV/ZIP download is not bundled as a frozen copy here. To fetch the current official hierarchy on your Windows machine:

```powershell
py -3.13 -m pip install requests
py -3.13 scripts/fetch_lgd_districts.py --out data/lgd_current
```

**Important:** the downloader is experimental and has not been executed against the live LGD service in this curation run. Its `stateList` and `districtList?stateCode=...` route patterns were observed in a community-maintained client, not verified here as a stable public API contract. It saves raw JSON first and only writes normalized CSV if its field checks succeed. Review the raw responses and compare the result with the official portal before importing. A failure is possible if the route, access policy or schema has changed.

Official portal: https://lgdirectory.gov.in/  
Official Ministry LGD page: https://panchayat.gov.in/lgd/  
OGD catalog: https://data.gov.in/catalog/local-government-directory-lgd  
OGD districts resource: https://data.gov.in/resource/local-government-directory-lgd-districts

**Community mirror convenience link (not authoritative):** https://ramseraph.github.io/opendata/lgd/archives/  
The archive listing showed a `districts.10Nov2026.csv.7z` snapshot when checked on 2026-12-06. That is a third-party mirror/repackaging, not a direct government download. It can help bootstrap a file, but verify its contents and codes against the current official LGD data before using it in SupplyBeacon. Community client route reference: https://github.com/bippisb/Map2LGD.

## Recommended placement in SupplyBeacon

Keep this pack outside the active application graph at first, e.g.:

```text
data/india_evidence_pack/
  india_ports.csv
  india_emc_2_0_projects.csv
  india_semiconductor_projects_ism.csv
  india_electronics_sez_approvals.csv
  district_name_seeds_from_emc.csv
  sachet_state_ut_feed_regions.csv
  official_disruption_sources.csv
  infrastructure_location_registry.csv
  source_catalog.csv
```

Then ask Copilot Agent to inspect the existing geography template/parser and map these CSVs into the actual project schema. **Do not blindly replace** `data/geography_template.csv` or the current geography file.

## Suggested ingestion order

1. Fetch LGD states/districts and build an exact `state_code + district_code` crosswalk.
2. Review `district_name_seeds_from_emc.csv` and resolve each explicit string to one current LGD district code. Leave ambiguous rows unresolved.
3. Ingest the 13 EMC/CFC records as `CLUSTER_PROJECT` evidence nodes, retaining approval date and non-operational status caveat.
4. Ingest 12 semiconductor projects as `MANUFACTURING_PROJECT` or `FACILITY_PROJECT` nodes, not supplier nodes. Resolve city/district only from a supporting site-specific source.
5. Ingest ports as `PORT` nodes. For state-only port rows, do not create district `LOCATED_IN` links until an official port authority record or another authoritative site address establishes the district.
6. Add live alert connectors only after checking API access/authentication. Create a separate `ALERT_SOURCE` registry and preserve native alert identifiers and validity periods.
7. Enable disruption-to-BOM propagation only for source-backed, time-valid and geographically resolved paths.

## Alert-source notes

- **IMD:** the public reference documents district warnings, subdivisions, port warnings, marine bulletins, river-basin QPF, state/district rainfall forecasts and cyclone tracks/wind-warning endpoints. The IMD API Management portal indicates an account-based API access process; confirm access terms and current schema before production ingestion.
- **NDMA SACHET:** portal offers all-India and state/UT CAP RSS subscriptions; the portal describes geo-targeted multi-hazard alerts and includes alerts from IMD, CWC, INCOIS, DGRE, FSI and state/UT authorities. The pack stores only source pointers, not a live alert snapshot.
- **CWC:** station/river flood forecasts and advisory flood forecast portal; build river-station/site spatial relationships separately.
- **INCOIS:** tsunami, storm-surge and marine hazard information; the web portals are source references, not proof of an openly documented production API.

## Source dates and links

See `data/source_catalog.csv` for per-source dates, URLs and limitations. Main primary records:

- Ports: PIB release of 13-Feb-2026, plus Ministry ownership statement of 21-Jul-2026.
- EMC 2.0: PIB release dated 17-Dec-2025.
- Semiconductor projects: PIB factsheet dated 15-Aug-2025 and PIB approval update dated 05-May-2026.
- SEZ notifications: PIB release dated 16-Apr-2026.
- LGD: OGD India catalog and Ministry of Panchayati Raj's LGD portal. The community snapshot archive is only a convenience mirror and must be verified against LGD.

## Validation

Run:

```powershell
py -3.13 scripts/validate_pack.py
```

Expected static row counts: 86 ports, 13 EMC/CFC projects, 12 semiconductor projects, 5 SEZ approvals and 36 SACHET region labels.
