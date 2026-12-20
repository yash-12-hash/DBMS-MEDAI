const BASE = import.meta.env.VITE_API_URL || ''

export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.status = status
  }
}

function formatDetail(detail) {
  if (!detail) return ''
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail))
    return detail
      .map((d) => (typeof d === 'string' ? d : `${(d.loc || []).slice(1).join('.')}: ${d.msg}`))
      .join(' ')
  return ''
}

function buildQuery(params) {
  const sp = new URLSearchParams()
  Object.entries(params || {}).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '' && v !== 'all') sp.set(k, String(v))
  })
  const qs = sp.toString()
  return qs ? `?${qs}` : ''
}

async function request(path, { method = 'GET', body, token } = {}) {
  let res
  try {
    res = await fetch(BASE + path, {
      method,
      headers: {
        ...(body ? { 'Content-Type': 'application/json' } : {}),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new ApiError('Cannot reach the server. Check your network connection.', 0)
  }
  let data = null
  try {
    data = await res.json()
  } catch {
    /* non-JSON response */
  }
  if (!res.ok) throw new ApiError(formatDetail(data?.detail) || `Request failed (${res.status}).`, res.status)
  return data
}

// Auth
export const login = (email, password) => request('/api/auth/login', { method: 'POST', body: { email, password } })
export const register = (payload) => request('/api/auth/register', { method: 'POST', body: payload })
export const logout = (token) => request('/api/auth/logout', { method: 'POST', token })
export const fetchMe = (token) => request('/api/auth/me', { token })
export const updateMe = (payload, token) => request('/api/auth/me', { method: 'PATCH', body: payload, token })

// Hospitals & Discovery
export const fetchHospitals = (params) => request(`/api/hospitals${buildQuery(params)}`)
export const fetchHospital = (id) => request(`/api/hospitals/${encodeURIComponent(id)}`)
export const fetchDepartments = () => request('/api/departments')
export const fetchRecommendations = (params) => request(`/api/recommendations${buildQuery(params)}`)

// Integrated Road Routing
export const fetchRouteCapabilities = () => request('/api/routes/capabilities')
export const fetchRoute = (params, token) => request(`/api/routes${buildQuery(params)}`, { token })

// Patient Workspace
export const fetchSavedHospitals = (token) => request('/api/patient/saved-hospitals', { token })
export const saveHospital = (payload, token) => request('/api/patient/saved-hospitals', { method: 'POST', body: payload, token })
export const removeSavedHospital = (id, token) =>
  request(`/api/patient/saved-hospitals/${encodeURIComponent(id)}`, { method: 'DELETE', token })
export const fetchRouteHistory = (token) => request('/api/patient/route-history', { token })
export const clearRouteHistory = (token) => request('/api/patient/route-history', { method: 'DELETE', token })
export const deleteRouteHistoryItem = (routeId, token) =>
  request(`/api/patient/route-history/${encodeURIComponent(routeId)}`, { method: 'DELETE', token })

// Visits & Notifications
export const fetchVisits = (params, token) => request(`/api/visits${buildQuery(params)}`, { token })
export const createVisit = (payload, token) => request('/api/visits', { method: 'POST', body: payload, token })
export const updateVisitStatus = (visitId, payload, token) =>
  request(`/api/visits/${encodeURIComponent(visitId)}`, { method: 'PATCH', body: payload, token })
export const fetchNotifications = (token) => request('/api/notifications', { token })
export const markNotificationRead = (id, token) =>
  request(`/api/notifications/${encodeURIComponent(id)}/read`, { method: 'PATCH', token })
export const markAllNotificationsRead = (token) => request('/api/notifications/read-all', { method: 'POST', token })

// Staff Workspace
export const patchStatus = (id, body, token) =>
  request(`/api/hospitals/${encodeURIComponent(id)}/status`, { method: 'PATCH', body, token })
export const patchStaffHospitalProfile = (id, body, token) =>
  request(`/api/staff/hospitals/${encodeURIComponent(id)}/profile`, { method: 'PATCH', body, token })
export const fetchStaffDepartments = (id, token) =>
  request(`/api/staff/hospitals/${encodeURIComponent(id)}/departments`, { token })
export const createStaffDepartment = (id, body, token) =>
  request(`/api/staff/hospitals/${encodeURIComponent(id)}/departments`, { method: 'POST', body, token })
export const patchStaffDepartment = (id, deptId, body, token) =>
  request(`/api/staff/hospitals/${encodeURIComponent(id)}/departments/${encodeURIComponent(deptId)}`, {
    method: 'PATCH',
    body,
    token,
  })
export const fetchStaffBeds = (id, token) => request(`/api/staff/hospitals/${encodeURIComponent(id)}/beds`, { token })
export const patchStaffBed = (id, invId, body, token) =>
  request(`/api/staff/hospitals/${encodeURIComponent(id)}/beds/${encodeURIComponent(invId)}`, {
    method: 'PATCH',
    body,
    token,
  })
export const fetchStaffHistory = (id, token) =>
  request(`/api/staff/hospitals/${encodeURIComponent(id)}/status-history`, { token })
export const fetchStaffTeam = (id, token) => request(`/api/staff/hospitals/${encodeURIComponent(id)}/team`, { token })

// Admin Workspace & Analytics
export const fetchAdminHospitals = (token) => request('/api/admin/hospitals', { token })
export const createAdminHospital = (body, token) => request('/api/admin/hospitals', { method: 'POST', body, token })
export const verifyAdminHospital = (id, body, token) =>
  request(`/api/admin/hospitals/${encodeURIComponent(id)}/verify`, { method: 'PATCH', body, token })
export const fetchAdminUsers = (params, token) => request(`/api/admin/users${buildQuery(params)}`, { token })
export const createAdminUser = (body, token) => request('/api/admin/users', { method: 'POST', body, token })
export const patchAdminUser = (id, body, token) =>
  request(`/api/admin/users/${encodeURIComponent(id)}`, { method: 'PATCH', body, token })
export const fetchAdminAuditLogs = (params, token) => request(`/api/admin/audit-logs${buildQuery(params)}`, { token })
export const fetchAdminSettings = (token) => request('/api/admin/settings', { token })
export const patchAdminSettings = (body, token) => request('/api/admin/settings', { method: 'PATCH', body, token })
export const fetchAdminAnalytics = (params, token) => request(`/api/admin/analytics${buildQuery(params)}`, { token })
