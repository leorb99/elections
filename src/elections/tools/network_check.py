"""Check whether each data source is reachable from the current machine.

Runs both locally (`uv run python -m elections.tools.network_check`) and as a Databricks job,
so the two results can be compared. Standard library only: the job needs no dependencies.

A source counts as reachable when it answers with any HTTP status (even 401/403 for APIs that
need a key). Connection errors, DNS failures and timeouts mean the network path is blocked.
"""

from __future__ import annotations

import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

SOURCES: dict[str, str] = {
    "tse_ckan_api": "https://dadosabertos.tse.jus.br/api/3/action/package_show?id=candidatos-2022",
    "tse_cdn": "https://cdn.tse.jus.br/estatistica/sead/odsele/consulta_cand/consulta_cand_2022.zip",
    "camara_api": "https://dadosabertos.camara.leg.br/api/v2/deputados?itens=1",
    "transparencia_api": "https://api.portaldatransparencia.gov.br/api-de-dados/emendas?pagina=1",
    "ibge_api": "https://servicodados.ibge.gov.br/api/v1/localidades/estados",
}

TIMEOUT_SECONDS = 15


@dataclass(frozen=True)
class CheckResult:
    name: str
    url: str
    reachable: bool
    detail: str


Opener = Callable[[urllib.request.Request, float], object]


def _default_opener(request: urllib.request.Request, timeout: float) -> object:
    return urllib.request.urlopen(request, timeout=timeout)  # noqa: S310 (fixed https URLs)


def check(name: str, url: str, opener: Opener = _default_opener) -> CheckResult:
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "elections-check"})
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


def main() -> bool:
    results = [check(name, url) for name, url in SOURCES.items()]
    width = max(len(r.name) for r in results)
    for r in results:
        mark = "OK     " if r.reachable else "BLOCKED"
        print(f"{mark}  {r.name:<{width}}  {r.detail}")
    return all(r.reachable for r in results)


if __name__ == "__main__":
    # Databricks runs this file inside IPython, where any SystemExit (even code 0) fails the
    # task, so exit only when something is blocked.
    if not main():
        raise SystemExit(1)
