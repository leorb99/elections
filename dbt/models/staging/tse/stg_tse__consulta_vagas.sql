-- Seats per office and electoral unit, latest raw version of each election year.
with source as (
    select * from {{ source('tse', 'tse_consulta_vagas') }}
)

, latest as (
    select *
    from source
    qualify _version = max(_version) over (partition by _year)
)

select
    cast(ano_eleicao as int) as ano_eleicao
    , cd_eleicao
    , ds_eleicao
    , to_date(dt_eleicao, 'dd/MM/yyyy') as dt_eleicao
    , to_date(dt_posse, 'dd/MM/yyyy') as dt_posse
    , sg_uf
    , sg_ue
    , nm_ue
    , cd_cargo
    , ds_cargo
    , cast(qt_vaga as int) as qt_vaga
    , _version
    , _source_file
from latest
