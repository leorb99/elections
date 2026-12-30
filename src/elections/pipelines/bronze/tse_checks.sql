-- Row-count check: every Bronze table (per-UF + _BR files) must hold exactly the rows of the
-- matching _BRASIL file, which TSE publishes as the consolidated copy (docs/adr/0002).
-- A row with diff <> 0 means a missing UF file, a duplicated file or a parsing problem.
CREATE OR REFRESH MATERIALIZED VIEW tse_rowcount_check
COMMENT 'Bronze row counts vs. the _BRASIL consolidated file, per table/year/version.'
AS
WITH bronze AS (
  SELECT 'consulta_cand' AS tbl, _year, _version, count(*) AS bronze_rows FROM tse_consulta_cand GROUP BY ALL
  UNION ALL SELECT 'consulta_cand_complementar', _year, _version, count(*) FROM tse_consulta_cand_complementar GROUP BY ALL
  UNION ALL SELECT 'bem_candidato', _year, _version, count(*) FROM tse_bem_candidato GROUP BY ALL
  UNION ALL SELECT 'consulta_vagas', _year, _version, count(*) FROM tse_consulta_vagas GROUP BY ALL
  UNION ALL SELECT 'detalhe_votacao_munzona', _year, _version, count(*) FROM tse_detalhe_votacao_munzona GROUP BY ALL
  UNION ALL SELECT 'votacao_partido_munzona', _year, _version, count(*) FROM tse_votacao_partido_munzona GROUP BY ALL
  UNION ALL SELECT 'votacao_candidato_munzona', _year, _version, count(*) FROM tse_votacao_candidato_munzona GROUP BY ALL
  UNION ALL SELECT 'receitas_candidatos', _year, _version, count(*) FROM tse_receitas_candidatos GROUP BY ALL
  UNION ALL SELECT 'receitas_candidatos_doador_originario', _year, _version, count(*) FROM tse_receitas_candidatos_doador_originario GROUP BY ALL
  UNION ALL SELECT 'despesas_contratadas_candidatos', _year, _version, count(*) FROM tse_despesas_contratadas_candidatos GROUP BY ALL
  UNION ALL SELECT 'despesas_pagas_candidatos', _year, _version, count(*) FROM tse_despesas_pagas_candidatos GROUP BY ALL
),
brasil AS (
  SELECT
    regexp_extract(_metadata.file_name, '^(.*)_[0-9]{4}_BRASIL\\.csv$', 1) AS tbl,
    cast(regexp_extract(_metadata.file_path, 'year=([0-9]{4})', 1) AS int) AS _year,
    regexp_extract(_metadata.file_path, 'version=([^/]+)', 1) AS _version,
    count(*) AS brasil_rows
  FROM read_files(
    '${raw_root}/tse/*/year=*/version=*/*_BRASIL.csv',
    format => 'csv', sep => ';', header => true, encoding => 'ISO-8859-1',
    schema => 'value STRING'
  )
  GROUP BY ALL
)
SELECT
  b.tbl, b._year, b._version, b.bronze_rows, r.brasil_rows,
  b.bronze_rows - r.brasil_rows AS diff
FROM bronze b
LEFT JOIN brasil r USING (tbl, _year, _version)
