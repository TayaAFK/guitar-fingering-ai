// Всё общение с backend — в этом файле: три функции.
//   uploadVideo(file, onProgress, headSide) -> { taskId }
//   getStatus(taskId)             -> { status, stage?, message? }
//   getNotes(taskId)              -> { instrument, notes, modules } (docs/note_format.md)
//   downloadResult(taskId, name)  -> скачивает .mid
//
// Адрес backend задаётся переменной VITE_API_URL (см. .env.example).
// Если она пустая, запросы идут на тот же адрес, откуда открыта страница:
//   • в разработке их пересылает Vite (прокси в vite.config.js);
//   • в проде страницу и API отдаёт сам backend (папка frontend/dist).

const API_URL = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '')

/* ───────────── Нормализованный ответ статуса ─────────────
   status: 'processing' | 'done' | 'error'
   stage:  номер шага на экране (индекс в STEPS из App.jsx)
   message — текст ошибки от backend
*/

/* ───────────── API backend (FastAPI) ─────────────
   POST /upload       multipart, поле "file" -> 202 { task_id, status, ... }
   GET  /status/{id}  -> { status: queued|processing|completed|failed,
                           stage: extracting_audio|transcribing|fusing|null,
                           error: { code, message } | null, ... }
   GET  /notes/{id}   -> JSON: тип гитары, ноты со струной и ладом, состояние модулей
   GET  /result/{id}  -> файл .mid. 409 — ещё не готов, 404 — не найдена или
                         истекла (результат хранится около часа), 422/500 — обработка не удалась
*/

// Статус backend -> шаг на экране (индекс в STEPS из App.jsx):
// 0 «Загрузка видео» (идёт в браузере), 1 «Ожидание в очереди» (queued),
// 2 «Извлечение звука» (extracting_audio), 3 «Анализ звука и видео» (transcribing),
// 4 «Подбор струн и ладов» (fusing).
// По ссылке первые два шага другие: 0 «Ожидание в очереди», 1 «Скачивание видео».
const STAGE_TO_STEP = { queued: 1, processing: 2, downloading: 1, extracting_audio: 2, transcribing: 3, fusing: 4 }

// Коды ошибок обработки (ErrorCode в backend) -> понятный текст.
const ERROR_TEXTS = {
  invalid_media: 'Файл повреждён или это не видео. Попробуйте другой файл.',
  no_audio_track: 'В видео нет звуковой дорожки. Загрузите ролик со звуком.',
  timeout: 'Обработка заняла слишком много времени. Попробуйте более короткое видео.',
  audio_extraction_failed: 'Не удалось достать звук из видео. Попробуйте другой файл.',
  transcription_failed: 'Не удалось превратить звук в ноты. Попробуйте другой ролик.',
  unsupported_source: 'Этот сайт не поддерживается. Вставьте ссылку на YouTube, RuTube или VK.',
  source_unavailable: 'Видео недоступно: оно удалено, скрыто или закрыто для вашего региона.',
  source_requires_auth: 'Видео открывается только после входа на сайт. Скачайте его сами и загрузите файлом.',
  source_too_large: 'Видео больше 500 МБ. Выберите ролик поменьше.',
  video_too_long: 'Видео дольше 10 минут. Выберите ролик покороче.',
  download_failed: 'Не удалось скачать видео по ссылке. Попробуйте позже или загрузите файл.',
  download_timeout: 'Скачивание видео заняло слишком много времени. Попробуйте позже или загрузите файл.',
  internal_error: 'Ошибка на сервере. Попробуйте ещё раз позже.',
}

// Backend принимает только video/mp4 и video/quicktime, а браузер (особенно на Windows)
// иногда не заполняет тип .mov-файла — тогда подставляем его по расширению.
const MIME_BY_EXT = { mp4: 'video/mp4', mov: 'video/quicktime' }
function withMime(file) {
  if (file.type) return file
  const ext = file.name.split('.').pop().toLowerCase()
  return MIME_BY_EXT[ext] ? new File([file], file.name, { type: MIME_BY_EXT[ext] }) : file
}

function uploadErrorText(status, responseText) {
  let detail = ''
  try {
    const d = JSON.parse(responseText).detail
    detail = typeof d === 'string' ? d : (d?.message ?? '')
  } catch { /* тело не JSON — не страшно */ }

  if (status === 400) {
    if (/duration/i.test(detail)) {
      const sec = Number((detail.match(/(\d+) seconds/) || [])[1])
      return sec
        ? `Видео слишком длинное. Максимальная длительность — ${Math.max(1, Math.round(sec / 60))} мин.`
        : 'Видео слишком длинное.'
    }
    if (/empty/i.test(detail)) return 'Файл пустой. Выберите другое видео.'
    return 'Сервер не принял файл. Проверьте, что это видео в формате MP4 или MOV.'
  }
  if (status === 422) {
    let code = ''
    try { code = JSON.parse(responseText).detail?.code } catch { /* не JSON */ }
    return ERROR_TEXTS[code] || 'Файл не удалось прочитать как видео. Попробуйте другой файл.'
  }
  if (status === 413) return 'Файл слишком большой для сервера.'
  if (status === 415) return 'Этот формат не поддерживается. Загрузите файл в формате MP4 или MOV.'
  if (status === 503) return 'Сервер сейчас занят. Попробуйте ещё раз через минуту.'
  return `Сервер вернул ошибку (код ${status}). Попробуйте позже.`
}

/* ───────────── Публичные функции ───────────── */

export function uploadVideo(file, onProgress, headSide = 'left') {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `${API_URL}/upload`)
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress?.(Math.round((e.loaded / e.total) * 100))
    }
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          const taskId = JSON.parse(xhr.responseText).task_id
          if (!taskId) throw new Error('no task id')
          onProgress?.(100)
          resolve({ taskId: String(taskId) })
        } catch {
          reject(new Error('Сервер вернул неожиданный ответ. Попробуйте ещё раз.'))
        }
      } else {
        reject(new Error(uploadErrorText(xhr.status, xhr.responseText)))
      }
    }
    xhr.onerror = () => reject(new Error('Нет соединения с сервером. Проверьте, что backend запущен, и попробуйте снова.'))
    const body = new FormData()
    body.append('file', withMime(file), file.name)
    body.append('head_side', headSide) // где гриф на видео: left | right
    xhr.send(body)
  })
}

export async function uploadVideoUrl(url, headSide = 'left') {
  let res
  try {
    res = await fetch(`${API_URL}/upload/url`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url, head_side: headSide }),
    })
  } catch {
    throw new Error('Нет соединения с сервером. Проверьте, что backend запущен, и попробуйте снова.')
  }
  const text = await res.text()
  if (res.status === 404) throw new Error('Загрузка по ссылке отключена на сервере. Загрузите файл.')
  if (res.status === 422) {
    let code
    try { code = JSON.parse(text).detail?.code } catch { /* не JSON */ }
    throw new Error(ERROR_TEXTS[code] || 'Проверьте ссылку: сервер не смог её принять.')
  }
  if (!res.ok) throw new Error(uploadErrorText(res.status, text))
  let taskId
  try { taskId = JSON.parse(text).task_id } catch { /* не JSON */ }
  if (!taskId) throw new Error('Сервер вернул неожиданный ответ. Попробуйте ещё раз.')
  return { taskId: String(taskId) }
}

export async function getStatus(taskId) {
  const res = await fetch(`${API_URL}/status/${encodeURIComponent(taskId)}`)
  if (res.status === 404) throw new Error('Задача не найдена или уже удалена с сервера. Загрузите видео заново.')
  if (!res.ok) throw new Error(`Не удалось получить статус (код ${res.status}).`)
  return normalizeStatus(await res.json())
}

export async function getNotes(taskId) {
  const res = await fetch(`${API_URL}/notes/${encodeURIComponent(taskId)}`)
  if (!res.ok) throw new Error(`Не удалось получить список нот (код ${res.status}).`)
  return res.json()
}

export async function downloadResult(taskId, fileName = 'result.mid') {
  const res = await fetch(`${API_URL}/result/${encodeURIComponent(taskId)}`)
  if (res.status === 404) throw new Error('Результат больше недоступен: на сервере файлы хранятся около часа. Загрузите видео заново.')
  if (res.status === 409) throw new Error('Результат ещё не готов. Подождите немного и нажмите ещё раз.')
  if (!res.ok) throw new Error(`Не удалось скачать файл (код ${res.status}).`)
  saveBlob(await res.blob(), fileName)
}

/* ───────────── Вспомогательное ───────────── */

// Единственное место, где ответ backend приводится к формату фронтенда.
function normalizeStatus(raw) {
  switch (raw.status) {
    case 'completed':
      return { status: 'done', filename: raw.filename }
    case 'failed':
      return { status: 'error', message: ERROR_TEXTS[raw.error?.code] || 'Не удалось обработать видео. Попробуйте другой файл.' }
    default:
      if (raw.source_url && raw.status === 'queued') return { status: 'processing', stage: 0 }
      return { status: 'processing', stage: STAGE_TO_STEP[raw.stage ?? raw.status] ?? 1 }
  }
}

function saveBlob(blob, fileName) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = fileName
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
