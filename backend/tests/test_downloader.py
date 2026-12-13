import asyncio
import json

import pytest

from src.domain.errors import ProcessingError
from src.domain.models import ErrorCode
from src.media.downloader import (
    VideoMeta,
    YtDlpDownloader,
    parse_allowed_hosts,
    safe_filename,
    validate_source_url,
)

HOSTS = parse_allowed_hosts("youtube.com,youtu.be,rutube.ru,vk.com,vkvideo.ru")


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=abc",
        "https://youtu.be/abc",
        "https://m.youtube.com/watch?v=abc",
        "https://rutube.ru/video/abc/",
        "https://vk.com/video-1_2",
        "https://vkvideo.ru/video-1_2",
    ],
)
def test_known_hosts_are_allowed(url):
    assert validate_source_url(url, HOSTS) == url


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/video",
        "https://notyoutube.com/watch?v=abc",
        "https://youtube.com.evil.example/watch?v=abc",
        "ftp://youtube.com/watch?v=abc",
        "file:///etc/passwd",
        "https://user:password@youtube.com/watch?v=abc",
        "not a url",
    ],
)
def test_other_sources_are_rejected(url):
    with pytest.raises(ProcessingError) as exc:
        validate_source_url(url, HOSTS)
    assert exc.value.code is ErrorCode.UNSUPPORTED_SOURCE


def test_empty_allowlist_rejects_everything():
    with pytest.raises(ProcessingError):
        validate_source_url("https://youtu.be/abc", ())


def test_safe_filename_removes_dangerous_characters():
    name = safe_filename('  ../a/b\\c:d*e?f"g<h>i|j  ', "fallback")
    assert name.endswith(".mp4")
    assert not any(ch in name for ch in '/\\:*?"<>|')
    assert len(name) <= 204


def test_safe_filename_uses_fallback_for_empty_title():
    assert safe_filename(None, "task-id") == "task-id.mp4"
    assert safe_filename("   ", "task-id") == "task-id.mp4"


def _probe(monkeypatch, info):
    async def fake_run(self, cmd, timeout, operation):
        return json.dumps(info).encode(), b""

    monkeypatch.setattr(YtDlpDownloader, "_run", fake_run)
    return asyncio.run(YtDlpDownloader().probe("https://youtu.be/abc"))


def test_probe_reads_metadata(monkeypatch):
    meta = _probe(
        monkeypatch,
        {
            "id": "abc",
            "title": "Guitar demo",
            "duration": 61,
            "extractor": "youtube",
            "filesize_approx": 12345,
        },
    )
    assert meta == VideoMeta(
        title="Guitar demo",
        duration=61.0,
        is_live=False,
        filesize_approx=12345,
        extractor="youtube",
        video_id="abc",
    )


@pytest.mark.parametrize(
    "info",
    [
        {"_type": "playlist"},
        {"is_live": True},
        {"live_status": "is_upcoming"},
        {"live_status": "post_live"},
    ],
)
def test_probe_rejects_playlists_and_live(monkeypatch, info):
    with pytest.raises(ProcessingError) as exc:
        _probe(monkeypatch, info)
    assert exc.value.code is ErrorCode.UNSUPPORTED_SOURCE


def test_probe_rejects_broken_json(monkeypatch):
    async def fake_run(self, cmd, timeout, operation):
        return b"not json", b""

    monkeypatch.setattr(YtDlpDownloader, "_run", fake_run)
    with pytest.raises(ProcessingError) as exc:
        asyncio.run(YtDlpDownloader().probe("https://youtu.be/abc"))
    assert exc.value.code is ErrorCode.DOWNLOAD_FAILED


def test_download_moves_file_into_destination(monkeypatch, tmp_path):
    async def fake_run(self, cmd, timeout, operation):
        (tmp_path / "source.mp4").write_bytes(b"x" * 50)
        return b"", b""

    monkeypatch.setattr(YtDlpDownloader, "_run", fake_run)
    dest = tmp_path / "input.bin"
    size = asyncio.run(YtDlpDownloader().download("https://youtu.be/abc", dest, 1000))

    assert size == 50
    assert dest.read_bytes() == b"x" * 50
    assert not list(tmp_path.glob("source.*"))


def test_download_rejects_too_large_file(monkeypatch, tmp_path):
    async def fake_run(self, cmd, timeout, operation):
        (tmp_path / "source.mp4").write_bytes(b"x" * 50)
        return b"", b""

    monkeypatch.setattr(YtDlpDownloader, "_run", fake_run)
    dest = tmp_path / "input.bin"
    with pytest.raises(ProcessingError) as exc:
        asyncio.run(YtDlpDownloader().download("https://youtu.be/abc", dest, 10))

    assert exc.value.code is ErrorCode.SOURCE_TOO_LARGE
    assert not dest.exists()
    assert not list(tmp_path.glob("source.*"))


def test_download_without_output_fails(monkeypatch, tmp_path):
    async def fake_run(self, cmd, timeout, operation):
        return b"", b""

    monkeypatch.setattr(YtDlpDownloader, "_run", fake_run)
    with pytest.raises(ProcessingError) as exc:
        asyncio.run(
            YtDlpDownloader().download("https://youtu.be/abc", tmp_path / "input.bin", 1000)
        )
    assert exc.value.code is ErrorCode.DOWNLOAD_FAILED
