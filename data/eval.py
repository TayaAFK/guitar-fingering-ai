import argparse
import mir_eval
import numpy as np
import librosa
import pretty_midi

def load_midi_notes(midi_path):
    """Загружает ноты из MIDI: возвращает onset_times (сек) и midi_pitches."""
    pm = pretty_midi.PrettyMIDI(midi_path)
    onsets = []
    pitches = []
    for instrument in pm.instruments:
        for note in instrument.notes:
            onsets.append(note.start)
            pitches.append(note.pitch)
            
    if not onsets:
        return np.array([]), np.array([])
        
    onsets = np.array(onsets)
    pitches = np.array(pitches)
    sorted_idx = np.argsort(onsets)
    return onsets[sorted_idx], pitches[sorted_idx]

def find_alignment(ref_onsets, ref_pitches, est_onsets, est_pitches, tol=0.1):
    """Ищет постоянный сдвиг высоты (полутоны) и времени (сек), при котором больше всего нот совпадает.

    Сдвиг высоты ловит каподастр/другой строй, сдвиг времени - обрезанную тишину в начале.
    Возвращает (pitch_shift, time_shift, совпавших нот): est_pitch + pitch_shift, est_time + time_shift.
    """
    best = (0, 0.0, -1)
    for dp in range(-12, 13):
        same = ref_pitches[:, None] == est_pitches[None, :] + dp
        diffs = np.sort((ref_onsets[:, None] - est_onsets[None, :])[same])
        if len(diffs) == 0:
            continue
        hi = np.searchsorted(diffs, diffs + 2 * tol, side="right")
        counts = hi - np.arange(len(diffs))
        i = int(np.argmax(counts))
        if counts[i] > best[2]:
            best = (dp, float(diffs[i] + tol), int(counts[i]))
    return best


def evaluate(ref_path, est_path, align=False, tol=0.05):
    """Сравнивает два MIDI файла и возвращает precision, recall, f1.

    align=True: сначала подбирается постоянный сдвиг высоты и времени (см. find_alignment),
    чтобы отделить «модель ошиблась в нотах» от «всё съехало на каподастр / тишину в начале».
    """
    ref_onsets, ref_pitches = load_midi_notes(ref_path)
    est_onsets, est_pitches = load_midi_notes(est_path)
    if align and len(ref_onsets) and len(est_onsets):
        dp, dt, n = find_alignment(ref_onsets, ref_pitches, est_onsets, est_pitches)
        print(f"Сдвиг модели: {dp:+d} полутонов, {dt:+.2f} с (совпало {n} из {len(ref_onsets)} нот)")
        est_pitches = est_pitches + dp
        est_onsets = est_onsets + dt

    # Переводим MIDI-ноты (например, 60) в частоты в Гц (261.6)
    ref_freqs = librosa.midi_to_hz(ref_pitches)
    est_freqs = librosa.midi_to_hz(est_pitches)

        # mir_eval требует двумерный массив (start, end)
    # Так как offset_ratio=None, end может быть любым (просто start + 0.1)
    ref_intervals = np.column_stack((ref_onsets, ref_onsets + 0.1))
    est_intervals = np.column_stack((est_onsets, est_onsets + 0.1))

    # Теперь передаем правильные интервалы
    scores = mir_eval.transcription.precision_recall_f1_overlap(
        ref_intervals, ref_freqs, 
        est_intervals, est_freqs, 
        onset_tolerance=tol, 
        pitch_tolerance=0.5, 
        offset_ratio=None # длительности не сравниваем
    )
    return scores

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Оценка MIDI")
    parser.add_argument("--ref", required=True, help="Путь к эталонному MIDI")
    parser.add_argument("--est", required=True, help="Путь к проверяемому MIDI")
    parser.add_argument("--align", action="store_true", help="подобрать постоянный сдвиг высоты и времени")
    parser.add_argument("--tol", type=float, default=0.05, help="допуск по началу ноты, сек")
    args = parser.parse_args()

    p, r, f1, _ = evaluate(args.ref, args.est, align=args.align, tol=args.tol)
    
    print(f"Precision: {p:.4f}")
    print(f"Recall:    {r:.4f}")
    print(f"F1-score:  {f1:.4f}")