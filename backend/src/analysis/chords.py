NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

CHORD_TEMPLATES = {
    "": {0, 4, 7},
    "m": {0, 3, 7},
    "5": {0, 7},
    "7": {0, 4, 7, 10},
    "m7": {0, 3, 7, 10},
    "maj7": {0, 4, 7, 11},
    "dim": {0, 3, 6},
    "aug": {0, 4, 8},
    "sus2": {0, 2, 7},
    "sus4": {0, 5, 7},
    "6": {0, 4, 7, 9},
    "m6": {0, 3, 7, 9},
    "add9": {0, 2, 4, 7},
}

QUALITY_NAMES = {
    "": "major",
    "m": "minor",
    "5": "power",
    "7": "dominant7",
    "m7": "minor7",
    "maj7": "major7",
    "dim": "diminished",
    "aug": "augmented",
    "sus2": "sus2",
    "sus4": "sus4",
    "6": "sixth",
    "m6": "minor6",
    "add9": "add9",
}


def _cluster_notes(notes, onset_window):
    ordered = sorted(notes, key=lambda n: (float(n["start"]), int(n["pitch"])))
    clusters = []
    current = []
    start = None
    for note in ordered:
        note_start = float(note["start"])
        if current and note_start - start > onset_window:
            clusters.append(current)
            current = []
            start = None
        if not current:
            start = note_start
        current.append(note)
    if current:
        clusters.append(current)
    return clusters


def _match_chord(pitches, bass_pc):
    pitch_classes = {int(pitch) % 12 for pitch in pitches}
    best = None
    for index, (suffix, intervals) in enumerate(CHORD_TEMPLATES.items()):
        for root in range(12):
            if root not in pitch_classes:
                continue
            target = {(root + interval) % 12 for interval in intervals}
            matched = len(pitch_classes & target)
            score = 2 * matched / (len(pitch_classes) + len(target))
            key = (round(score, 6), matched, root == bass_pc, -len(target), -index)
            if best is None or key > best[0]:
                best = (key, score, root, suffix)
    return best


def detect_chords(notes, onset_window=0.09):
    chords = []
    clusters = _cluster_notes(notes, onset_window)
    for index, cluster in enumerate(clusters, 1):
        pitches = [int(note["pitch"]) for note in cluster]
        pitch_classes = {pitch % 12 for pitch in pitches}
        bass_pc = min(pitches) % 12
        bass_name = NOTE_NAMES[bass_pc]
        if len(pitch_classes) == 1:
            root_name = NOTE_NAMES[next(iter(pitch_classes))]
            quality = "octave" if len(pitches) > 1 else "single"
            name = root_name
            is_chord = False
        else:
            match = _match_chord(pitches, bass_pc)
            accepted = match is not None and match[1] >= 0.75
            if accepted:
                _, _, root, suffix = match
                if len(pitch_classes) == 2:
                    accepted = suffix == "5" or root == bass_pc
            if accepted:
                root_name = NOTE_NAMES[root]
                quality = QUALITY_NAMES[suffix]
                name = root_name + suffix
                if bass_pc != root:
                    name += "/" + bass_name
            else:
                root_name = None
                quality = "unknown"
                name = None
            is_chord = True
        chords.append({
            "index": index,
            "start": round(min(float(note["start"]) for note in cluster), 3),
            "end": round(max(float(note["end"]) for note in cluster), 3),
            "name": name,
            "quality": quality,
            "root": root_name,
            "bass": bass_name,
            "is_chord": is_chord,
            "notes": [
                {
                    "pitch": int(note["pitch"]),
                    "string": note.get("string"),
                    "fret": note.get("fret"),
                }
                for note in cluster
            ],
        })
    return chords


def _chord_identity(chord):
    if chord["name"]:
        return chord["name"]
    return tuple(sorted({int(note["pitch"]) % 12 for note in chord["notes"]}))


def chord_statistics(chords, notes=None):
    chord_events = [chord for chord in chords if chord["is_chord"]]
    change_count = sum(
        _chord_identity(chord_events[i]) != _chord_identity(chord_events[i - 1])
        for i in range(1, len(chord_events))
    )
    if notes:
        active_duration = max(float(n["end"]) for n in notes) - min(float(n["start"]) for n in notes)
    elif chords:
        active_duration = max(chord["end"] for chord in chords) - min(chord["start"] for chord in chords)
    else:
        active_duration = 0.0
    changes_per_min = change_count / (active_duration / 60.0) if active_duration > 0 else 0.0
    avg_duration = (
        sum(chord["end"] - chord["start"] for chord in chord_events) / len(chord_events)
        if chord_events else 0.0
    )
    return {
        "chord_count": len(chord_events),
        "change_count": change_count,
        "chord_changes_per_min": round(changes_per_min, 2),
        "avg_chord_duration_sec": round(avg_duration, 2),
    }
