import { i18n } from './i18n'

// Outside any component setup, so the global composer is the only t() there is.
const t = (...args) => i18n.global.t(...args)

const TOKEN_KEY = 'regin_auth_token'
const USER_KEY = 'regin_auth_user'

function getToken() {
  return localStorage.getItem(TOKEN_KEY)
}

function setToken(token) {
  localStorage.setItem(TOKEN_KEY, token)
}

function clearAuth() {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(USER_KEY)
}

function getStoredUser() {
  try {
    const raw = localStorage.getItem(USER_KEY)
    return raw ? JSON.parse(raw) : null
  } catch { return null }
}

function setStoredUser(user) {
  localStorage.setItem(USER_KEY, JSON.stringify(user))
}

function authHeaders() {
  const token = getToken()
  return token ? { 'Authorization': `Bearer ${token}` } : {}
}

// Subscribers torn down on 401. The app shell stays mounted on /login, so
// anything holding a socket or a timer has to be told the credential is gone
// — otherwise it keeps retrying against an endpoint that can only 401 back.
const unauthorizedHandlers = new Set()

function onUnauthorized(handler) {
  unauthorizedHandlers.add(handler)
}

// Centralized 401 handling: the token is gone or expired, so drop it and
// bounce to login. Guard against a redirect loop — the app shell stays
// mounted on /login, so a 401 there must not reload the page.
function handleUnauthorized() {
  clearAuth()
  for (const handler of unauthorizedHandlers) {
    try { handler() } catch { /* a torn-down subscriber must not block login */ }
  }
  if (window.location.pathname !== '/login') {
    window.location.href = '/login'
  }
}

// The reading calls throw, so their failure detail has to ride on the Error.
// `message` is the server's own `error`/`msg` field rather than the raw body —
// a caller that renders it should not have to show `{"error":"not found"}` —
// and `status` is carried so a caller can tell a refusal it has a sentence for
// (400) apart from one it does not (a missing route, a dead server).
async function requestError(res) {
  const text = await res.text()
  let msg = text
  let body = null
  try {
    body = JSON.parse(text)
    msg = body.error || body.msg || text
  } catch { /* a non-JSON body is already its own message */ }
  const err = new Error(msg || t('common.errors.server_error', { status: res.status }))
  err.status = res.status
  err.body = body
  return err
}

async function get(path) {
  const res = await fetch(`/api${path}`, {
    headers: authHeaders(),
  })
  if (res.status === 401) {
    handleUnauthorized()
    throw new Error(t('common.errors.session_expired'))
  }
  if (!res.ok) throw await requestError(res)
  return res.json()
}

// Authenticated GET that returns an object URL the browser can hand to
// <img src>. Binary endpoints (e.g. prompt-image bytes) can't reuse
// `get()` because <img> tags can't attach the Authorization header on
// their own. The caller owns the returned URL — revoke it with
// URL.revokeObjectURL on unmount to avoid leaking blob references.
async function getBlobUrl(path) {
  const res = await fetch(`/api${path}`, { headers: authHeaders() })
  if (res.status === 401) {
    handleUnauthorized()
    throw new Error(t('common.errors.session_expired'))
  }
  if (!res.ok) throw await requestError(res)
  return URL.createObjectURL(await res.blob())
}

async function getText(path) {
  const res = await fetch(`/api${path}`, { headers: authHeaders() })
  if (res.status === 401) {
    handleUnauthorized()
    throw new Error(t('common.errors.session_expired'))
  }
  if (!res.ok) throw await requestError(res)
  return res.text()
}

async function post(path, body, options) {
  return _mutate('POST', path, body, options)
}

async function patch(path, body) {
  return _mutate('PATCH', path, body)
}

async function put(path, body) {
  return _mutate('PUT', path, body)
}

async function del(path, body) {
  return _mutate('DELETE', path, body)
}

async function _mutate(method, path, body, options = {}) {
  const headers = { ...authHeaders() }
  if (body != null) headers['Content-Type'] = 'application/json'

  const res = await fetch(`/api${path}`, {
    method,
    headers,
    body: body != null ? JSON.stringify(body) : undefined,
    signal: options.signal,
  })
  if (res.status === 401) {
    handleUnauthorized()
    return { ok: false, msg: t('common.errors.session_expired') }
  }
  if (!res.ok) {
    const text = await res.text()
    let msg, detail, errors, body
    try {
      const parsed = JSON.parse(text)
      msg = parsed.error || parsed.msg
      detail = parsed.detail
      // Field-level validation lists, so a caller that renders them (the
      // settings blocks) shows "max_concurrent_runs must be ≥ 1" rather than
      // a bare "Failed to save".
      errors = Array.isArray(parsed.errors) ? parsed.errors : undefined
      // Some refusals carry structured evidence the sentence only summarizes —
      // the task ids blocking a run, the pair of tasks a dependency edge would
      // put in a cycle. A caller that has to re-parse them out of the prose
      // cannot render them as anything the operator can click.
      body = parsed
    } catch { msg = text }
    return { ok: false, msg: msg || errors?.join('; ') || t('common.errors.server_error', { status: res.status }),
             detail, errors, body, status: res.status }
  }
  if (options.response) return options.response(res)
  return res.json()
}

async function login(username, password) {
  const res = await fetch('/api/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  })
  if (!res.ok) {
    const data = await res.json().catch(() => ({}))
    return { ok: false, msg: data.error || t('common.errors.login_failed') }
  }
  const data = await res.json()
  setToken(data.token)
  setStoredUser(data.user)
  return { ok: true, user: data.user }
}

// `role` is honoured only for admin-created users (an authed admin calling
// this post-bootstrap); the bootstrap first-run call sends no token and no
// role. authHeaders() is empty when no token is stored, so the setup flow is
// unaffected — but once logged in, the admin's JWT rides along so the backend
// can authorize the create.
async function register(username, displayName, password, email, role) {
  const res = await fetch('/api/auth/register', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ username, display_name: displayName, password, email, role }),
  })
  const data = await res.json()
  if (!res.ok) return { ok: false, msg: data.error || t('common.errors.registration_failed') }
  return { ok: true, ...data }
}

function logout() {
  clearAuth()
  window.location.href = '/login'
}

async function checkAuth() {
  const res = await fetch('/api/auth/me', { headers: authHeaders() })
  const data = await res.json()
  if (data.user) {
    setStoredUser(data.user)
    return { user: data.user, needsSetup: false, mode: data.mode }
  }
  return { user: null, needsSetup: data.needs_setup, mode: data.mode }
}

export default {
  get, post, put, patch, del, delete: del, getBlobUrl, getText,
  login, register, logout, checkAuth,
  getToken, getStoredUser, clearAuth, onUnauthorized,
}
