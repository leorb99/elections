# ADR 0001: Where extraction runs

- Status: **accepted**
- Date: 2026-12-30

## Context

Databricks Free Edition restricts outbound internet access from serverless compute to a list of
trusted domains. Extraction needs to reach:

| Source | Host |
|---|---|
| TSE open data (CKAN API + file CDN) | `dadosabertos.tse.jus.br`, `cdn.tse.jus.br` |
| Chamber of Deputies API | `dadosabertos.camara.leg.br` |
| Portal da Transparência API | `api.portaldatransparencia.gov.br` |
| IBGE API | `servicodados.ibge.gov.br` |

`src/elections/tools/network_check.py` tests each host. It runs locally and as the
`network_check` bundle job.

## Options

1. **Extract inside Databricks**: jobs download straight into the `raw` Volume.
   Simplest, everything in one place. Only works if the hosts are reachable.
2. **Extract in GitHub Actions**: a scheduled workflow downloads and uploads files to the Volume
   via the Databricks Files API; Databricks does everything from Bronze on.
   Works regardless of the network policy; adds a second runtime and secrets in GitHub.

## Results

Local machine (2026-12-30): every host reachable.

```
OK       tse_ckan_api       HTTP 200
OK       tse_cdn            HTTP 200
OK       camara_api         HTTP 200
OK       transparencia_api  HTTP 403   (no API key yet: expected)
OK       ibge_api           HTTP 405   (HEAD not allowed: server answered)
```

Databricks Free Edition serverless (2026-12-30, `network_check` job): identical, every host reachable.

The unauthenticated Transparência 403 means "no API key", not an egress block: with the key read
from the `elections` secret scope, the same job gets HTTP 200 (`transparencia_api_key` check).

## Decision

**Option 1: extract inside Databricks.** Jobs download straight into the `raw` Volume.
Revisit if Databricks tightens the Free Edition egress list: rerun `network_check`, and fall back
to option 2 only for the hosts that become blocked.
