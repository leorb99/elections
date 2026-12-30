import io
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

from elections.extract.tse import DATASETS, MANIFEST, TseDataset, download, ingest


def _zip_bytes(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def _opener_for(payload: bytes):
    def opener(url, timeout):
        return io.BytesIO(payload)

    return opener


def _clock(*stamps):
    it = iter(stamps)
    return lambda: next(it)


DATASET = TseDataset("consulta_cand", "consulta_cand")
T1 = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
T2 = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)


def test_url_follows_cdn_template():
    assert DATASETS["prestacao_de_contas_eleitorais_candidatos"].url(2022) == (
        "https://cdn.tse.jus.br/estatistica/sead/odsele/prestacao_contas/"
        "prestacao_de_contas_eleitorais_candidatos_2022.zip"
    )


def test_first_ingest_extracts_files_and_writes_manifest(tmp_path):
    payload = _zip_bytes({"consulta_cand_2022_AC.csv": b"a;b\n1;2\n", "leiame.pdf": b"%PDF"})

    result = ingest(DATASET, 2022, tmp_path, opener=_opener_for(payload), now=_clock(T1))

    assert result.status == "new"
    version_dir = (
        tmp_path / "tse/consulta_cand/year=2022" / f"version=20261230T120000Z-{result.sha256[:8]}"
    )
    assert str(version_dir) == result.version_dir
    assert (version_dir / "consulta_cand_2022_AC.csv").read_bytes() == b"a;b\n1;2\n"
    manifest = json.loads((version_dir / MANIFEST).read_text())
    assert manifest["files"] == ["consulta_cand_2022_AC.csv", "leiame.pdf"]
    assert manifest["sha256"] == result.sha256


def test_same_content_is_unchanged_and_writes_nothing(tmp_path):
    payload = _zip_bytes({"a.csv": b"x"})
    first = ingest(DATASET, 2022, tmp_path, opener=_opener_for(payload), now=_clock(T1))

    second = ingest(DATASET, 2022, tmp_path, opener=_opener_for(payload), now=_clock(T2))

    assert second.status == "unchanged"
    assert second.version_dir == first.version_dir
    assert len(list((tmp_path / "tse/consulta_cand/year=2022").iterdir())) == 1


def test_new_content_creates_a_second_version(tmp_path):
    ingest(DATASET, 2022, tmp_path, opener=_opener_for(_zip_bytes({"a.csv": b"x"})), now=_clock(T1))

    result = ingest(
        DATASET, 2022, tmp_path, opener=_opener_for(_zip_bytes({"a.csv": b"y"})), now=_clock(T2)
    )

    assert result.status == "new"
    assert len(list((tmp_path / "tse/consulta_cand/year=2022").iterdir())) == 2


def test_version_without_manifest_is_ignored(tmp_path):
    payload = _zip_bytes({"a.csv": b"x"})
    incomplete = tmp_path / "tse/consulta_cand/year=2022/version=20261229T000000Z-deadbeef"
    incomplete.mkdir(parents=True)
    (incomplete / "a.csv").write_bytes(b"partial")

    result = ingest(DATASET, 2022, tmp_path, opener=_opener_for(payload), now=_clock(T1))

    assert result.status == "new"


def test_zip_folders_are_flattened(tmp_path):
    payload = _zip_bytes({"sub/dir/a.csv": b"x", "../evil.csv": b"y"})

    result = ingest(DATASET, 2022, tmp_path, opener=_opener_for(payload), now=_clock(T1))

    manifest = json.loads((Path(result.version_dir) / MANIFEST).read_text())
    assert manifest["files"] == ["a.csv", "evil.csv"]
    assert not (tmp_path / "evil.csv").exists()


def test_download_retries_then_succeeds(tmp_path):
    calls = []

    def flaky(url, timeout):
        calls.append(url)
        if len(calls) < 3:
            raise ConnectionError("reset")
        return io.BytesIO(b"data")

    sha, size = download("https://x", tmp_path / "f", opener=flaky, sleep=lambda s: None)

    assert size == 4
    assert len(calls) == 3
    assert (tmp_path / "f").read_bytes() == b"data"
    assert len(sha) == 64


def test_download_gives_up_after_last_attempt(tmp_path):
    def broken(url, timeout):
        raise ConnectionError("down")

    with pytest.raises(ConnectionError):
        download("https://x", tmp_path / "f", opener=broken, sleep=lambda s: None)
