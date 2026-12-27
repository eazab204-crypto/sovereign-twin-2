"""Download integrity: containment, sanitisation, completion and hashes."""

from __future__ import annotations

from pathlib import Path

import pytest

from sovereign_twin.browser.downloads import (
    DownloadRejected,
    MAX_BYTES,
    containment_path,
    sanitize_name,
    save,
)


class FakeDownload:
    def __init__(self, path: Path | None, name: str = "report.txt", failure: str | None = None):
        self._path = path
        self.suggested_filename = name
        self._failure = failure

    def failure(self) -> str | None:
        return self._failure

    def path(self) -> str | None:
        return None if self._path is None else str(self._path)


def test_a_directory_component_is_discarded():
    stored, notes = sanitize_name("..\\..\\evil.txt")
    assert stored == "evil.txt"
    assert any("directory" in note for note in notes)


def test_a_reserved_device_name_is_neutralised():
    for name in ("CON", "con.txt", "LPT1.log"):
        stored, _ = sanitize_name(name)
        assert not stored.split(".")[0].upper() in {"CON", "LPT1"}


def test_control_characters_are_replaced():
    stored, _ = sanitize_name("re\x00port\x1f.txt")
    assert "\x00" not in stored and "\x1f" not in stored


def test_an_empty_name_becomes_a_download():
    stored, _ = sanitize_name("")
    assert stored == "download"


def test_a_long_stem_is_truncated():
    stored, notes = sanitize_name("a" * 400 + ".txt")
    assert len(stored) < 200 and stored.endswith(".txt")
    assert any("truncated" in note for note in notes)


def test_a_path_that_escapes_the_root_is_refused(tmp_path):
    with pytest.raises(DownloadRejected):
        containment_path(tmp_path, "../outside.txt")


def test_a_completed_download_is_stored_with_its_hash(tmp_path):
    source = tmp_path / "source.bin"
    source.write_bytes(b"payload")
    root = tmp_path / "root"
    saved = save(FakeDownload(source), root=root)
    assert saved["bytes"] == 7
    assert saved["sha256"] == __import__("hashlib").sha256(b"payload").hexdigest()
    assert Path(saved["path"]).parent == root.resolve()


def test_a_failed_download_is_refused(tmp_path):
    source = tmp_path / "source.bin"
    source.write_bytes(b"payload")
    with pytest.raises(DownloadRejected):
        save(FakeDownload(source, failure="canceled"), root=tmp_path / "root")


def test_an_oversize_download_is_refused(tmp_path):
    source = tmp_path / "big.bin"
    source.write_bytes(b"x" * 10)
    with pytest.raises(DownloadRejected):
        save(FakeDownload(source), root=tmp_path / "root", max_bytes=5)


def test_a_missing_file_is_refused(tmp_path):
    with pytest.raises(DownloadRejected):
        save(FakeDownload(tmp_path / "nope.bin"), root=tmp_path / "root")


def test_a_download_without_a_path_is_refused(tmp_path):
    with pytest.raises(DownloadRejected):
        save(FakeDownload(None), root=tmp_path / "root")
