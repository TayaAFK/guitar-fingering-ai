import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import src.app as app_module
from src.app import create_app
from src.media.downloader import VideoMeta

DEMO = Path(__file__).parent / "demo.mp4"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("CLASSIFIER_ENABLED", "false")
    monkeypatch.setenv("VISION_ENABLED", "false")
    with TestClient(create_app()) as c:
        yield c


def _upload(client, name="clip.mp4", data=b"x" * 100, ctype="video/mp4", **form):
    return client.post("/upload", files={"file": (name, data, ctype)}, data=form)


def test_health_reports_modules(client):
    body = client.get("/health").json()
    assert body["modules"]["audio"]["status"] == "ok"
    assert body["modules"]["instrument"]["status"] == "disabled"


def test_wrong_extension_rejected(client):
    assert _upload(client, "clip.avi").status_code == 415
    assert _upload(client, "clip").status_code == 415


def test_extension_must_match_content_type(client):
    assert _upload(client, "clip.mov", ctype="video/mp4").status_code == 415


def test_empty_file_rejected(client):
    assert _upload(client, data=b"").status_code == 400


def test_garbage_file_gives_clear_error_not_500(client):
    r = _upload(client, data=b"this is not a video" * 50)
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "invalid_media"


def test_bad_head_side_rejected(client):
    assert _upload(client, head_side="up").status_code == 422


def test_unknown_task_is_404(client):
    for path in ("status", "result", "notes"):
        assert client.get(f"/{path}/nope").status_code == 404


def test_url_import_rejects_unknown_host(client):
    r = client.post("/upload/url", json={"url": "https://example.com/video"})
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "unsupported_source"


def test_url_import_rejects_bad_head_side(client):
    r = client.post(
        "/upload/url",
        json={"url": "https://youtu.be/abc", "head_side": "up"},
    )
    assert r.status_code == 422


def test_url_import_can_be_disabled(monkeypatch):
    monkeypatch.setenv("CLASSIFIER_ENABLED", "false")
    monkeypatch.setenv("VISION_ENABLED", "false")
    monkeypatch.setenv("URL_IMPORT_ENABLED", "false")
    with TestClient(create_app()) as c:
        r = c.post("/upload/url", json={"url": "https://youtu.be/abc"})
        assert r.status_code == 404
        assert c.get("/health").json()["modules"]["url_import"]["status"] == "disabled"


@pytest.mark.e2e
def test_url_import_runs_full_pipeline_with_fake_downloader(monkeypatch):
    class FakeDownloader:
        def available(self):
            return True, None

        async def probe(self, url):
            return VideoMeta(
                title="Imported demo",
                duration=1.0,
                is_live=False,
                filesize_approx=DEMO.stat().st_size,
                extractor="fake",
                video_id="demo",
            )

        async def download(self, url, dest, max_bytes):
            dest.write_bytes(DEMO.read_bytes())
            return dest.stat().st_size

    monkeypatch.setenv("CLASSIFIER_ENABLED", "false")
    monkeypatch.setenv("VISION_ENABLED", "false")
    monkeypatch.setattr(app_module, "build_downloader", lambda settings: FakeDownloader())

    with TestClient(create_app()) as c:
        r = c.post(
            "/upload/url",
            json={"url": "https://youtu.be/demo", "head_side": "left"},
        )
        assert r.status_code == 202, r.json()
        task_id = r.json()["task_id"]

        st = {}
        for _ in range(120):
            st = c.get(f"/status/{task_id}").json()
            if st["status"] in ("completed", "failed"):
                break
            time.sleep(1)

        assert st["status"] == "completed", st
        assert st["source_url"] == "https://youtu.be/demo"
        assert st["filename"] == "Imported demo.mp4"
        assert st["size_bytes"] == DEMO.stat().st_size

        midi = c.get(f"/result/{task_id}")
        assert midi.status_code == 200 and midi.content[:4] == b"MThd"
        notes = c.get(f"/notes/{task_id}").json()
        assert notes["notes"]


def test_duration_limit(monkeypatch):
    monkeypatch.setenv("CLASSIFIER_ENABLED", "false")
    monkeypatch.setenv("VISION_ENABLED", "false")
    monkeypatch.setenv("VIDEO_DURATION_LIMIT", "5")
    with TestClient(create_app()) as c:
        r = _upload(c, "demo.mp4", DEMO.read_bytes())
        assert r.status_code == 400 and "5 seconds" in r.json()["detail"]


@pytest.mark.e2e
def test_full_pipeline_returns_midi_and_notes(client):
    r = _upload(client, "demo.mp4", DEMO.read_bytes(), head_side="left")
    assert r.status_code == 202
    task_id = r.json()["task_id"]

    for _ in range(120):
        st = client.get(f"/status/{task_id}").json()
        if st["status"] in ("completed", "failed"):
            break
        time.sleep(2)
    assert st["status"] == "completed", st

    midi = client.get(f"/result/{task_id}")
    assert midi.status_code == 200 and midi.content[:4] == b"MThd"

    doc = client.get(f"/notes/{task_id}").json()
    assert doc["notes"], "ноты не найдены"
    assert {"pitch", "start", "end", "string", "fret", "confidence", "method"} <= doc["notes"][0].keys()
    assert {"chords", "chord_stats", "rhythm"} <= doc.keys()
    assert doc["modules"]["audio"]["status"] == "ok"
    assert doc["modules"]["vision"]["status"] == "disabled"
