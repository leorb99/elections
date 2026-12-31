"""Download TSE open-data zips into the raw Volume.

Each dataset/year lands as versions:

    {raw_root}/tse/{dataset}/year={year}/version={timestamp}-{sha8}/
        {dataset}_{year}.zip    <- the downloaded zip, kept in every version
        <every file of the zip, flattened>   <- latest version only
        _manifest.json          <- written last: a version without it is incomplete

Change detection: the CDN regenerates every zip daily, so Last-Modified, ETag and even the
zip's SHA-256 change when the data does not (each CSV row starts with DT_GERACAO/HH_GERACAO,
the generation date and time). A new version is stored only when the *fingerprint* changes: a
SHA-256 of every file in the zip with those leading generation columns left out of each CSV,
and with CSV rows taken in any order (the regeneration also shuffles them).

Retention: the newest `keep_versions` complete versions stay. Only the latest one is extracted
(Bronze reads it); older ones keep just the zip and the manifest, and can be extracted again
with `extract_zip`. Incomplete versions (no manifest, left by a failed run) are removed.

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
KEEP_VERSIONS = 3
# Leading CSV columns that change on every regeneration of the zip; bump FINGERPRINT_VERSION
# whenever the fingerprint rules change, so old manifests are not compared against new rules.
VOLATILE_COLUMNS = ("DT_GERACAO", "HH_GERACAO")
FINGERPRINT_VERSION = 2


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
    archived: list[str]  # versions reduced to zip + manifest by this run
    removed: list[str]  # versions deleted by this run (beyond retention or incomplete)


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


def _hash_csv(src, digest) -> None:
    """Feed a TSE CSV into digest: its header plus the *multiset* of its rows.

    Two quirks of the daily regeneration are neutralised:
    - the leading VOLATILE_COLUMNS of every row are left out. Only leading ones: the first
      fields are dates and times, so splitting on the first separators is safe even though
      quoted text may contain ';';
    - rows come out in a different order, so each row is hashed on its own and the row hashes
      are added up modulo 2**256. The sum ignores order but not duplicates, and takes constant
      memory however big the file is.
    """
    header = src.readline()
    digest.update(header.rstrip(b"\r\n") + b"\n")
    fields = [f.strip(b'"\r\n ').decode("latin-1") for f in header.split(b";")]
    skip = 0
    while skip < len(fields) and fields[skip] in VOLATILE_COLUMNS:
        skip += 1
    total, rows = 0, 0
    for line in src:
        row = line.rstrip(b"\r\n")
        if skip:
            parts = row.split(b";", skip)
            row = parts[skip] if len(parts) > skip else row
        total += int.from_bytes(hashlib.sha256(row).digest())
        rows += 1
    digest.update((total % 2**256).to_bytes(32) + rows.to_bytes(8))


def fingerprint(zip_path: Path) -> str:
    """SHA-256 of the data in a TSE zip, stable across the CDN's daily regeneration."""
    digest = hashlib.sha256(f"tse-fingerprint-v{FINGERPRINT_VERSION}\n".encode())
    with zipfile.ZipFile(zip_path) as archive:
        members = [m for m in archive.infolist() if not m.is_dir()]
        for member in sorted(members, key=lambda m: PurePosixPath(m.filename).name):
            name = PurePosixPath(member.filename).name
            digest.update(name.encode() + b"\0")
            with archive.open(member) as src:
                if name.lower().endswith(".csv"):
                    _hash_csv(src, digest)
                else:
                    while chunk := src.read(CHUNK_BYTES):
                        digest.update(chunk)
            digest.update(b"\0")
    return digest.hexdigest()


def same_data(previous: dict, sha256: str, data_fingerprint: str) -> bool:
    """Whether a download holds the same data as the version described by `previous`."""
    if previous["sha256"] == sha256:
        return True
    if previous.get("fingerprint_version") == FINGERPRINT_VERSION:
        return previous["fingerprint"] == data_fingerprint
    # Manifest from before fingerprints (or older rules): recompute from the stored zip.
    stored_zip = Path(previous["version_dir"]) / previous.get("zip", "")
    return stored_zip.is_file() and fingerprint(stored_zip) == data_fingerprint


def complete_versions(year_dir: Path) -> list[Path]:
    """Version folders that have a manifest, oldest first (names start with a UTC timestamp)."""
    return sorted(m.parent for m in year_dir.glob(f"version=*/{MANIFEST}"))


def latest_manifest(year_dir: Path) -> dict | None:
    """Manifest of the most recent complete version, or None when there is none."""
    versions = complete_versions(year_dir)
    if not versions:
        return None
    return json.loads((versions[-1] / MANIFEST).read_text())


def zip_name(dataset: TseDataset, year: int) -> str:
    return f"{dataset.key}_{year}.zip"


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


def apply_retention(
    dataset: TseDataset, year: int, year_dir: Path, keep_versions: int
) -> tuple[list[str], list[str]]:
    """Enforce the retention rules on year_dir, returning (archived, removed) folder names.

    A version without its zip (written before zips were kept) is never archived, since its
    extracted files are then the only copy.
    """
    archived, removed = [], []
    complete = set(complete_versions(year_dir))
    for folder in sorted(year_dir.glob("version=*")):
        if folder not in complete:
            shutil.rmtree(folder)
            removed.append(folder.name)

    versions = complete_versions(year_dir)
    for folder in versions[:-keep_versions]:
        shutil.rmtree(folder)
        removed.append(folder.name)

    keep = {zip_name(dataset, year), MANIFEST}
    for folder in versions[-keep_versions:-1]:
        extracted = [f for f in folder.iterdir() if f.name not in keep]
        if not extracted or not (folder / zip_name(dataset, year)).exists():
            continue
        for f in extracted:
            f.unlink()
        archived.append(folder.name)

    if versions:
        latest = versions[-1]
        manifest = json.loads((latest / MANIFEST).read_text())
        archive = latest / zip_name(dataset, year)
        missing = [n for n in manifest["files"] if not (latest / n).exists()]
        if missing and archive.exists():
            extract_zip(archive, latest)
    return archived, removed


def ingest(
    dataset: TseDataset,
    year: int,
    raw_root: Path,
    opener: Opener = _default_opener,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    keep_versions: int = KEEP_VERSIONS,
) -> IngestResult:
    if keep_versions < 1:
        raise ValueError("keep_versions must be at least 1")
    year_dir = raw_root / "tse" / dataset.key / f"year={year}"
    url = dataset.url(year)

    with tempfile.TemporaryDirectory() as tmp:
        zip_path = Path(tmp) / zip_name(dataset, year)
        sha256, size = download(url, zip_path, opener)
        data_fingerprint = fingerprint(zip_path)

        previous = latest_manifest(year_dir)
        if previous and same_data(previous, sha256, data_fingerprint):
            status, version_dir = "unchanged", Path(previous["version_dir"])
        else:
            status = "new"
            downloaded_at = now()
            version_dir = year_dir / f"version={downloaded_at:%Y%m%dT%H%M%SZ}-{sha256[:8]}"
            files = extract_zip(zip_path, version_dir)
            shutil.copyfile(zip_path, version_dir / zip_path.name)
            manifest = {
                "dataset": dataset.key,
                "year": year,
                "url": url,
                "sha256": sha256,
                "fingerprint": data_fingerprint,
                "fingerprint_version": FINGERPRINT_VERSION,
                "size_bytes": size,
                "downloaded_at": downloaded_at.isoformat(),
                "version_dir": str(version_dir),
                "zip": zip_path.name,
                "files": files,
            }
            (version_dir / MANIFEST).write_text(json.dumps(manifest, indent=2, ensure_ascii=False))

    archived, removed = apply_retention(dataset, year, year_dir, keep_versions)
    return IngestResult(dataset.key, year, status, sha256, str(version_dir), archived, removed)


def parse_years(value: str) -> list[int]:
    """Parse "2018,2022" (spaces allowed) into sorted, unique years."""
    try:
        years = sorted({int(part) for part in value.split(",") if part.strip()})
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a comma-separated list of years: {value!r}") from exc
    if not years:
        raise argparse.ArgumentTypeError("at least one year is required")
    return years


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset", required=True, choices=sorted(DATASETS))
    parser.add_argument("--years", required=True, type=parse_years, help="e.g. 2018,2022")
    parser.add_argument("--raw-root", required=True, type=Path)
    parser.add_argument("--keep-versions", type=int, default=KEEP_VERSIONS)
    args = parser.parse_args(argv)

    # One year failing does not stop the others; the task fails at the end if any did.
    failures = []
    for year in args.years:
        try:
            result = ingest(
                DATASETS[args.dataset], year, args.raw_root, keep_versions=args.keep_versions
            )
            print(json.dumps(asdict(result)))
        except Exception as exc:
            failures.append(year)
            print(json.dumps({"dataset": args.dataset, "year": year, "error": repr(exc)}))
    if failures:
        raise RuntimeError(f"{args.dataset}: failed for years {failures}")
    # No sys.exit on success: Databricks treats any SystemExit as a failed task.


if __name__ == "__main__":
    main()
