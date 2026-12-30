"""Check whether each data source is reachable from the current machine.

Runs both locally (`uv run python -m elections.tools.network_check`) and as a Databricks job,
so the two results can be compared. Standard library only: the job needs no dependencies.

A source counts as reachable when it answers with any HTTP status (even 401/403 for APIs that
need a key). Connection errors, DNS failures and timeouts mean the network path is blocked.

When a Portal da Transparência key is available (env var locally, secret scope on Databricks),
one extra authenticated request checks that the key works: that one passes only on HTTP 200.
"""

from __future__ import annotations

import os
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, replace

SOURCES: dict[str, str] = {
    "tse_ckan_api": "https://dadosabertos.tse.jus.br/api/3/action/package_show?id=candidatos-2022",
    "tse_cdn": "https://cdn.tse.jus.br/estatistica/sead/odsele/consulta_cand/consulta_cand_2022.zip",
    "camara_api": "https://dadosabertos.camara.leg.br/api/v2/deputados?itens=1",
    "transparencia_api": "https://api.portaldatransparencia.gov.br/api-de-dados/emendas?pagina=1",
    "ibge_api": "https://servicodados.ibge.gov.br/api/v1/localidades/estados",
}

TRANSPARENCIA_KEYED_URL = (
    "https://api.portaldatransparencia.gov.br/api-de-dados/emendas?pagina=1&ano=2022"
)
TRANSPARENCIA_KEY_HEADER = "chave-api-dados"
SECRET_SCOPE = "elections"
TRANSPARENCIA_SECRET = "transparencia-api-key"

TIMEOUT_SECONDS = 15


@dataclass(frozen=True)
class CheckResult:
    name: str
    url: str
    ok: bool
    detail: str


Opener = Callable[[urllib.request.Request, float], object]


def _default_opener(request: urllib.request.Request, timeout: float) -> object:
    return urllib.request.urlopen(request, timeout=timeout)  # noqa: S310 (fixed https URLs)


def check(
    name: str,
    url: str,
    opener: Opener = _default_opener,
    method: str = "HEAD",
    headers: dict[str, str] | None = None,
) -> CheckResult:
    request = urllib.request.Request(
        url, method=method, headers={"User-Agent": "elections-check", **(headers or {})}
    )
    try:
        response = opener(request, TIMEOUT_SECONDS)
        status = getattr(response, "status", "?")
        return CheckResult(name, url, True, f"HTTP {status}")
    except urllib.error.HTTPError as exc:
        # The server answered: the network path works, the endpoint just refused the request.
        return CheckResult(name, url, True, f"HTTP {exc.code}")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        return CheckResult(name, url, False, f"{type(exc).__name__}: {reason}")


def check_transparencia_key(key: str, opener: Opener = _default_opener) -> CheckResult:
    result = check(
        "transparencia_api_key",
        TRANSPARENCIA_KEYED_URL,
        opener=opener,
        method="GET",
        headers={TRANSPARENCIA_KEY_HEADER: key},
    )
    return replace(result, ok=result.detail == "HTTP 200")


def transparencia_key() -> str | None:
    """Key from TRANSPARENCIA_API_KEY, else from the Databricks secret scope, else None."""
    if key := os.environ.get("TRANSPARENCIA_API_KEY"):
        return key
    try:
        from databricks.sdk.runtime import dbutils  # only present on Databricks

        return dbutils.secrets.get(SECRET_SCOPE, TRANSPARENCIA_SECRET)
    except Exception:
        return None


def main() -> bool:
    results = [check(name, url) for name, url in SOURCES.items()]
    if key := transparencia_key():
        results.append(check_transparencia_key(key))
    else:
        print("SKIPPED  transparencia_api_key (no key found)")
    width = max(len(r.name) for r in results)
    for r in results:
        mark = "OK     " if r.ok else "FAILED "
        print(f"{mark}  {r.name:<{width}}  {r.detail}")
    return all(r.ok for r in results)


if __name__ == "__main__":
    # Databricks runs this file inside IPython, where any SystemExit (even code 0) fails the
    # task, so exit only when a check fails.
    if not main():
        raise SystemExit(1)
