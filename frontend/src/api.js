import axios from 'axios'

// Same origin as the app: Vite (development) and nginx (Docker) forward /api to Django.
export const API_BASE = import.meta.env.VITE_API_BASE || '/api'

/* Sessions: the short-lived access token lives only in this variable (never in localStorage, where any script on the
   page could read it). The refresh token is an HttpOnly cookie the browser sends to /api/auth/ only. */
let accessToken = null
export const setAccess = t => { accessToken = t || null }
export const hasAccess = () => !!accessToken
try { localStorage.removeItem('access_token'); localStorage.removeItem('refresh_token') } catch { /* older versions */ }

const api = axios.create({ baseURL: API_BASE, withCredentials: true })

api.interceptors.request.use(config => {
  if (accessToken) config.headers.Authorization = `Bearer ${accessToken}`
  return config
})

let refreshing = null
/** Get a new access token from the session cookie. Resolves true if signed in. */
export async function refreshSession() {
  try {
    refreshing = refreshing || axios.post(`${API_BASE}/auth/token/refresh/`, {}, { withCredentials: true })
    const { data } = await refreshing
    setAccess(data.access)
    return true
  } catch {
    setAccess(null)
    return false
  } finally {
    refreshing = null
  }
}

api.interceptors.response.use(
  r => r,
  async error => {
    const original = error.config
    if (error.response?.status === 401 && hasAccess() && !original._retried && !original.url.includes('/auth/')) {
      original._retried = true
      if (await refreshSession()) return api(original)
      window.location.href = '/login?notice=ended'    // idle too long, 12-hour limit, password changed, access removed
    }
    return Promise.reject(error)
  }
)

/**
 * POST and read the response as it arrives: one JSON object per line (used for streamed answers).
 * Calls onEvent(obj) for each line. Refreshes an expired session once, like the axios client.
 * Throws an Error with .status and .data when the server rejects the request.
 */
export async function postStream(path, body, onEvent, retried = false) {
  const res = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${accessToken || ''}` },
    body: JSON.stringify(body),
  })
  if (res.status === 401 && !retried && await refreshSession()) return postStream(path, body, onEvent, true)
  if (!res.ok || !res.body) {
    const err = new Error(`Request failed (${res.status})`)
    err.status = res.status
    try { err.data = await res.json() } catch { /* not JSON */ }
    err.response = { status: res.status, data: err.data }
    throw err
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let nl
    while ((nl = buffer.indexOf('\n')) >= 0) {
      const line = buffer.slice(0, nl).trim()
      buffer = buffer.slice(nl + 1)
      if (line) onEvent(JSON.parse(line))
    }
  }
  if (buffer.trim()) onEvent(JSON.parse(buffer))
}

/** Turn a DRF error response into one readable sentence. */
export function errorText(e, fallback = 'Something went wrong.') {
  const d = e?.response?.data
  if (!d) return e?.message || fallback
  if (typeof d === 'string') return d.slice(0, 200)
  if (d.detail) return d.detail
  const first = Object.entries(d)[0]
  if (first) return `${first[0] === 'non_field_errors' ? '' : first[0] + ': '}${[].concat(first[1]).join(' ')}`
  return fallback
}

/** Download a protected file as an object URL (files are never public). */
export async function fileObjectUrl(documentId, version) {
  const { data } = await api.get(`/documents/${documentId}/file/`, {
    params: version ? { version } : {},
    responseType: 'blob',
  })
  return URL.createObjectURL(data)
}

export default api
