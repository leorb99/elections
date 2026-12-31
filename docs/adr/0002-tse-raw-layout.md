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
   when the content does not, so they cannot detect changes.
4. **Zips carry the same rows more than once:** one CSV per UF, a `_BR` file (national scope,
   e.g. president) and a `_BRASIL` file that consolidates everything. Reading all of them
   double-counts. Verified on `consulta_vagas` 2022: `_BRASIL` has 193 rows / 1,711 seats,
   exactly per-UF (191 / 1,709) + `_BR` (2 / 2).

## Decision

- **URLs come from a per-dataset CDN template** (`DATASETS` in `src/elections/extract/tse.py`).
  CKAN stays useful for discovering datasets by hand, not as a runtime dependency.
- **Change detection uses the SHA-256 of the downloaded zip.** Same hash as the latest complete
  version: nothing is written.
- **Raw layout is immutable and versioned:**

  ```
  /Volumes/{catalog}/{schema}/raw/tse/{dataset}/year={year}/version={UTC timestamp}-{sha8}/
      <every file of the zip, flattened>
      _manifest.json   (written last; a version without it is incomplete and ignored)
  ```

- **Raw keeps every file of the zip** (CSVs, `_BR`, `_BRASIL`, `leiame.pdf`). Choosing which
  files to read is Bronze's job, so the decision can change without downloading again.
- **Source of truth for Bronze:** per-UF + `_BR` files; `_BRASIL` serves as a row-count check.
  All eight 2022 datasets ship all three kinds; per-UF files are preferred because they are
  smaller, parallelize better and make a missing UF visible. Check 2018 when it is ingested.

## Consequences

- Every run downloads the zips again (~1.1 GB for 2022) just to hash them. Acceptable for a
  manually triggered or monthly job; revisit if the job is ever scheduled daily.
- Bronze must read **either** the per-UF + `_BR` files **or** `_BRASIL`, never both, and should
  check that both choices give the same row count.
- Silver reads only the latest version of each dataset/year; older versions stay for audit.
