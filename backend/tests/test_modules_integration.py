"""Конвейер с подключёнными модулями (на заглушках): тип гитары, vision, отказ vision."""
import time
from pathlib import Path

import pretty_midi
import pytest
from fastapi.testclient import TestClient

import src.app as app_module
from src.media import vision_runner
from src.media.modules import SideModule
from src.media.pool import ProcessRunner
from tests import stubs

DEMO = Path(__file__).parent / "demo.mp4"
OK = (True, "ok")

pytestmark = pytest.mark.e2e


def _run(monkeypatch, vision_fn):
    def fake_build(settings):
        inst = SideModule("instrument", ProcessRunner(1), stubs.fake_classify,
                          lambda v, h: (str(v), "m", 1), 60, OK)
        vis = SideModule("vision", ProcessRunner(1), vision_fn,
                         lambda v, h: (str(v), "d", h, 2), 60, OK, vision_runner.summarize)
        return inst, vis

    monkeypatch.setattr(app_module, "build_modules", fake_build)
    with TestClient(app_module.create_app()) as client:
        r = client.post("/upload", files={"file": ("demo.mp4", DEMO.read_bytes(), "video/mp4")},
                        data={"head_side": "right"})
        task_id = r.json()["task_id"]
        for _ in range(120):
            st = client.get(f"/status/{task_id}").json()
            if st["status"] in ("completed", "failed"):
                break
            time.sleep(1)
        assert st["status"] == "completed", st
        midi = client.get(f"/result/{task_id}").content
        return client.get(f"/notes/{task_id}").json(), midi


def test_instrument_and_vision_are_used(monkeypatch, tmp_path):
    doc, midi = _run(monkeypatch, stubs.fake_vision)
    assert doc["instrument"] == {"type": "electric", "confidence": 0.91}
    assert doc["modules"]["vision"]["status"] == "ok"
    assert doc["modules"]["vision"]["hand_found_pct"] == 100
    assert any(n["method"] == "vision" for n in doc["notes"])
    # MIDI получил программу электрогитары
    path = tmp_path / "r.mid"
    path.write_bytes(midi)
    assert {i.program for i in pretty_midi.PrettyMIDI(str(path)).instruments} == {27}


def test_vision_failure_does_not_fail_the_task(monkeypatch):
    doc, _ = _run(monkeypatch, stubs.broken_vision)
    assert doc["modules"]["vision"]["status"] == "failed"
    assert "boom" in doc["modules"]["vision"]["reason"]
    assert doc["instrument"]["type"] == "electric"
    assert doc["notes"] and all(n["method"] != "vision" for n in doc["notes"])
