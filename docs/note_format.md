# Формат данных

## `GET /notes/{task_id}`

Ответ, когда задача `completed`. Для остальных состояний те же коды, что у `/result`: 404 (нет задачи или истёк срок хранения), 409 (ещё не готово), 422/500 (обработка не удалась).

```json
{
  "video": "clip.mp4",
  "instrument": {"type": "electric", "confidence": 0.87},
  "notes": [
    {"pitch": 64, "start": 1.2, "end": 1.65, "string": 1, "fret": 0,
     "confidence": 0.55, "method": "vision"}
  ],
  "chords": [
    {"index": 1, "start": 1.2, "end": 1.65, "name": "C", "quality": "major",
     "root": "C", "bass": "C", "is_chord": true,
     "notes": [{"pitch": 48, "string": 5, "fret": 3}]}
  ],
  "chord_stats": {"chord_count": 1, "change_count": 0,
                  "chord_changes_per_min": 0.0, "avg_chord_duration_sec": 0.45},
  "rhythm": {"tempo_bpm": 96.0, "time_signature": "4/4", "source": "onset_autocorrelation"},
  "filtering": {"input": 120, "kept": 71, "vision_reliable": true, "vision_coverage": 0.82,
                "dropped_out_of_range": 3, "dropped_low_confidence": 6,
                "dropped_by_vision": 38, "dropped_unseen": 2},
  "modules": {
    "audio":      {"status": "ok"},
    "instrument": {"status": "ok"},
    "vision":     {"status": "ok", "frames": 450, "neck_found_pct": 92, "hand_found_pct": 71}
  }
}
```

| Поле | Значение |
|---|---|
| `instrument` | `null`, если классификатор недоступен или упал. Типы: `acoustic`, `classical`, `electric`, `bass` |
| `pitch` | номер ноты MIDI (60 = C4) |
| `start`, `end` | секунды от начала видео |
| `string` | 1 — самая тонкая (e4), 6 — самая толстая (E2); у баса 1 = G2, 4 = E1. `null`, если нота вне диапазона инструмента |
| `fret` | 0 — открытая струна; `null` вместе со `string` |
| `confidence` | 0..1, см. ниже |
| `method` | как выбраны струна и лад (см. ниже) |
| `chords` | упорядоченные по времени события: `start`, `end`, `name`, `quality`, `root`, `bass`, `is_chord`, `notes` (`pitch`, `string`, `fret`). Аккорд — группа нот с началом в окне 90 мс и минимум двумя разными классами высот; для одиночных нот и октав `is_chord = false` |
| `chord_stats` | `chord_count` — число аккордовых событий, `change_count` — число смен аккорда, `chord_changes_per_min` — частота смен в минуту, `avg_chord_duration_sec` — средняя длительность аккорда |
| `rhythm` | `tempo_bpm` — оценка темпа по онсетам нот (автокорреляция), `time_signature` — размер (по умолчанию `4/4`), `source` — `onset_autocorrelation` или `default` (120 BPM при малом числе нот) |
| `modules.*.status` | `ok`, `disabled` (выключен в настройках), `unavailable` (нет зависимостей или моделей; причина в `reason`), `failed` или `timeout` (`reason`) |

### Сдвиг высоты (каподастр, строй)

Если звук выше/ниже позиций пальцев (например, каподастр на 3-м ладу), `estimate_pitch_offset` находит сдвиг по видео (`PITCH_OFFSET=auto`) или берёт его из настройки. Струна и лад ищутся для `pitch - сдвиг`. В `notes.json`: `pitch` - нотная высота (как играют пальцы), `audio_pitch` - реальный звук, `pitch_offset` - найденный сдвиг и оценки. Что пишется в `.mid`, задаёт `MIDI_WRITTEN_PITCH`.

### Фильтр нот по видео (`filter_notes`, до fusion)

Видео главнее звука. Из нот Basic Pitch остаются только те, что подтверждает видео:
1. нота вне диапазона инструмента или тише `NOTE_FILTER_MIN_CONF` - убирается;
2. если рука на грифе найдена минимум в `NOTE_FILTER_MIN_COVERAGE` кадров, нота остаётся, когда подходит открытая струна или палец стоит не дальше `NOTE_FILTER_MAX_FINGER_DIST` ладов от позиции ноты (окно: 0,25 с до начала ноты и 0,1 с после);
3. нет кадров с рукой рядом с нотой - остаётся только при уверенности ≥ `NOTE_FILTER_UNSEEN_MIN_CONF`;
4. vision недоступен или ненадёжен - работают только правила 1.

`.mid` собирается из оставшихся нот. Поле `velocity` - громкость из Basic Pitch.

### Как выбираются струна и лад (`src/fusion/fusion.py`)

Высоту ноты даёт звук (Basic Pitch). Нота обычно играется на 2–4 разных струнах, выбирается один вариант:

1. **`vision`**: ищется вариант, ближайший к кончику пальца по данным vision в окне ±0,12 с вокруг начала ноты. Открытая струна выбирается, если ни один палец не рядом.
2. **`heuristic`**: если vision нет или не нашёл руку на этих кадрах. Выбор по всей последовательности нот (алгоритм Витерби): штраф за высокие лады и за прыжки руки между нотами, две одновременные ноты не могут быть на одной струне.
3. **`unambiguous`**: у ноты единственный возможный вариант.
4. **`out_of_range`**: ноту нельзя сыграть на инструменте, `string` и `fret` равны `null`.

`confidence` = громкость ноты в Basic Pitch; при `vision` усредняется с близостью пальца к выбранной позиции; при `heuristic` уменьшается (×0,6), чтобы не выдавать догадку за уверенный результат.

## Выход модуля vision (`vision/vision/processor.py: analyze_video`)

```json
{"video": "clip.mp4", "fps": 30.0,
 "frames": [{"t": 1.2, "neck": true, "hand": true, "conf": 0.7,
             "fingers": {"index": {"fret_est": 5.2, "string_est": 2.1},
                         "middle": {...}, "ring": {...}, "pinky": {...}}}]}
```

Если гриф или рука не найдены, `neck` / `hand` равны `false`, `fingers` — `null`. Струны нумеруются так же, как выше (1 — тонкая).

## Выход классификатора (`src/instrument/classifier.py: classify_video`)

`{"type": "electric", "confidence": 0.87}`

## MIDI

Ноты из Basic Pitch; программа инструмента по типу гитары: acoustic — 25, classical — 24, electric — 27, bass — 33; если тип не определён — 25.
