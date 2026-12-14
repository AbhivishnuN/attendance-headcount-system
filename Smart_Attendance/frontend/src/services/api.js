// Centralized API client - uses VITE_API_URL (with Render fallback in prod) or Vite proxy locally
// Token from localStorage is attached to every request automatically

const PROD_FALLBACK_API_URL = 'https://attendance-headcount-system.onrender.com'
const rawApiUrl = (import.meta.env.VITE_API_URL || '').trim()
const isPlaceholderUrl = /your[-_]render|your[-_]backend|example\.com/i.test(rawApiUrl)
const BASE_URL = (
  (!isPlaceholderUrl && rawApiUrl) ||
  (import.meta.env.PROD ? PROD_FALLBACK_API_URL : '')
).replace(/\/+$/, '')

async function fetchWithRetry(url, fetchOptions, retries = 1) {
  try {
    return await fetch(url, fetchOptions)
  } catch (err) {
    if (retries > 0) {
      await new Promise((resolve) => setTimeout(resolve, 1500))
      return fetchWithRetry(url, fetchOptions, retries - 1)
    }
    throw new Error(
      `Unable to reach backend server (${BASE_URL || 'local proxy'}). Please wait a few seconds if the server is waking up and try again.`
    )
  }
}

export async function apiRequest(endpoint, options = {}) {
  const token = localStorage.getItem('smart_attendance_token')
  const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) }
  if (token) headers['Authorization'] = `Bearer ${token}`

  const response = await fetchWithRetry(`${BASE_URL}${endpoint}`, { ...options, headers })

  if (response.status === 401) {
    localStorage.removeItem('smart_attendance_token')
    localStorage.removeItem('smart_attendance_user')
    window.dispatchEvent(new Event('auth:unauthorized'))
    throw new Error('Session expired. Please log in again.')
  }

  if (!response.ok) {
    let detail = `Server error (${response.status})`
    try {
      const err = await response.json()
      detail = err.detail || err.message || JSON.stringify(err)
    } catch {
      detail = await response.text()
    }
    const e = new Error(detail)
    e.status = response.status
    throw e
  }

  const ct = response.headers.get('content-type') || ''
  if (ct.includes('text/csv') || ct.includes('text/plain')) return response.text()
  return response.json()
}

// ─── Auth ──────────────────────────────────────────────────────────────────
export const authApi = {
  login: (creds) => apiRequest('/auth/login', { method: 'POST', body: JSON.stringify(creds) }),
  getMe: () => apiRequest('/auth/me'),
}

// ─── Student (read-only, own data) ─────────────────────────────────────────
export const studentApi = {
  getProfile:    () => apiRequest('/student/profile'),
  getSummary:    () => apiRequest('/student/summary'),
  getAttendance: () => apiRequest('/student/attendance'),
  getIssues:     () => apiRequest('/student/issues'),
  submitIssue:   (data) => apiRequest('/student/issues', { method: 'POST', body: JSON.stringify(data) }),
}

// ─── Teacher ────────────────────────────────────────────────────────────────
export const teacherApi = {
  // Session management
  getClasses:            () => apiRequest('/teacher/classes'),
  getSubjects:           () => apiRequest('/teacher/subjects'),
  startSession:                 (data) => apiRequest('/sessions/start', { method: 'POST', body: JSON.stringify(data) }),
  endSession:                   (id) => apiRequest(`/sessions/${id}/end`, { method: 'POST' }),
  completeSensorAttendance:     (id, data = {}) => apiRequest(`/sessions/${id}/complete-sensor`, { method: 'POST', body: JSON.stringify(data) }),
  getActiveSession:             () => apiRequest('/sessions/active'),
  getSessionAttendance:  (id) => apiRequest(`/sessions/${id}/attendance`),
  getSessionRoster:             (id) => apiRequest(`/sessions/${id}/roster`),
  saveManualAttendance:         (id, data) => apiRequest(`/sessions/${id}/manual-attendance`, { method: 'POST', body: JSON.stringify(data) }),
  submitManualSectionAttendance:(data) => apiRequest('/attendance/manual-section', { method: 'POST', body: JSON.stringify(data) }),
  getManualSectionAttendance:   (date, section) => apiRequest(`/attendance/manual-section?date=${encodeURIComponent(date)}&section=${encodeURIComponent(section)}`),
  getAllSessions:                () => apiRequest('/sessions/all'),
  getAllAttendance:              ({ sessionId, search } = {}) => {
    const qs = new URLSearchParams()
    if (sessionId) qs.set('session_id', sessionId)
    if (search) qs.set('search', search)
    const queryStr = qs.toString()
    return apiRequest(`/attendance/all${queryStr ? `?${queryStr}` : ''}`)
  },

  // Scan (same endpoint STM32 will call)
  processScan: (data) => apiRequest('/scan', { method: 'POST', body: JSON.stringify(data) }),

  // Manual correction (requires reason)
  correctAttendance: (data) => apiRequest('/attendance/correct', { method: 'POST', body: JSON.stringify(data) }),

  // Headcount
  getHeadcountSettings:    () => apiRequest('/headcount/settings'),
  updateHeadcountSettings: (data) => apiRequest('/headcount/settings', { method: 'PUT', body: JSON.stringify(data) }),
  runHeadcount:            (sessionId) => apiRequest(`/headcount/run${sessionId ? `?session_id=${sessionId}` : ''}`, { method: 'POST' }),
  getHeadcountHistory:     () => apiRequest('/headcount/history'),

  // Verification
  getVerificationLogs: () => apiRequest('/verification/logs'),
  reviewVerification:  (data) => apiRequest('/verification/review', { method: 'POST', body: JSON.stringify(data) }),

  // Reports
  getReportSummary:        (sessionId) => apiRequest(`/reports/summary?session_id=${sessionId}`),
  getReportCopy:           (sessionId, type) => apiRequest(`/reports/copy?session_id=${sessionId}${type ? `&type=${type}` : ''}`),
  exportCsv:               (sessionId, type) => apiRequest(`/reports/csv?session_id=${sessionId}${type ? `&type=${type}` : ''}`),
  getGeneratedReports:     () => apiRequest('/reports/generated'),
  copyGeneratedReport:     (reportId, type) => apiRequest(`/reports/generated/${reportId}/copy${type ? `?type=${encodeURIComponent(type)}` : ''}`),
  exportGeneratedReportCsv:(reportId, type) => apiRequest(`/reports/generated/${reportId}/csv${type ? `?type=${encodeURIComponent(type)}` : ''}`),

  // Teacher profile
  getProfile: () => apiRequest('/teacher/profile'),

  // Student issues (for teacher review)
  getAllIssues:   () => apiRequest('/teacher/issues'),
  resolveIssue:  (data) => apiRequest('/teacher/issues/resolve', { method: 'POST', body: JSON.stringify(data) }),

  // Camera & AI Headcount Analysis API
  getCameraStatus:            () => apiRequest('/camera/status'),
  captureCamera:              (data) => apiRequest('/camera/capture', { method: 'POST', body: JSON.stringify(data) }),
  analyzeHeadcount:           (data) => apiRequest('/api/headcount/analyze', { method: 'POST', body: JSON.stringify(data) }),
  getDashboardSummary:        (sessionId) => apiRequest(`/api/dashboard/summary${sessionId ? `?session_id=${sessionId}` : ''}`),
  downloadSessionReportCsv:   (sessionId) => apiRequest(`/api/reports/session/${sessionId}/download`),
}
