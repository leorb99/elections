-- Row-count check: every Bronze table (per-UF + _BR files) must hold exactly the rows of the
-- matching _BRASIL file, which TSE publishes as the consolidated copy (docs/adr/0002).
-- A row with diff <> 0 means a missing UF file, a duplicated file or a parsing problem.
-- Only extracted versions have a _BRASIL file, so the check covers the latest version of each
-- dataset/year; archived versions (zip only) drop out of it.
create or refresh materialized view tse_rowcount_check
comment 'Bronze row counts vs. the _BRASIL consolidated file, per table/year/version.'
as
with bronze as (
  select 'consulta_cand' as tbl, _year, _version, count(*) as bronze_rows from tse_consulta_cand group by all
  union all select 'consulta_cand_complementar', _year, _version, count(*) from tse_consulta_cand_complementar group by all
  union all select 'bem_candidato', _year, _version, count(*) from tse_bem_candidato group by all
  union all select 'consulta_vagas', _year, _version, count(*) from tse_consulta_vagas group by all
  union all select 'detalhe_votacao_munzona', _year, _version, count(*) from tse_detalhe_votacao_munzona group by all
  union all select 'votacao_partido_munzona', _year, _version, count(*) from tse_votacao_partido_munzona group by all
  union all select 'votacao_candidato_munzona', _year, _version, count(*) from tse_votacao_candidato_munzona group by all
  union all select 'receitas_candidatos', _year, _version, count(*) from tse_receitas_candidatos group by all
  union all select 'receitas_candidatos_doador_originario', _year, _version, count(*) from tse_receitas_candidatos_doador_originario group by all
  union all select 'despesas_contratadas_candidatos', _year, _version, count(*) from tse_despesas_contratadas_candidatos group by all
  union all select 'despesas_pagas_candidatos', _year, _version, count(*) from tse_despesas_pagas_candidatos group by all
)
, brasil as (
  select
    regexp_extract(_metadata.file_name, '^(.*)_[0-9]{4}_BRASIL\\.csv$', 1) as tbl
    , cast(regexp_extract(_metadata.file_path, 'year=([0-9]{4})', 1) as int) as _year
    , regexp_extract(_metadata.file_path, 'version=([^/]+)', 1) as _version
    , count(*) as brasil_rows
  from read_files(
    '${raw_root}/tse/*/year=*/version=*/*_BRASIL.csv'
    , format => 'csv'
    , sep => ';'
    , header => true
    , encoding => 'ISO-8859-1'
    , schema => 'value string'
  )
  group by all
)
select
  tbl
  , _year
  , _version
  , b.bronze_rows
  , r.brasil_rows
  , coalesce(b.bronze_rows, 0) - r.brasil_rows as diff
from brasil r
left join bronze b using (tbl, _year, _version)
