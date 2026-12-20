export const LEVEL_META = {
  low: { label: 'Low crowd', short: 'Low', color: '#2563eb', text: '#1d4ed8', range: 'below 40%' },
  moderate: { label: 'Moderate crowd', short: 'Moderate', color: '#eab308', text: '#854d0e', range: '40% to 75%' },
  high: { label: 'High crowd', short: 'High', color: '#dc2626', text: '#b91c1c', range: 'above 75%' },
  unknown: { label: 'Unavailable or outdated', short: 'Unavailable', color: '#6b7280', text: '#4b5563', range: 'no verified data' },
}

export const DEMO_LOCATIONS = [
  { name: 'Swargate', lat: 18.5018, lng: 73.8636 },
  { name: 'Deccan Gymkhana', lat: 18.5167, lng: 73.8409 },
  { name: 'Baner', lat: 18.559, lng: 73.7868 },
  { name: 'Kharadi', lat: 18.5515, lng: 73.94 },
  { name: 'Katraj', lat: 18.4575, lng: 73.8677 },
]

export function haversineKm(lat1, lng1, lat2, lng2) {
  const rad = (d) => (d * Math.PI) / 180
  const a =
    Math.sin(rad(lat2 - lat1) / 2) ** 2 +
    Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(rad(lng2 - lng1) / 2) ** 2
  return 2 * 6371.0088 * Math.asin(Math.sqrt(a))
}

export const formatKm = (km) => (km == null ? '' : km < 10 ? `${Number(km).toFixed(1)} km` : `${Math.round(Number(km))} km`)

export const formatDuration = (minutes) => {
  if (minutes == null) return ''
  const m = Math.round(Number(minutes))
  if (m < 60) return `${m} min`
  const h = Math.floor(m / 60)
  const rem = m % 60
  return rem ? `${h} h ${rem} min` : `${h} h`
}

export function isOutdated(h, now = Date.now()) {
  const t = Date.parse(h.last_updated)
  if (!t) return true
  return now - t > (h.stale_after_seconds ?? 1800) * 1000
}

// Colour/level shown to patients: anything outdated is grey, never presented as live.
export function displayLevel(h, now = Date.now()) {
  if (isOutdated(h, now)) return 'unknown'
  return LEVEL_META[h.crowd_level] ? h.crowd_level : 'unknown'
}

export function timeAgo(iso, now = Date.now()) {
  const t = Date.parse(iso)
  if (!t) return 'never'
  const s = Math.max(0, Math.round((now - t) / 1000))
  if (s < 45) return 'just now'
  if (s < 3600) return `${Math.round(s / 60)} min ago`
  if (s < 86400) return `${Math.round(s / 3600)} h ago`
  return new Date(t).toLocaleString()
}

export const escapeHtml = (v) =>
  String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])

export function popupHtml(h, distKm, origin, now) {
  const outdated = isOutdated(h, now)
  const level = displayLevel(h, now)
  const meta = LEVEL_META[level]
  const idx = h.crowd_index == null ? '' : ` (${Math.round(h.crowd_index)}%)`
  const row = (k, v) => `<tr><td style="color:#64748b;padding:2px 10px 2px 0">${k}</td><td style="font-weight:500">${v}</td></tr>`
  return `<div style="min-width:240px">
    <div style="font-weight:600;font-size:14px;margin-bottom:2px">${escapeHtml(h.hospital_name)}</div>
    <div style="color:#64748b;font-size:11px;margin-bottom:6px">${escapeHtml(h.facility_type || 'Hospital')} · ${escapeHtml(h.address)}</div>
    ${outdated ? '<div style="background:#f3f4f6;border-radius:6px;padding:4px 8px;font-size:12px;margin-bottom:6px">Outdated. Not verified as live.</div>' : ''}
    <table style="font-size:12px;border-collapse:collapse">
      ${distKm != null ? row('Straight-line', `${formatKm(distKm)}`) : ''}
      ${row('Status', escapeHtml(h.operating_status || 'operational'))}
      ${row('Patients now', `${h.current_emergency_patients}`)}
      ${row('Staffed capacity', `${h.staffed_patient_capacity}`)}
      ${row('Vacant beds', `${h.available_general_beds} general, ${h.available_emergency_beds} emergency${outdated ? ' (last known)' : ''}`)}
      ${row('Emergency', h.emergency_available ? 'Available' : 'Unavailable')}
      ${row('Crowd level', `<span style="color:${meta.text}">${meta.short}${outdated ? '' : idx}</span>`)}
      ${row('Last updated', escapeHtml(timeAgo(h.last_updated, now)))}
    </table>
    <div style="display:flex;align-items:center;justify-content:space-between;margin-top:8px;gap:8px">
      <button type="button" data-route-hospital="${escapeHtml(h.hospital_id)}"
         style="background:#0369a1;color:#fff;border:0;border-radius:6px;padding:5px 10px;font-size:12px;cursor:pointer;font-weight:500">
        ${origin ? 'Route Here' : 'Select Hospital'}
      </button>
      <span style="font-size:10px;color:#94a3b8">${h.is_simulated ? 'Simulated demo feed' : 'Verified feed'}</span>
    </div>
  </div>`
}
