# ADR 0003: Silver and Gold in dbt

- Status: **accepted**
- Date: 2026-12-31

## Context

Bronze is a Lakeflow pipeline: Auto Loader streams the raw CSVs into string-typed tables
(ADR 0002). Silver (typing, null codes, latest version only) and Gold (dimensional model and
small marts for the site) are joins, casts and aggregations over full snapshots, with no
streaming requirement. Options considered:

1. **Lakeflow pipeline** for all layers: one graph and engine, Python or SQL, expectations for
   quality. Free Edition allows one active pipeline per type, so layers would share a pipeline.
2. **dbt** on the SQL warehouse for Silver and Gold: the industry standard for this kind of
   modelling, which the author already knows; tests, docs and lineage come with it.

## Decision

Option 2. Bronze stays a Lakeflow pipeline; Silver and Gold are dbt models.

- dbt Core runs as a **dbt task** in the `tse_transform` job on serverless job compute; the SQL
  runs on the Serverless Starter Warehouse. Verified on Free Edition with dbt-core 1.12.8 and
  dbt-databricks 1.13.2.
- **One profile for local and deployed runs** (`dbt/profiles.yml`), reading `DBT_HOST` and
  `DBT_ACCESS_TOKEN`. The dbt task injects both; locally `scripts/dbt` takes a short-lived
  OAuth token from the Databricks CLI, so no personal access token exists.
- **Schema names come from the bundle.** The job passes the bronze/silver/gold schema names as
  `--vars`, and `generate_schema_name` maps a model's `schema: silver|gold` config to them.
  dbt therefore follows the dev-mode prefix (`dev_<user>_elections_*`) instead of inventing
  its own `<target>_<custom>` names. Project vars default to the dev names for local runs.
- **Every model is a table rebuilt in full.** Each TSE version is a complete snapshot and the
  volumes are small (tens of millions of rows), so incremental models would add risk, not speed.
- **Quality checks are dbt tests**: generic tests in YAML, singular tests for reconciliations
  (e.g. 513 federal deputy seats per election). They replace Lakeflow expectations for Silver
  and Gold.
- **No dbt packages for now.** `dbt deps` downloads from the internet, which serverless on Free
  Edition restricts; small generic tests live in `dbt/tests/generic/` instead.
- **SQL style is linted** by sqlfluff (`dbt/.sqlfluff`, jinja templater with dbt builtins, so
  no warehouse connection is needed in CI).

## Consequences

- Two engines to orchestrate: the refresh job will chain extract → Bronze pipeline → dbt.
- Lineage spans both: Unity Catalog records it across the pipeline and the warehouse queries;
  the dbt DAG documents Silver and Gold, with Bronze tables as dbt sources.
- dbt runs consume SQL warehouse time (2X-Small on Free Edition); full rebuilds are sized for it.
