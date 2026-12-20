import { useCallback, useEffect, useState } from 'react'
import ConfirmDialog from '../components/ConfirmDialog.jsx'
import HospitalCard from '../components/HospitalCard.jsx'
import { useAuth } from '../context/AuthContext.jsx'
import {
  clearRouteHistory,
  deleteRouteHistoryItem,
  fetchRouteHistory,
  fetchSavedHospitals,
  fetchVisits,
  removeSavedHospital,
  updateMe,
  updateVisitStatus,
} from '../services/api.js'
import { formatDuration, formatKm } from '../utils.js'

export default function PatientWorkspace({ section, now, onRouteToHospital }) {
  const { token, user, notifications, markRead, markAllRead, refreshProfile } = useAuth()
  const [saved, setSaved] = useState([])
  const [history, setHistory] = useState([])
  const [visits, setVisits] = useState([])
  const [visitDisclaimer, setVisitDisclaimer] = useState('')
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState(null)
  const [confirm, setConfirm] = useState(null)

  // Profile form state
  const [name, setName] = useState(user?.name || '')
  const [phone, setPhone] = useState(user?.phone || '')
  const [consent, setConsent] = useState(Boolean(user?.route_history_consent))
  const [profileNotice, setProfileNotice] = useState(null)

  useEffect(() => {
    setName(user?.name || '')
    setPhone(user?.phone || '')
    setConsent(Boolean(user?.route_history_consent))
  }, [user])

  const loadData = useCallback(async () => {
    if (!token) return
    setLoading(true)
    setErr(null)
    try {
      if (section === 'saved') {
        const r = await fetchSavedHospitals(token)
        setSaved(r.saved_hospitals || [])
      } else if (section === 'visits') {
        const r = await fetchVisits({}, token)
        setVisits(r.visits || [])
        setVisitDisclaimer(r.disclaimer || '')
      } else if (section === 'profile') {
        const r = await fetchRouteHistory(token)
        setHistory(r.route_history || [])
      }
    } catch (ex) {
      setErr(ex.message)
    } finally {
      setLoading(false)
    }
  }, [section, token])

  useEffect(() => {
    loadData()
  }, [loadData])

  async function handleSaveProfile(e) {
    e.preventDefault()
    setProfileNotice(null)
    try {
      await updateMe({ name: name.trim(), phone: phone.trim(), route_history_consent: consent }, token)
      await refreshProfile()
      setProfileNotice({ type: 'ok', text: 'Profile and privacy preferences updated.' })
    } catch (ex) {
      setProfileNotice({ type: 'err', text: ex.message })
    }
  }

  return (
    <div className="mx-auto max-w-5xl space-y-4 p-4 md:p-6">
      {err && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">{err}</p>}
      {loading && <p className="text-sm text-slate-500">Loading…</p>}

      {section === 'saved' && (
        <section className="space-y-3">
          <h2 className="text-lg font-semibold text-slate-900">Saved Hospitals</h2>
          {!loading && saved.length === 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-6 text-center text-sm text-slate-500">
              No saved hospitals yet. Save any hospital from the discovery list to access it quickly.
            </div>
          )}
          <div className="grid gap-3 md:grid-cols-2">
            {saved.map((item) =>
              item.hospital ? (
                <HospitalCard
                  key={item.hospital_id}
                  hospital={item.hospital}
                  now={now}
                  isSaved
                  onRoute={onRouteToHospital}
                  onToggleSave={() =>
                    setConfirm({
                      title: 'Remove saved hospital',
                      message: `Remove ${item.hospital.hospital_name} from your saved hospitals?`,
                      danger: true,
                      onConfirm: async () => {
                        await removeSavedHospital(item.hospital_id, token)
                        setConfirm(null)
                        loadData()
                      },
                    })
                  }
                />
              ) : null,
            )}
          </div>
        </section>
      )}

      {section === 'visits' && (
        <section className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-lg font-semibold text-slate-900">My Visit Requests</h2>
          </div>
          <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
            {visitDisclaimer ||
              'Visit requests notify the hospital desk of your intended arrival. They are NOT confirmed medical appointments or guaranteed admission.'}
          </p>
          {!loading && visits.length === 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-6 text-center text-sm text-slate-500">
              You have not submitted any visit requests.
            </div>
          )}
          <div className="space-y-2.5">
            {visits.map((v) => (
              <div key={v.visit_id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-semibold text-slate-900">{v.hospital_name}</span>
                    <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium uppercase text-slate-700">
                      {v.visit_status}
                    </span>
                  </div>
                  <div className="mt-0.5 text-xs text-slate-600">
                    Need: <b>{v.need_type}</b>
                    {v.department_name ? ` · Department: ${v.department_name}` : ''}
                    {v.note ? ` · Note: "${v.note}"` : ''}
                  </div>
                  {v.staff_note && <div className="mt-1 text-xs text-medical">Hospital desk note: {v.staff_note}</div>}
                  <div className="mt-1 text-[11px] text-slate-400">
                    Requested {new Date(v.created_at).toLocaleString()}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => onRouteToHospital(v.hospital_id)}
                    className="rounded-lg border border-medical px-3 py-1.5 text-xs font-medium text-medical hover:bg-medical-light"
                  >
                    Route Here
                  </button>
                  {['requested', 'acknowledged'].includes(v.visit_status) && (
                    <button
                      type="button"
                      onClick={() =>
                        setConfirm({
                          title: 'Cancel visit request',
                          message: `Cancel your visit request for ${v.hospital_name}?`,
                          danger: true,
                          onConfirm: async () => {
                            await updateVisitStatus(v.visit_id, { visit_status: 'cancelled' }, token)
                            setConfirm(null)
                            loadData()
                          },
                        })
                      }
                      className="rounded-lg border border-red-200 px-3 py-1.5 text-xs font-medium text-red-700 hover:bg-red-50"
                    >
                      Cancel
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {section === 'notifications' && (
        <section className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-semibold text-slate-900">Notifications</h2>
            {notifications.some((n) => !n.read) && (
              <button
                type="button"
                onClick={markAllRead}
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
              >
                Mark all as read
              </button>
            )}
          </div>
          {notifications.length === 0 ? (
            <div className="rounded-xl border border-slate-200 bg-white p-6 text-center text-sm text-slate-500">
              No notifications yet.
            </div>
          ) : (
            <div className="space-y-2">
              {notifications.map((n) => (
                <div
                  key={n.notification_id}
                  className={`flex items-start justify-between gap-3 rounded-xl border p-3.5 ${
                    n.read ? 'border-slate-200 bg-white' : 'border-sky-200 bg-sky-50/50'
                  }`}
                >
                  <div>
                    <div className="text-sm font-semibold text-slate-900">{n.title}</div>
                    <p className="mt-0.5 text-xs text-slate-600">{n.message}</p>
                    <p className="mt-1 text-[11px] text-slate-400">{new Date(n.created_at).toLocaleString()}</p>
                  </div>
                  {!n.read && (
                    <button
                      type="button"
                      onClick={() => markRead(n.notification_id)}
                      className="shrink-0 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-50"
                    >
                      Mark read
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {section === 'profile' && (
        <div className="grid gap-5 md:grid-cols-2">
          <form onSubmit={handleSaveProfile} className="space-y-3 rounded-xl border border-slate-200 bg-white p-5">
            <h2 className="text-base font-semibold text-slate-900">Profile & Privacy Settings</h2>
            <label className="block text-sm">
              <span className="text-slate-600">Full name</span>
              <input
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
              />
            </label>
            <label className="block text-sm">
              <span className="text-slate-600">Email</span>
              <input className="mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-500" value={user?.email || ''} disabled />
            </label>
            <label className="block text-sm">
              <span className="text-slate-600">Phone</span>
              <input
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
              />
            </label>
            <label className="flex items-start gap-2 rounded-lg bg-slate-50 p-3 text-xs text-slate-700">
              <input type="checkbox" className="mt-0.5" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
              <span>Save coarse route search history when I calculate routes (exact GPS coordinates are rounded to ~1 km).</span>
            </label>
            {profileNotice && (
              <p className={`rounded-lg px-3 py-2 text-xs ${profileNotice.type === 'ok' ? 'bg-green-50 text-green-800' : 'bg-red-50 text-red-800'}`}>
                {profileNotice.text}
              </p>
            )}
            <button className="rounded-lg bg-medical px-4 py-2 text-sm font-medium text-white hover:bg-medical-dark">
              Save Preferences
            </button>
          </form>

          <section className="space-y-3 rounded-xl border border-slate-200 bg-white p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold text-slate-900">Route Search History</h2>
              {history.length > 0 && (
                <button
                  type="button"
                  onClick={() =>
                    setConfirm({
                      title: 'Clear route history',
                      message: 'Delete all saved route searches from your account?',
                      danger: true,
                      onConfirm: async () => {
                        await clearRouteHistory(token)
                        setConfirm(null)
                        loadData()
                      },
                    })
                  }
                  className="text-xs font-medium text-red-700 hover:underline"
                >
                  Clear all
                </button>
              )}
            </div>
            {history.length === 0 ? (
              <p className="text-xs text-slate-500">
                {consent ? 'No route searches recorded yet.' : 'Route history saving is disabled in your privacy settings.'}
              </p>
            ) : (
              <ul className="max-h-72 space-y-2 overflow-y-auto">
                {history.map((r) => (
                  <li key={r.route_id} className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 p-2.5 text-xs">
                    <div>
                      <div className="font-medium text-slate-900">{r.hospital_name || r.hospital_id || 'Destination'}</div>
                      <div className="text-slate-500">
                        {r.mode} · {formatKm(r.distance_km)} · {formatDuration(r.duration_minutes)}
                      </div>
                      <div className="text-[11px] text-slate-400">{new Date(r.created_at).toLocaleString()}</div>
                    </div>
                    <div className="flex items-center gap-2">
                      {r.hospital_id && (
                        <button type="button" onClick={() => onRouteToHospital(r.hospital_id)} className="text-medical hover:underline">
                          Route
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={async () => {
                          await deleteRouteHistoryItem(r.route_id, token)
                          loadData()
                        }}
                        className="text-slate-500 hover:text-red-700"
                      >
                        Delete
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}

      <ConfirmDialog
        open={Boolean(confirm)}
        title={confirm?.title}
        message={confirm?.message}
        danger={confirm?.danger}
        onConfirm={confirm?.onConfirm}
        onCancel={() => setConfirm(null)}
      />
    </div>
  )
}
