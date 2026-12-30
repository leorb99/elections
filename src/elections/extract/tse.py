"""Download TSE open-data zips into the raw Volume.

Each dataset/year lands as immutable versions:

    {raw_root}/tse/{dataset}/year={year}/version={timestamp}-{sha8}/
        <every file of the zip, flattened>
        _manifest.json          <- written last: a version without it is incomplete

The CDN regenerates every zip daily, so Last-Modified and ETag change even when the content
does not. Change detection therefore uses the SHA-256 of the downloaded zip: same hash as the
latest complete version means nothing new, and no files are written.

URLs come from the CDN path template rather than from CKAN package ids, which are not
consistent across years (see docs/adr/0002).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
import time
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

CDN_BASE = "https://cdn.tse.jus.br/estatistica/sead/odsele"
MANIFEST = "_manifest.json"
CHUNK_BYTES = 1024 * 1024
DOWNLOAD_ATTEMPTS = 3
TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class TseDataset:
    key: str
    cdn_folder: str

    def url(self, year: int) -> str:
        return f"{CDN_BASE}/{self.cdn_folder}/{self.key}_{year}.zip"


DATASETS: dict[str, TseDataset] = {
    d.key: d
    for d in [
        TseDataset("consulta_cand", "consulta_cand"),
        TseDataset("consulta_cand_complementar", "consulta_cand_complementar"),
        TseDataset("bem_candidato", "bem_candidato"),
        TseDataset("consulta_vagas", "consulta_vagas"),
        TseDataset("votacao_candidato_munzona", "votacao_candidato_munzona"),
        TseDataset("votacao_partido_munzona", "votacao_partido_munzona"),
        TseDataset("detalhe_votacao_munzona", "detalhe_votacao_munzona"),
        TseDataset("prestacao_de_contas_eleitorais_candidatos", "prestacao_contas"),
    ]
}


@dataclass(frozen=True)
class IngestResult:
    dataset: str
    year: int
    status: str  # "new" or "unchanged"
    sha256: str
    version_dir: str


Opener = Callable[[str, float], object]


def _default_opener(url: str, timeout: float) -> object:
    request = urllib.request.Request(url, headers={"User-Agent": "elections-extract"})
    return urllib.request.urlopen(request, timeout=timeout)  # noqa: S310 (fixed https URLs)


def download(
    url: str, dest: Path, opener: Opener = _default_opener, sleep=time.sleep
) -> tuple[str, int]:
    """Stream url into dest, returning (sha256, size). Retries with backoff on any error."""
    for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
        try:
            digest = hashlib.sha256()
            size = 0
            with opener(url, TIMEOUT_SECONDS) as response, dest.open("wb") as out:
                while chunk := response.read(CHUNK_BYTES):
                    digest.update(chunk)
                    size += len(chunk)
                    out.write(chunk)
            return digest.hexdigest(), size
        except Exception:
            if attempt == DOWNLOAD_ATTEMPTS:
                raise
            sleep(2**attempt)
    raise AssertionError("unreachable")


def latest_manifest(year_dir: Path) -> dict | None:
    """Manifest of the most recent complete version, or None when there is none."""
    manifests = sorted(year_dir.glob(f"version=*/{MANIFEST}"))
    if not manifests:
        return None
    return json.loads(manifests[-1].read_text())


def extract_zip(zip_path: Path, out_dir: Path) -> list[str]:
    """Copy every file of the zip into out_dir (flattened), streaming one member at a time."""
    out_dir.mkdir(parents=True, exist_ok=True)
    names = []
    with zipfile.ZipFile(zip_path) as archive:
        for member in archive.infolist():
            if member.is_dir():
                continue
            name = PurePosixPath(member.filename).name  # drop folders, block path traversal
            with archive.open(member) as src, (out_dir / name).open("wb") as dst:
                shutil.copyfileobj(src, dst, CHUNK_BYTES)
            names.append(name)
    return sorted(names)


def ingest(
    dataset: TseDataset,
    year: int,
    raw_root: Path,
    opener: Opener = _default_opener,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> IngestResult:
    year_dir = raw_root / "tse" / dataset.key / f"year={year}"
    url = dataset.url(year)

    with tempfile.TemporaryDirectory() as tmp:
        zip_path = Path(tmp) / f"{dataset.key}_{year}.zip"
        sha256, size = download(url, zip_path, opener)

        previous = latest_manifest(year_dir)
        if previous and previous["sha256"] == sha256:
            return IngestResult(dataset.key, year, "unchanged", sha256, previous["version_dir"])

        downloaded_at = now()
        version_dir = year_dir / f"version={downloaded_at:%Y%m%dT%H%M%SZ}-{sha256[:8]}"
        files = extract_zip(zip_path, version_dir)

    manifest = {
        "dataset": dataset.key,
        "year": year,
        "url": url,
        "sha256": sha256,
        "size_bytes": size,
        "downloaded_at": downloaded_at.isoformat(),
        "version_dir": str(version_dir),
        "files": files,
    }
    (version_dir / MANIFEST).write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    return IngestResult(dataset.key, year, "new", sha256, str(version_dir))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset", required=True, choices=sorted(DATASETS))
    parser.add_argument("--year", required=True, type=int)
    parser.add_argument("--raw-root", required=True, type=Path)
    args = parser.parse_args(argv)

    result = ingest(DATASETS[args.dataset], args.year, args.raw_root)
    print(json.dumps(asdict(result)))
    # No sys.exit on success: Databricks treats any SystemExit as a failed task.


if __name__ == "__main__":
    main()
