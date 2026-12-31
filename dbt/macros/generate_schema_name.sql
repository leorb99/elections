-- A model's `schema` config names a layer (silver, gold); the actual schema comes from the
-- matching var, so dbt writes exactly where the bundle created the schemas instead of dbt's
-- default `<target schema>_<custom schema>`. Anything else (e.g. dbt's own test audit schema)
-- keeps dbt's default behaviour.
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name in ['silver', 'gold'] -%}
        {{ var(custom_schema_name ~ '_schema') }}
    {%- elif custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ target.schema }}_{{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
