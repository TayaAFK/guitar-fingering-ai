import asyncio
import json
import random
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pretty_midi

from src.domain.models import Task, TaskStatus
from src.media.modules import SideModule
from src.media.pool import ProcessRunner
from src.media.transcriber import Transcriber
from src.repositories.in_memory import InMemoryTaskRepository
from src.services.processor import MidiTaskProcessor
from src.storage.files import TaskFiles
from tests import stubs
from tests.test_fusion import TRUTH, _fake_vision

OK = (True, "ok")


class FakeTranscriber(Transcriber):

    async def transcribe(self, audio_path, midi_path):
        ev = [(g["start"], g["start"] + 0.5, g["pitch"], 0.8) for g in TRUTH]
        ev += [(g["start"] + 0.01, g["start"] + 0.5, g["pitch"] + 7, 0.8) for g in TRUTH if g["fret"] > 0]
        return ev

    def close(self):
        pass


def _vision(video, vision_dir, head, step):
    return _fake_vision(TRUTH, 0.2, random.Random(3))


def test_background_notes_removed_from_midi(monkeypatch):
    async def run(note_filter):
        root = Path(tempfile.mkdtemp())
        files, repo = TaskFiles(root), InMemoryTaskRepository()
        files.create("t")
        files.input_path("t").write_bytes(b"x")
        files.audio_path("t").write_bytes(b"x")
        await repo.add(Task(id="t", filename="a.mp4", status=TaskStatus.QUEUED,
                            created_at=datetime.now(timezone.utc), head_side="left",
                            content_type="video/mp4", size_bytes=1))
        import src.services.processor as pr

        async def fake_extract(*a, **k):
            return None

        monkeypatch.setattr(pr, "extract_audio", fake_extract)
        monkeypatch.setattr(files, "remove_intermediate", lambda t: None)
        vis = SideModule("vision", ProcessRunner(1), _vision, lambda v, h: (str(v), "d", h, 2), 60, OK)
        proc = MidiTaskProcessor(repo, files, FakeTranscriber(), 60, None, vis, note_filter=note_filter)
        await proc.process("t")
        midi = pretty_midi.PrettyMIDI(str(files.result_path("t")))
        doc = json.loads(files.notes_path("t").read_text())
        vis.close()
        shutil.rmtree(root, ignore_errors=True)
        return midi.instruments[0].notes, doc, midi

    n_off, _, _ = asyncio.run(run(None))
    n_on, doc, midi = asyncio.run(run({}))
    assert len(n_off) == len(TRUTH) + sum(g["fret"] > 0 for g in TRUTH)
    assert len(n_on) < len(n_off)
    assert len(n_on) >= len(TRUTH) - 1
    assert doc["filtering"]["dropped_by_vision"] > 0
    assert {"chords", "chord_stats", "rhythm"} <= doc.keys()
    assert midi.time_signature_changes[0].numerator == 4
    assert midi.time_signature_changes[0].denominator == 4
    assert midi.get_tempo_changes()[1][0] == doc["rhythm"]["tempo_bpm"]
