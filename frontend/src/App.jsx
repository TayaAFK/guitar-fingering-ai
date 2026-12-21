import { useEffect, useRef, useState } from 'react'
import { uploadVideo, uploadVideoUrl, getStatus, getNotes, downloadResult } from './api.js'
import { validateFile, MAX_SIZE_MB } from './validate.js'
import {
  CloudUploadIcon, ScanIcon, NoteIcon, NotesIcon,
  CheckBadge, PlayBadge, ClockBadge, SpinnerIcon,
  CrossCircleIcon, DownloadIcon, UploadArrowIcon, FretsIcon,
} from './icons.jsx'
import './styles.css'

const POLL_MS = 1500
const MAX_POLL_FAILS = 3

const STEPS = [
  { label: 'Загрузка видео', Icon: CloudUploadIcon },
  { label: 'Ожидание в очереди', Icon: ScanIcon },
  { label: 'Извлечение звука', Icon: NoteIcon },
  { label: 'Анализ звука и видео', Icon: NotesIcon },
  { label: 'Подбор струн и ладов', Icon: FretsIcon },
]

// По ссылке браузер ничего не отправляет: сначала очередь, потом сервер скачивает видео.
const URL_STEPS = [STEPS[1], { label: 'Скачивание видео', Icon: DownloadIcon }, ...STEPS.slice(2)]

const BADGES = { done: CheckBadge, current: PlayBadge, waiting: ClockBadge }
const STATUS_TEXT = { done: 'выполнено', current: 'выполняется', waiting: 'ожидает' }

export default function App() {
  const [s, setS] = useState({ phase: 'idle' })
  const [downloadError, setDownloadError] = useState(null)
  const [downloading, setDownloading] = useState(false)
  const [neckSide, setNeckSide] = useState('left') // где гриф на видео: 'left' | 'right' (уходит на backend как head_side)
  const [link, setLink] = useState('')
  const [sendingLink, setSendingLink] = useState(false)
  const runId = useRef(0)

  async function handleLink() {
    let url = link.trim()
    if (!url) return
    if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(url)) url = `https://${url}`

    const run = ++runId.current
    setDownloadError(null)
    setSendingLink(true)
    try {
      const { taskId } = await uploadVideoUrl(url, neckSide)
      if (run !== runId.current) return
      setS({ phase: 'processing', taskId, stage: 0, baseName: 'result', fromUrl: true })
    } catch (e) {
      if (run !== runId.current) return
      setS({ phase: 'error', error: { title: 'Не удалось загрузить по ссылке', text: e.message } })
    } finally {
      setSendingLink(false)
    }
  }

  async function handleFile(file) {
    const run = ++runId.current
    setDownloadError(null)

    const problem = validateFile(file)
    if (problem) {
      setS({ phase: 'error', error: problem })
      return
    }

    const baseName = file.name.replace(/\.[^.]+$/, '') || 'result'
    setS({ phase: 'uploading', progress: 0, baseName })
    try {
      const { taskId } = await uploadVideo(file, (progress) => {
        if (run === runId.current) setS((p) => (p.phase === 'uploading' ? { ...p, progress } : p))
      }, neckSide)
      if (run !== runId.current) return
      setS({ phase: 'processing', taskId, stage: 1, baseName })
    } catch (e) {
      if (run !== runId.current) return
      setS({ phase: 'error', error: { title: 'Не удалось загрузить видео', text: e.message } })
    }
  }

  useEffect(() => {
    if (s.phase !== 'processing') return
    const { taskId, baseName } = s
    let stopped = false
    let timer
    let fails = 0

    const tick = async () => {
      try {
        const st = await getStatus(taskId)
        if (stopped) return
        fails = 0
        if (st.status === 'done') {
          let notes = null
          try { notes = await getNotes(taskId) } catch { /* без таблицы тоже можно скачать .mid */ }
          if (stopped) return
          // для ссылки название ролика присылает backend
          const name = st.filename?.replace(/\.[^.]+$/, '') || baseName
          setS({ phase: 'done', taskId, baseName: name, notes })
        } else if (st.status === 'error') {
          setS({
            phase: 'error',
            error: {
              title: 'Не удалось обработать видео',
              text: st.message || 'Что-то пошло не так на сервере. Попробуйте загрузить другой файл.',
            },
          })
        } else {
          setS((p) => (p.phase === 'processing' ? { ...p, stage: st.stage } : p))
          timer = setTimeout(tick, POLL_MS)
        }
      } catch (e) {
        if (stopped) return
        if (++fails >= MAX_POLL_FAILS) {
          setS({ phase: 'error', error: { title: 'Не удалось получить результат', text: e.message } })
        } else {
          timer = setTimeout(tick, POLL_MS)
        }
      }
    }
    tick()
    return () => {
      stopped = true
      clearTimeout(timer)
    }
  }, [s.phase, s.taskId])

  async function handleDownload() {
    setDownloadError(null)
    setDownloading(true)
    try {
      await downloadResult(s.taskId, `${s.baseName}.mid`)
    } catch (e) {
      setDownloadError(e.message)
    } finally {
      setDownloading(false)
    }
  }

  function reset() {
    runId.current++
    setLink('')
    setDownloadError(null)
    setS({ phase: 'idle' })
  }

  return (
    <main className="page">

      {(s.phase === 'idle' || s.phase === 'error') && (
        <UploadScreen
          error={s.phase === 'error' ? s.error : null}
          onFile={handleFile}
          neckSide={neckSide}
          onNeckSide={setNeckSide}
          link={link}
          onLink={setLink}
          onSubmitLink={handleLink}
          sendingLink={sendingLink}
        />
      )}
      {(s.phase === 'uploading' || s.phase === 'processing') && <ProgressScreen s={s} />}
      {s.phase === 'done' && (
        <ResultScreen
          s={s}
          onDownload={handleDownload}
          downloading={downloading}
          downloadError={downloadError}
          onReset={reset}
        />
      )}
    </main>
  )
}


function UploadScreen({ error, onFile, neckSide, onNeckSide, link, onLink, onSubmitLink, sendingLink }) {
  const inputRef = useRef(null)
  const [dragging, setDragging] = useState(false)

  const pick = (files) => {
    if (files && files[0]) onFile(files[0])
  }

  return (
    <section className="screen">
      {error ? (
        <div className="error-banner" role="alert">
          <CrossCircleIcon className="error-banner__icon" />
          <p className="error-banner__text">
            <strong>{error.title}</strong>
            <span>{error.text}</span>
          </p>
        </div>
      ) : (
        <h1 className="title">Загрузите видео с устройства или по ссылке:</h1>
      )}

      <div
        className={`dropzone${dragging ? ' dropzone--drag' : ''}`}
        role="button"
        tabIndex={0}
        onClick={() => inputRef.current?.click()}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            inputRef.current?.click()
          }
        }}
        onDragOver={(e) => {
          e.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDragging(false)
          pick(e.dataTransfer.files)
        }}
      >
        <UploadArrowIcon className="dropzone__icon" />
        <p className="dropzone__text">Перетащите файл сюда или нажмите, чтобы загрузить с устройства (mp4, mov)</p>
        <p className="dropzone__hint">Максимальный размер файла: {MAX_SIZE_MB} МБ</p>
        <input
          ref={inputRef}
          type="file"
          accept=".mp4,.mov,video/mp4,video/quicktime"
          hidden
          onChange={(e) => {
            pick(e.target.files)
            e.target.value = ''
          }}
        />
      </div>

      <form
        className="link-form"
        onSubmit={(e) => {
          e.preventDefault()
          onSubmitLink()
        }}
      >
        <input
          className="link-form__input"
          type="text"
          inputMode="url"
          value={link}
          onChange={(e) => onLink(e.target.value)}
          placeholder="Ссылка на YouTube, RuTube или VK"
          aria-label="Ссылка на видео"
        />
        <button className="link-form__button" type="submit" disabled={sendingLink || !link.trim()}>
          {sendingLink ? 'Отправляем...' : 'Загрузить по ссылке'}
        </button>
      </form>

      <NeckSwitch value={neckSide} onChange={onNeckSide} />
    </section>
  )
}


// Переключатель «гриф слева / справа». Пока без функционала: значение хранится в App и никуда не отправляется.
const NECK_OPTIONS = [
  { value: 'left', label: 'Слева' },
  { value: 'right', label: 'Справа' },
]

function NeckSwitch({ value, onChange }) {
  const onKeyDown = (e) => {
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault()
      onChange(e.key === 'ArrowLeft' ? 'left' : 'right')
    }
  }

  return (
    <div className="neck-switch" role="radiogroup" aria-label="Где находится гриф на видео" data-side={value}>
      <span className="neck-switch__label">Гриф на видео:</span>
      <div className="neck-switch__track" onKeyDown={onKeyDown}>
        <span className="neck-switch__thumb" aria-hidden="true" />
        {NECK_OPTIONS.map((o) => (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={value === o.value}
            tabIndex={value === o.value ? 0 : -1}
            className="neck-switch__option"
            onClick={() => onChange(o.value)}
          >
            {o.label}
          </button>
        ))}
      </div>
    </div>
  )
}


function ProgressScreen({ s }) {
  const current = s.phase === 'uploading' ? 0 : s.stage
  const uploading = s.phase === 'uploading'
  const steps = s.fromUrl ? URL_STEPS : STEPS
  const downloadingSource = s.fromUrl && current === 1

  return (
    <section className="screen screen--progress">
      <h1 className="title" role="status">
        {uploading
          ? 'Загружаем видео, подождите...'
          : downloadingSource
            ? 'Скачиваем видео по ссылке, подождите...'
            : 'Ваш файл обрабатывается, подождите...'}
      </h1>

      <ol className="steps">
        {steps.map((step, i) => {
          const status = i < current ? 'done' : i === current ? 'current' : 'waiting'
          const Badge = BADGES[status]
          return (
            <li key={step.label} className={`step step--${status}`} aria-current={status === 'current' ? 'step' : undefined}>
              <div className="step__icon">
                <step.Icon />
                <span className="step__badge"><Badge /></span>
              </div>
              <span className="step__label">
                {step.label}
                <span className="visually-hidden"> — {STATUS_TEXT[status]}</span>
              </span>
            </li>
          )
        })}
      </ol>

      {uploading ? (
        <div className="upload-progress">
          <div
            className="upload-progress__bar"
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={s.progress}
            aria-label="Загрузка видео"
          >
            <div className="upload-progress__fill" style={{ width: `${s.progress}%` }} />
          </div>
          <span className="upload-progress__value">{s.progress}%</span>
        </div>
      ) : (
        <SpinnerIcon className="spinner" />
      )}
    </section>
  )
}


const INSTRUMENT_NAMES = {
  acoustic: 'акустическая гитара',
  classical: 'классическая гитара',
  electric: 'электрогитара',
  bass: 'бас-гитара',
}
const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
const noteName = (pitch) => `${NOTE_NAMES[pitch % 12]}${Math.floor(pitch / 12) - 1}`
const MAX_ROWS = 300

function ResultScreen({ s, onDownload, downloading, downloadError, onReset }) {
  const doc = s.notes
  const notes = doc?.notes ?? []
  const withPosition = notes.filter((n) => n.string != null).length
  const inst = doc?.instrument
  const vision = doc?.modules?.vision?.status
  const facts = [
    inst && `Инструмент: ${INSTRUMENT_NAMES[inst.type] || inst.type} (${Math.round(inst.confidence * 100)}%)`,
    doc && `Нот: ${notes.length}`,
  ].filter(Boolean)

  const hints = []
  if (doc && !inst) hints.push('Тип гитары не определён (модуль недоступен): в MIDI выбран звук акустической гитары.')
  if (doc && vision !== 'ok') hints.push('Положение пальцев по видео не распознано: струны и лады подобраны только по звуку и могут быть неточными.')
  if (doc && notes.length === 0) hints.push('Ноты в записи не найдены. Проверьте, что в видео слышна гитара.')

  return (
    <section className="screen">
      <h1 className="title title--result" role="status">Результат готов!</h1>

      {facts.length > 0 && (
        <ul className="facts">
          {facts.map((f) => (
            <li key={f} className="fact">{f}</li>
          ))}
        </ul>
      )}

      {hints.map((h) => (
        <p key={h} className="hint">{h}</p>
      ))}

      {notes.length > 0 && (
        <div className="notes" tabIndex={0} aria-label="Таблица нот">
          <table className="notes__table">
            <thead>
              <tr><th>Время, с</th><th>Нота</th><th>Струна</th><th>Лад</th></tr>
            </thead>
            <tbody>
              {notes.slice(0, MAX_ROWS).map((n, i) => (
                <tr key={i} className={n.string == null ? 'notes__row--none' : undefined}>
                  <td>{n.start.toFixed(2)}</td>
                  <td>{noteName(n.pitch)}</td>
                  <td>{n.string ?? '—'}</td>
                  <td>{n.fret ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {notes.length > MAX_ROWS && <p className="notes__more">Показаны первые {MAX_ROWS} из {notes.length}. Полный список — в .mid</p>}
        </div>
      )}
      {notes.length > 0 && withPosition < notes.length && (
        <p className="hint">Для {notes.length - withPosition} нот струну и лад определить нельзя: высота вне диапазона инструмента.</p>
      )}

      <div className="actions">
        <button className="btn btn--primary" onClick={onDownload} disabled={downloading}>
          <span>{downloading ? 'Скачиваем...' : 'Скачать .mid'}</span>
          <DownloadIcon className="btn__icon" />
        </button>
        <button className="btn btn--secondary" onClick={onReset}>Загрузить другой файл</button>
        {downloadError && <p className="inline-error" role="alert">{downloadError}</p>}
      </div>
    </section>
  )
}
