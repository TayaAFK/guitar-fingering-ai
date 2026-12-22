import pytest

from src.analysis.chords import chord_statistics, detect_chords
from src.analysis.rhythm import estimate_rhythm


def _note(pitch, start, end=None, string=None, fret=None):
    return {
        "pitch": pitch,
        "start": start,
        "end": start + 0.3 if end is None else end,
        "string": string,
        "fret": fret,
    }


def test_detect_chords_names_and_strum():
    notes = [
        _note(48, 0.00, string=5, fret=3),
        _note(52, 0.04, string=4, fret=2),
        _note(55, 0.05, string=3, fret=0),
        _note(43, 1.00, string=6, fret=3),
        _note(47, 1.03, string=5, fret=2),
        _note(50, 1.05, string=4, fret=0),
        _note(45, 2.00, string=5, fret=0),
        _note(48, 2.02, string=4, fret=2),
        _note(52, 2.04, string=3, fret=2),
    ]
    chords = detect_chords(notes)
    assert [c["name"] for c in chords] == ["C", "G", "Am"]
    assert [c["quality"] for c in chords] == ["major", "major", "minor"]
    assert all(c["is_chord"] for c in chords)
    assert chords[0]["notes"][0] == {"pitch": 48, "string": 5, "fret": 3}
    assert chords[0]["index"] == 1


def test_detect_chords_power_chord_and_single_note():
    notes = [
        _note(40, 0.0),
        _note(47, 0.02),
        _note(64, 1.0),
    ]
    chords = detect_chords(notes)
    assert chords[0]["name"] == "E5"
    assert chords[0]["quality"] == "power"
    assert chords[0]["is_chord"] is True
    assert chords[1]["name"] == "E"
    assert chords[1]["quality"] == "single"
    assert chords[1]["is_chord"] is False


def test_detect_chords_octave_and_unknown():
    notes = [
        _note(48, 0.0),
        _note(60, 0.01),
        _note(61, 1.0),
        _note(62, 1.01),
    ]
    chords = detect_chords(notes)
    assert chords[0]["name"] == "C"
    assert chords[0]["quality"] == "octave"
    assert chords[0]["is_chord"] is False
    assert chords[1]["name"] is None
    assert chords[1]["quality"] == "unknown"
    assert chords[1]["is_chord"] is True


def test_chord_statistics_counts_changes():
    notes = [
        _note(48, 0.0, 0.5),
        _note(52, 0.0, 0.5),
        _note(55, 0.0, 0.5),
        _note(48, 1.0, 1.5),
        _note(52, 1.0, 1.5),
        _note(55, 1.0, 1.5),
        _note(43, 2.0, 2.5),
        _note(47, 2.0, 2.5),
        _note(50, 2.0, 2.5),
    ]
    chords = detect_chords(notes)
    stats = chord_statistics(chords, notes)
    assert stats["chord_count"] == 3
    assert stats["change_count"] == 1
    assert stats["chord_changes_per_min"] == pytest.approx(24.0, abs=0.1)
    assert stats["avg_chord_duration_sec"] == pytest.approx(0.5, abs=0.01)


def test_estimate_rhythm_regular_onsets():
    notes = [_note(60, i * 0.6) for i in range(16)]
    rhythm = estimate_rhythm(notes)
    assert rhythm["tempo_bpm"] == pytest.approx(100.0, abs=1.0)
    assert rhythm["time_signature"] == "4/4"
    assert rhythm["source"] == "onset_autocorrelation"


def test_estimate_rhythm_fallback():
    assert estimate_rhythm([]) == {
        "tempo_bpm": 120.0, "time_signature": "4/4", "source": "default"
    }
    notes = [_note(60, 0.0), _note(62, 0.5)]
    assert estimate_rhythm(notes)["source"] == "default"
