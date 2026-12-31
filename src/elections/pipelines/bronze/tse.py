"""Bronze: TSE CSVs from the raw Volume, loaded as-is with Auto Loader.

One streaming table per source entity, every column kept as a string. Only per-UF and `_BR`
files are read (the `_??.csv` glob); `_BRASIL` repeats the same rows (docs/adr/0002).

Lineage columns:
    _source_file   full path of the CSV
    _year          election year, from the `year=` folder
    _version       raw version, from the `version=` folder (Silver keeps only the latest)
    _part          UF code, or BR for national-scope rows
    _ingested_at   when this pipeline loaded the row
"""

from pyspark import pipelines as dp
from pyspark.sql import functions as F

RAW_ROOT = spark.conf.get("raw_root")  # noqa: F821 (spark is injected by the pipeline runtime)

# bronze table -> (raw dataset folder, CSV file prefix)
TABLES: dict[str, tuple[str, str]] = {
    "consulta_cand": ("consulta_cand", "consulta_cand"),
    "consulta_cand_complementar": ("consulta_cand_complementar", "consulta_cand_complementar"),
    "bem_candidato": ("bem_candidato", "bem_candidato"),
    "consulta_vagas": ("consulta_vagas", "consulta_vagas"),
    "detalhe_votacao_munzona": ("detalhe_votacao_munzona", "detalhe_votacao_munzona"),
    "votacao_partido_munzona": ("votacao_partido_munzona", "votacao_partido_munzona"),
    "votacao_candidato_munzona": ("votacao_candidato_munzona", "votacao_candidato_munzona"),
    "receitas_candidatos": ("prestacao_de_contas_eleitorais_candidatos", "receitas_candidatos"),
    "receitas_candidatos_doador_originario": (
        "prestacao_de_contas_eleitorais_candidatos",
        "receitas_candidatos_doador_originario",
    ),
    "despesas_contratadas_candidatos": (
        "prestacao_de_contas_eleitorais_candidatos",
        "despesas_contratadas_candidatos",
    ),
    "despesas_pagas_candidatos": (
        "prestacao_de_contas_eleitorais_candidatos",
        "despesas_pagas_candidatos",
    ),
}


def csv_glob(folder: str, prefix: str) -> str:
    # `[0-9]{4}_??` matches `_2022_SP.csv` and `_2022_BR.csv` but not `_2022_BRASIL.csv`, and
    # keeps `receitas_candidatos` from also matching `receitas_candidatos_doador_originario`.
    return f"{RAW_ROOT}/tse/{folder}/year=*/version=*/{prefix}_[0-9][0-9][0-9][0-9]_??.csv"


def define_table(table: str, folder: str, prefix: str) -> None:
    @dp.table(name=f"tse_{table}", comment=f"TSE {prefix} as published (all strings).")
    def _bronze():
        source = F.col("_metadata.file_path")
        return (
            spark.readStream.format("cloudFiles")  # noqa: F821
            .option("cloudFiles.format", "csv")
            .option("header", "true")
            .option("sep", ";")
            .option("encoding", "ISO-8859-1")
            # Every column stays a string: types are Silver's job, and no type can clash
            # between election years.
            .option("cloudFiles.inferColumnTypes", "false")
            # Layouts change between elections (e.g. federations only exist from 2022). A
            # column seen for the first time is added to the table: the stream stops, saves
            # the new schema and restarts (automatic in a pipeline). Rows of years without
            # that column get null. This is the default without a schema; stated on purpose.
            .option("cloudFiles.schemaEvolutionMode", "addNewColumns")
            # The year=/version= folders would otherwise become `year`/`version` columns,
            # duplicating _year/_version below.
            .option("cloudFiles.partitionColumns", "")
            .load(csv_glob(folder, prefix))
            .withColumn("_source_file", source)
            .withColumn("_year", F.regexp_extract(source, r"year=(\d{4})", 1).cast("int"))
            .withColumn("_version", F.regexp_extract(source, r"version=([^/]+)", 1))
            .withColumn("_part", F.regexp_extract(source, r"_([A-Z]{2})\.csv$", 1))
            .withColumn("_ingested_at", F.current_timestamp())
        )


for table, (folder, prefix) in TABLES.items():
    define_table(table, folder, prefix)
