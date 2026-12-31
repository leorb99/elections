-- The Chamber has 513 seats in every election since 1994 (LC 78/1993). Fails with the years
-- whose federal deputy seats (cd_cargo 6) do not add up to 513.
select
    ano_eleicao
    , sum(qt_vaga) as seats
from {{ ref('stg_tse__consulta_vagas') }}
where cd_cargo = '6'
group by all
having sum(qt_vaga) <> 513
