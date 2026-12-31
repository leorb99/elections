# ADR 0002: TSE raw layout and change detection

- Status: **accepted**
- Date: 2026-12-30

## Context

TSE publishes each dataset as one zip per year on its CDN, listed in a CKAN catalog.
Findings while building the extractor:

1. **CKAN package ids are not consistent across years.** Campaign finance is
   `prestacao-de-contas-eleitorais-2018` but
   `dadosabertos-tse-jus-br-dataset-prestacao-de-contas-eleitorais-2022`. Some resource URLs are
   dirty (one 2018 URL is prefixed with the literal text `URL: `).
2. **CDN paths are regular:** `https://cdn.tse.jus.br/estatistica/sead/odsele/{folder}/{name}_{year}.zip`.
3. **The CDN regenerates every zip daily.** `Last-Modified` and `ETag` change every night even
   when the content does not, so they cannot detect changes. Neither can the zip's own hash
   (found 2026-12-31): every CSV row starts with `DT_GERACAO`/`HH_GERACAO`, the generation
   date and time, and each regeneration writes the rows in a different order. Two zips a day
   apart with identical data had different SHA-256s in 6 of 8 datasets.
4. **Zips carry the same rows more than once:** one CSV per UF, a `_BR` file (national scope,
   e.g. president) and a `_BRASIL` file that consolidates everything. Reading all of them
   double-counts. Verified on `consulta_vagas` 2022: `_BRASIL` has 193 rows / 1,711 seats,
   exactly per-UF (191 / 1,709) + `_BR` (2 / 2).

## Decision

- **URLs come from a per-dataset CDN template** (`DATASETS` in `src/elections/extract/tse.py`).
  CKAN stays useful for discovering datasets by hand, not as a runtime dependency.
- **Change detection uses a data fingerprint (amended 2026-12-31):** a SHA-256 over every file
  of the zip in which each CSV contributes its header plus the multiset of its rows, minus the
  leading `DT_GERACAO`/`HH_GERACAO` fields. Row hashes are added modulo 2^256, which ignores
  order but not duplicates and needs constant memory. Same fingerprint (or same zip SHA-256)
  as the latest complete version: nothing is written. Manifests record `fingerprint` and
  `fingerprint_version`; a manifest with an older version is compared by fingerprinting its
  stored zip, so a rule change does not create a fake version. Cost: every byte of the zip is
  read once more, ~4 minutes for 2018 + 2022 on serverless.
- **Raw layout is versioned; the zip of each version is immutable:**

  ```
  /Volumes/{catalog}/{schema}/raw/tse/{dataset}/year={year}/version={UTC timestamp}-{sha8}/
      {dataset}_{year}.zip   (kept in every version; the hash in the folder name is its hash)
      <every file of the zip, flattened>   (latest version only)
      _manifest.json   (written last; a version without it is incomplete and removed)
  ```

- **The extracted latest version keeps every file of the zip** (CSVs, `_BR`, `_BRASIL`,
  `leiame.pdf`). Choosing which files to read is Bronze's job, so the decision can change
  without downloading again.
- **Retention (amended 2026-12-30):** the three newest complete versions are kept
  (`--keep-versions`). Only the latest is extracted; older ones are archived down to zip +
  manifest and can be extracted again with `extract_zip`. Extracted 2022 CSVs take ~13.4 GiB
  (half of it `_BRASIL`) against ~1.1 GB of zips, so three extracted versions would take ~40 GiB
  and this layout at most ~17 GiB. Each run also re-extracts files missing from the latest
  version and deletes incomplete versions left by failed runs.
- **Source of truth for Bronze:** per-UF + `_BR` files; `_BRASIL` serves as a row-count check.
  All eight 2022 datasets ship all three kinds; per-UF files are preferred because they are
  smaller, parallelize better and make a missing UF visible. Check 2018 when it is ingested.

## Consequences

- Every run downloads the zips again (~1.1 GB per election year) just to fingerprint them.
  Acceptable for a manually triggered or monthly job; revisit if the job is ever scheduled daily.
- Bronze must read **either** the per-UF + `_BR` files **or** `_BRASIL`, never both, and should
  check that both choices give the same row count.
- Silver reads only the latest version of each dataset/year; older versions stay for audit.
- Bronze keeps the rows of every version it has ingested, archived ones included, but a full
  refresh of Bronze only sees the extracted latest version. Reprocessing an older version means
  extracting its zip first.
- The row-count check can only cover extracted versions, since archived ones have no
  `_BRASIL` file.
