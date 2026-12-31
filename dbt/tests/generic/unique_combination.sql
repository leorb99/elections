-- Fails with one row per duplicated combination of `columns`.
{% test unique_combination(model, columns) %}
select
    {{ columns | join('\n    , ') }}
    , count(*) as n_rows
from {{ model }}
group by all
having count(*) > 1
{% endtest %}
