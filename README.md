# elections

> 🇧🇷 Análise das eleições para deputado federal, das votações na Câmara e das emendas
> parlamentares: quem são os deputados, como votam, para onde mandam dinheiro e se isso
> volta como voto.

Data engineering, analytics and ML portfolio project on Brazilian federal deputies:
**who they are, how they vote in the Chamber, where they send parliamentary amendments
(emendas) and whether that money comes back as votes.**

**Status:** phase 0 (foundation). The earlier pandas notebook version lives outside this repo.

## Architecture

```
Sources                       Databricks (Unity Catalog)                     Publishing
TSE (CKAN + zips) ──┐
Chamber API ────────┤ extract  ┌────────┐   ┌────────┐   ┌────────┐   ┌──────┐   export   ┌──────────┐
Transparência API ──┼────────► │ Volume │──►│ Bronze │──►│ Silver │──►│ Gold │ ─────────► │ Next.js  │
IBGE API ───────────┘          └────────┘   └────────┘   └────────┘   └──────┘            │ site     │
                                                                                         └──────────┘
```

- **Platform:** Databricks Free Edition (serverless), deployed with Databricks Asset Bundles.
- **Layers:** Bronze is a Lakeflow pipeline (Auto Loader over the raw Volume); Silver and Gold
  are dbt models built on the SQL warehouse.
- **Scope:** federal deputies, elections 2018 and 2022 first, 2026 once data is complete;
  municipality level, polling-section level as an extension.
- **Decisions:** see [`docs/adr/`](docs/adr/).

## Repository layout

| Path | Contents |
|---|---|
| `databricks.yml`, `resources/` | Bundle definition: schemas, volumes, jobs, pipelines |
| `src/elections/` | Python package: extractors, Bronze pipeline, export, ML |
| `dbt/` | dbt project: Silver (`models/staging`) and Gold models, tests |
| `scripts/dbt` | Runs dbt locally with a short-lived token from the Databricks CLI |
| `tests/` | Unit tests |
| `site/` | Public website (Next.js), coming in phase 1.5 |
| `docs/` | ADRs and data dictionary |

## Development

Requires [uv](https://docs.astral.sh/uv/) and the [Databricks CLI](https://docs.databricks.com/dev-tools/cli/).

```bash
uv sync                                   # create .venv with dev tools
uv run pytest                             # tests
uv run ruff check && uv run ruff format   # lint + format
uv run sqlfluff lint dbt                  # SQL style
scripts/dbt build                         # dbt models + tests against the dev workspace

databricks auth login --host <workspace-url> --profile elections
databricks bundle validate -t dev -p elections
databricks bundle deploy   -t dev -p elections
databricks bundle run network_check -t dev -p elections
```

## Data sources

- [TSE open data](https://dadosabertos.tse.jus.br/): candidates, assets, votes, campaign finance
- [Chamber of Deputies open data](https://dadosabertos.camara.leg.br/): deputies, roll-call votes
- [Portal da Transparência](https://portaldatransparencia.gov.br/): parliamentary amendments
- [IBGE](https://servicodados.ibge.gov.br/): municipalities, population, GDP
