# elections

Portfolio project: federal deputy elections (TSE), Chamber roll-call votes and parliamentary
amendments, processed on Databricks and published on a public Next.js site.

## Plan and decisions

- `planning.md` (local only, gitignored, Portuguese) holds the phases, backlog and current status.
  Read it before proposing or starting work; tick items there as they are done.
- `docs/adr/` records architectural decisions. Write an ADR when a choice is hard to reverse.

## Conventions

- Code, comments, README, ADRs and commit messages in English. Site UI in pt-BR.
  Talk to the user in Portuguese.
- Python through uv only: `uv run pytest`, `uv run ruff check`, `uv run ruff format`.
  Pipeline code also has to run on Databricks serverless (Python 3.12).
- SQL in lower case (keywords and functions) with leading commas in multi-line lists,
  CTEs included (`, next_cte as (`). `uv run sqlfluff lint dbt` enforces it on dbt models.
- Layers: Lakeflow pipeline for Bronze (Auto Loader), dbt for Silver (`models/staging`) and
  Gold (ADR 0003). Run dbt locally with `scripts/dbt build` (OAuth token from the CLI, no PAT).
  dbt packages are avoided: `dbt deps` would need the internet from serverless.
- Data files stay out of git (history was rewritten once to purge them). Data lives in the
  `raw` Volume and Delta tables.
- Git Flow: branch `feature/<topic>` off `develop` and open a PR into `develop`; push to
  `develop` deploys the dev target, push to `main` deploys prod. `main` changes only through
  `release/*` or `hotfix/*` PRs, and the user merges every PR.

## Databricks Free Edition

- Serverless compute only, at most 3 Apps. Catalogs `dev` and `prod` are shared with other
  projects, so every schema is prefixed `elections_`.
- Outbound internet is restricted to trusted domains; see `docs/adr/0001` for which sources
  are reachable and where extraction runs.
- Dashboards, Genie and Apps need a workspace login, so nothing public is served from Databricks:
  Gold tables are exported for the site.
- `mode: development` prefixes deployed resource names with the user, schemas included
  (`dev.dev_leo_rb1999_elections_bronze`); prod has no prefix.
- Job Python files run inside IPython, where any `SystemExit` (even code 0) fails the task:
  raise only on failure, never `sys.exit(0)`.
- CLI profile for this workspace: `leorb99` (`databricks bundle deploy -t dev -p leorb99`).

## TSE data gotchas

- CSVs are latin1, `;`-separated, decimal comma.
- Nulls are encoded as `#NULO#`, `#NULO`, `#NE#`, `#NE`, `-1`, `-3` (and `NÃO DIVULGÁVEL` for
  withheld fields); clean them once, in Silver.
- Zips repeat rows: per-UF CSVs, `_BR` (national scope) and `_BRASIL` (everything). Read per-UF
  + `_BR` **or** `_BRASIL`, never both, or totals double.
- The CDN regenerates zips daily with a new `DT_GERACAO`/`HH_GERACAO` in every row and the rows
  reshuffled, so `Last-Modified`, `ETag` and the zip hash all change without new data. Change
  detection is the data fingerprint; raw layout, versioning and retention: `docs/adr/0002`.
- Layouts differ between election years (2018 has `QT_VOTOS_NOMINAIS_CONVR_LEG`;
  `CD_SITUACAO_DIPLOMA` became `CD_SITUACAO_DCONST_DIPLOMA`). Bronze adds new columns as they
  appear; reconcile renamed ones in the dbt staging models.
- Join candidate data on `SQ_CANDIDATO`, never on name. `SQ_CANDIDATO` changes every election,
  so cross-year and cross-source identity goes through `dim_politico`.

## Site

The user is learning Next.js from scratch: delegate work under `site/` to the `nextjs-tutor` agent.
