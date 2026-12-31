import argparse
import io
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

from elections.extract.tse import (
    DATASETS,
    FINGERPRINT_VERSION,
    MANIFEST,
    IngestResult,
    TseDataset,
    download,
    extract_zip,
    fingerprint,
    ingest,
    main,
    parse_years,
)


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
YEAR_DIR = "tse/consulta_cand/year=2022"
ZIP = "consulta_cand_2022.zip"


def _ingest_versions(tmp_path, contents, keep_versions=3):
    """Ingest one distinct payload per content, one day apart; returns the results."""
    results = []
    for day, content in enumerate(contents, start=1):
        payload = _zip_bytes({"a.csv": content, "leiame.pdf": b"%PDF"})
        stamp = datetime(2027, 1, day, tzinfo=UTC)
        results.append(
            ingest(
                DATASET,
                2022,
                tmp_path,
                opener=_opener_for(payload),
                now=_clock(stamp),
                keep_versions=keep_versions,
            )
        )
    return results


def _names(folder: Path) -> set[str]:
    return {f.name for f in folder.iterdir()}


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


def test_version_without_manifest_is_ignored_and_removed(tmp_path):
    payload = _zip_bytes({"a.csv": b"x"})
    incomplete = tmp_path / "tse/consulta_cand/year=2022/version=20261229T000000Z-deadbeef"
    incomplete.mkdir(parents=True)
    (incomplete / "a.csv").write_bytes(b"partial")

    result = ingest(DATASET, 2022, tmp_path, opener=_opener_for(payload), now=_clock(T1))

    assert result.status == "new"
    assert result.removed == [incomplete.name]
    assert not incomplete.exists()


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


def test_every_version_keeps_its_zip(tmp_path):
    payload = _zip_bytes({"a.csv": b"x"})

    result = ingest(DATASET, 2022, tmp_path, opener=_opener_for(payload), now=_clock(T1))

    version_dir = Path(result.version_dir)
    assert (version_dir / ZIP).read_bytes() == payload
    assert json.loads((version_dir / MANIFEST).read_text())["zip"] == ZIP


def test_only_the_latest_version_stays_extracted(tmp_path):
    first, second = _ingest_versions(tmp_path, [b"x", b"y"])

    assert second.archived == [Path(first.version_dir).name]
    assert _names(Path(first.version_dir)) == {ZIP, MANIFEST}
    assert _names(Path(second.version_dir)) == {ZIP, MANIFEST, "a.csv", "leiame.pdf"}


def test_versions_beyond_retention_are_removed(tmp_path):
    results = _ingest_versions(tmp_path, [b"1", b"2", b"3", b"4"])

    kept = sorted(f.name for f in (tmp_path / YEAR_DIR).iterdir())
    assert kept == [Path(r.version_dir).name for r in results[1:]]
    assert results[-1].removed == [Path(results[0].version_dir).name]


def test_archived_version_can_be_extracted_again(tmp_path):
    first, _ = _ingest_versions(tmp_path, [b"x", b"y"])
    folder = Path(first.version_dir)

    extract_zip(folder / ZIP, folder)

    assert (folder / "a.csv").read_bytes() == b"x"


def test_unchanged_run_restores_missing_files_of_latest(tmp_path):
    payload = _zip_bytes({"a.csv": b"x"})
    first = ingest(DATASET, 2022, tmp_path, opener=_opener_for(payload), now=_clock(T1))
    (Path(first.version_dir) / "a.csv").unlink()

    second = ingest(DATASET, 2022, tmp_path, opener=_opener_for(payload), now=_clock(T2))

    assert second.status == "unchanged"
    assert (Path(first.version_dir) / "a.csv").read_bytes() == b"x"


def test_version_without_zip_is_not_archived(tmp_path):
    payload = _zip_bytes({"a.csv": b"x"})
    first = ingest(DATASET, 2022, tmp_path, opener=_opener_for(payload), now=_clock(T1))
    (Path(first.version_dir) / ZIP).unlink()  # as written before zips were kept

    newer = _zip_bytes({"a.csv": b"y"})
    second = ingest(DATASET, 2022, tmp_path, opener=_opener_for(newer), now=_clock(T2))

    assert second.archived == []
    assert "a.csv" in _names(Path(first.version_dir))


def test_keep_versions_must_be_positive(tmp_path):
    with pytest.raises(ValueError):
        _ingest_versions(tmp_path, [b"x"], keep_versions=0)


def test_parse_years_sorts_and_dedupes():
    assert parse_years(" 2022,2018 ,2022") == [2018, 2022]


@pytest.mark.parametrize("value", ["", "2018,abc", " , "])
def test_parse_years_rejects_bad_input(value):
    with pytest.raises(argparse.ArgumentTypeError):
        parse_years(value)


def test_main_ingests_every_year_and_fails_after_the_rest(tmp_path, monkeypatch, capsys):
    calls = []

    def fake_ingest(dataset, year, raw_root, keep_versions):
        calls.append(year)
        if year == 2018:
            raise ConnectionError("down")
        return IngestResult(dataset.key, year, "new", "0" * 64, "v", [], [])

    monkeypatch.setattr("elections.extract.tse.ingest", fake_ingest)

    with pytest.raises(RuntimeError, match=r"\[2018\]"):
        main(["--dataset", "consulta_cand", "--years", "2018,2022", "--raw-root", str(tmp_path)])

    assert calls == [2018, 2022]
    assert '"year": 2022' in capsys.readouterr().out


def _tse_csv(generated: str, *rows: str) -> bytes:
    header = '"DT_GERACAO";"HH_GERACAO";"ANO_ELEICAO";"DS_BEM"\n'
    day, hour = generated.split()
    body = "".join(f'"{day}";"{hour}";2022;"{row}"\n' for row in rows)
    return (header + body).encode("latin-1")


def test_fingerprint_ignores_generation_columns(tmp_path):
    a, b = tmp_path / "a.zip", tmp_path / "b.zip"
    a.write_bytes(_zip_bytes({"x_2022_AC.csv": _tse_csv("30/12/2026 03:15:16", "casa; lote")}))
    b.write_bytes(_zip_bytes({"x_2022_AC.csv": _tse_csv("31/12/2026 03:16:18", "casa; lote")}))

    assert fingerprint(a) == fingerprint(b)


@pytest.mark.parametrize(
    "other",
    [
        {"x_2022_AC.csv": _tse_csv("31/12/2026 03:16:18", "casa; lote 2")},  # data changed
        {"x_2022_AC.csv": _tse_csv("31/12/2026 03:16:18", "casa; lote", "carro")},  # row added
        {"x_2022_AP.csv": _tse_csv("30/12/2026 03:15:16", "casa; lote")},  # file renamed
        {"x_2022_AC.csv": _tse_csv("30/12/2026 03:15:16", "casa; lote"), "leiame.pdf": b"%"},
    ],
)
def test_fingerprint_changes_with_the_data(tmp_path, other):
    a, b = tmp_path / "a.zip", tmp_path / "b.zip"
    a.write_bytes(_zip_bytes({"x_2022_AC.csv": _tse_csv("30/12/2026 03:15:16", "casa; lote")}))
    b.write_bytes(_zip_bytes(other))

    assert fingerprint(a) != fingerprint(b)


def test_csv_without_generation_columns_is_hashed_whole(tmp_path):
    a, b = tmp_path / "a.zip", tmp_path / "b.zip"
    a.write_bytes(_zip_bytes({"a.csv": b'"X";"Y"\n"1";"2"\n'}))
    b.write_bytes(_zip_bytes({"a.csv": b'"X";"Y"\n"9";"2"\n'}))

    assert fingerprint(a) != fingerprint(b)


def test_daily_regeneration_is_unchanged(tmp_path):
    day1 = _zip_bytes({"x_2022_AC.csv": _tse_csv("30/12/2026 03:15:16", "casa")})
    day2 = _zip_bytes({"x_2022_AC.csv": _tse_csv("31/12/2026 03:16:18", "casa")})
    first = ingest(DATASET, 2022, tmp_path, opener=_opener_for(day1), now=_clock(T1))

    second = ingest(DATASET, 2022, tmp_path, opener=_opener_for(day2), now=_clock(T2))

    assert second.status == "unchanged"
    assert second.version_dir == first.version_dir
    manifest = json.loads((Path(first.version_dir) / MANIFEST).read_text())
    assert manifest["fingerprint_version"] == FINGERPRINT_VERSION
    assert manifest["fingerprint"] == fingerprint(Path(first.version_dir) / ZIP)


def test_manifest_without_fingerprint_is_compared_through_its_zip(tmp_path):
    day1 = _zip_bytes({"x_2022_AC.csv": _tse_csv("30/12/2026 03:15:16", "casa")})
    day2 = _zip_bytes({"x_2022_AC.csv": _tse_csv("31/12/2026 03:16:18", "casa")})
    first = ingest(DATASET, 2022, tmp_path, opener=_opener_for(day1), now=_clock(T1))
    manifest_path = Path(first.version_dir) / MANIFEST
    legacy = json.loads(manifest_path.read_text())
    del legacy["fingerprint"], legacy["fingerprint_version"]  # as written before fingerprints
    manifest_path.write_text(json.dumps(legacy))

    second = ingest(DATASET, 2022, tmp_path, opener=_opener_for(day2), now=_clock(T2))

    assert second.status == "unchanged"


def test_fingerprint_ignores_row_order_but_not_duplicates(tmp_path):
    a, b, c = tmp_path / "a.zip", tmp_path / "b.zip", tmp_path / "c.zip"
    a.write_bytes(_zip_bytes({"x_2022_AC.csv": _tse_csv("30/12/2026 03:15:16", "casa", "carro")}))
    b.write_bytes(_zip_bytes({"x_2022_AC.csv": _tse_csv("31/12/2026 03:16:18", "carro", "casa")}))
    c.write_bytes(
        _zip_bytes({"x_2022_AC.csv": _tse_csv("31/12/2026 03:16:18", "carro", "casa", "casa")})
    )

    assert fingerprint(a) == fingerprint(b)
    assert fingerprint(a) != fingerprint(c)
