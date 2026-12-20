import { useCallback, useEffect, useState } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend as ReLegend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import ConfirmDialog from '../components/ConfirmDialog.jsx'
import { useAuth } from '../context/AuthContext.jsx'
import {
  createAdminHospital,
  createAdminUser,
  fetchAdminAnalytics,
  fetchAdminAuditLogs,
  fetchAdminHospitals,
  fetchAdminSettings,
  fetchAdminUsers,
  patchAdminSettings,
  patchAdminUser,
  verifyAdminHospital,
} from '../services/api.js'

const inputCls = 'mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900'

export default function AdminDashboard({ activeTab }) {
  const { token, user: me } = useAuth()
  const [hospitals, setHospitals] = useState([])
  const [users, setUsers] = useState([])
  const [auditLogs, setAuditLogs] = useState([])
  const [analytics, setAnalytics] = useState(null)
  const [settings, setSettings] = useState(null)
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [auditHospitalFilter, setAuditHospitalFilter] = useState('')
  const [notice, setNotice] = useState(null)
  const [confirm, setConfirm] = useState(null)

  const [newHosp, setNewHosp] = useState({
    hospital_name: '',
    address: '',
    facility_type: 'Multi-speciality Hospital',
    lat: '18.5204',
    lng: '73.8567',
    departments: 'Emergency, General Medicine',
    total_general_beds: '50',
    total_emergency_beds: '10',
    is_simulated: false,
  })
  const [newStaff, setNewStaff] = useState({
    name: '',
    email: '',
    password: '',
    authorized_hospital_id: '',
    phone: '',
  })

  const loadData = useCallback(async () => {
    if (!token) return
    setNotice(null)
    try {
      if (activeTab === 'overview' || activeTab === 'analytics') {
        const a = await fetchAdminAnalytics({ start_date: startDate || undefined, end_date: endDate || undefined }, token)
        setAnalytics(a)
      }
      if (activeTab === 'hospitals' || activeTab === 'staff' || activeTab === 'audit') {
        const h = await fetchAdminHospitals(token)
        setHospitals(h.hospitals || [])
      }
      if (activeTab === 'users' || activeTab === 'staff') {
        const u = await fetchAdminUsers({}, token)
        setUsers(u.users || [])
      }
      if (activeTab === 'audit') {
        const logs = await fetchAdminAuditLogs(
          { hospital_id: auditHospitalFilter || undefined, start_date: startDate || undefined, end_date: endDate || undefined },
          token,
        )
        setAuditLogs(logs.logs || [])
      }
      if (activeTab === 'settings') {
        const s = await fetchAdminSettings(token)
        setSettings(s.settings)
      }
    } catch (ex) {
      setNotice({ type: 'err', text: ex.message })
    }
  }, [token, activeTab, startDate, endDate, auditHospitalFilter])

  useEffect(() => {
    loadData()
  }, [loadData])

  async function handleCreateHospital(e) {
    e.preventDefault()
    setNotice(null)
    try {
      await createAdminHospital(
        {
          hospital_name: newHosp.hospital_name.trim(),
          address: newHosp.address.trim(),
          facility_type: newHosp.facility_type.trim(),
          lat: Number(newHosp.lat),
          lng: Number(newHosp.lng),
          departments: newHosp.departments.split(',').map((d) => d.trim()).filter(Boolean),
          total_general_beds: Number(newHosp.total_general_beds) || 0,
          total_emergency_beds: Number(newHosp.total_emergency_beds) || 0,
          is_simulated: newHosp.is_simulated,
        },
        token,
      )
      setNewHosp({ ...newHosp, hospital_name: '', address: '' })
      setNotice({ type: 'ok', text: 'Hospital registered.' })
      loadData()
    } catch (ex) {
      setNotice({ type: 'err', text: ex.message })
    }
  }

  async function handleCreateStaff(e) {
    e.preventDefault()
    setNotice(null)
    try {
      await createAdminUser({ ...newStaff, role: 'hospital_staff' }, token)
      setNewStaff({ name: '', email: '', password: '', authorized_hospital_id: '', phone: '' })
      setNotice({ type: 'ok', text: 'Hospital staff account created.' })
      loadData()
    } catch (ex) {
      setNotice({ type: 'err', text: ex.message })
    }
  }

  return (
    <div className="mx-auto max-w-6xl space-y-5 p-4 md:p-6">
      {notice && (
        <p role="alert" className={`rounded-lg border px-3 py-2 text-xs ${notice.type === 'ok' ? 'border-green-200 bg-green-50 text-green-800' : 'border-red-200 bg-red-50 text-red-800'}`}>
          {notice.text}
        </p>
      )}

      {(activeTab === 'overview' || activeTab === 'analytics') && analytics && (
        <>
          <div className="flex flex-wrap items-end justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4">
            <div>
              <h1 className="text-lg font-bold text-slate-900">
                {activeTab === 'overview' ? 'Network Overview' : 'Database Analytics & Trends'}
              </h1>
              <p className="text-xs text-slate-500">
                {analytics.data_provenance.current_operational} {analytics.data_provenance.simulated_notice}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <label>
                <span className="mr-1 text-slate-600">From</span>
                <input type="date" className="rounded border border-slate-300 px-2 py-1" value={startDate} onChange={(e) => setStartDate(e.target.value)} />
              </label>
              <label>
                <span className="mr-1 text-slate-600">To</span>
                <input type="date" className="rounded border border-slate-300 px-2 py-1" value={endDate} onChange={(e) => setEndDate(e.target.value)} />
              </label>
              {(startDate || endDate) && (
                <button type="button" onClick={() => { setStartDate(''); setEndDate('') }} className="text-medical hover:underline">
                  Reset
                </button>
              )}
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            {[
              ['Registered Hospitals', analytics.summary.total_hospitals],
              ['Operational', analytics.summary.operational_hospitals],
              ['General Beds Free', `${analytics.summary.available_general_beds}/${analytics.summary.total_general_beds}`],
              ['ER Beds Free', `${analytics.summary.available_emergency_beds}/${analytics.summary.total_emergency_beds}`],
              ['Status Changes', analytics.summary.total_status_changes],
              ['Saved Routes', analytics.summary.total_route_searches],
            ].map(([label, val]) => (
              <div key={label} className="rounded-xl border border-slate-200 bg-white p-3.5">
                <div className="text-[11px] text-slate-500">{label}</div>
                <div className="mt-1 text-xl font-bold text-slate-900">{val}</div>
              </div>
            ))}
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <h2 className="mb-1 text-sm font-semibold text-slate-900">Current Hospital Bed Availability</h2>
              <p className="mb-3 text-[11px] text-slate-500">Source: live hospitals & bed_inventory collections</p>
              {analytics.hospital_capacity.length === 0 ? (
                <p className="py-12 text-center text-xs text-slate-500">No hospital capacity records found.</p>
              ) : (
                <div className="h-64 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={analytics.hospital_capacity}>
                      <CartesianGrid strokeDasharray="3 3" />
                      <XAxis dataKey="hospital_id" tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} />
                      <Tooltip />
                      <ReLegend />
                      <Bar dataKey="available_general_beds" name="Free General" fill="#0369a1" />
                      <Bar dataKey="occupied_general_beds" name="Occupied General" fill="#94a3b8" />
                      <Bar dataKey="available_emergency_beds" name="Free ER" fill="#16a34a" />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <h2 className="mb-1 text-sm font-semibold text-slate-900">Historical Occupancy & Crowd Trends</h2>
              <p className="mb-3 text-[11px] text-slate-500">Source: recorded status_history snapshots (no fabricated points)</p>
              {analytics.occupancy_trends.length === 0 ? (
                <p className="py-12 text-center text-xs text-slate-500">No historical status snapshots in the selected date range.</p>
              ) : (
                <div className="h-64 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={analytics.occupancy_trends}>
                      <CartesianGrid strokeDasharray="3 3" />
                      <XAxis dataKey="label" tick={{ fontSize: 10 }} />
                      <YAxis domain={[0, 100]} tick={{ fontSize: 11 }} />
                      <Tooltip />
                      <ReLegend />
                      <Line type="monotone" dataKey="general_occupancy_pct" name="General Occupancy %" stroke="#0369a1" dot={{ r: 3 }} />
                      <Line type="monotone" dataKey="crowd_index" name="ED Crowd Index %" stroke="#dc2626" dot={{ r: 3 }} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <h2 className="mb-1 text-sm font-semibold text-slate-900">Department-wise Availability</h2>
              <p className="mb-3 text-[11px] text-slate-500">Source: departments collection</p>
              {analytics.department_availability.length === 0 ? (
                <p className="py-12 text-center text-xs text-slate-500">No department records found.</p>
              ) : (
                <div className="h-64 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={analytics.department_availability}>
                      <CartesianGrid strokeDasharray="3 3" />
                      <XAxis dataKey="department" tick={{ fontSize: 10 }} />
                      <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                      <Tooltip />
                      <ReLegend />
                      <Bar dataKey="active" name="Active" fill="#16a34a" />
                      <Bar dataKey="limited" name="Limited" fill="#eab308" />
                      <Bar dataKey="closed" name="Closed" fill="#dc2626" />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 space-y-3">
              <h2 className="text-sm font-semibold text-slate-900">Activity & Crowd Summary</h2>
              <div className="grid grid-cols-2 gap-3 text-xs">
                <div className="rounded-lg bg-slate-50 p-3">
                  <div className="font-semibold text-slate-700">Crowd Levels Now</div>
                  <ul className="mt-1.5 space-y-1">
                    {analytics.crowd_distribution.map((c) => (
                      <li key={c.level} className="flex justify-between capitalize">
                        <span>{c.level}</span><b>{c.count}</b>
                      </li>
                    ))}
                  </ul>
                </div>
                <div className="rounded-lg bg-slate-50 p-3">
                  <div className="font-semibold text-slate-700">Recorded Searches & Visits</div>
                  <p className="mt-1.5 text-slate-600">Visits: <b>{analytics.visit_activity.total_visits}</b></p>
                  <p className="text-slate-600">Consented Routes: <b>{analytics.search_activity.total_saved_routes}</b></p>
                  {analytics.search_activity.by_mode.map((m) => (
                    <div key={m.mode} className="flex justify-between text-slate-500">
                      <span>{m.mode}</span><span>{m.count}</span>
                    </div>
                  ))}
                </div>
              </div>
              <p className="rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-[11px] text-amber-900">
                {analytics.data_provenance.simulated_notice} {analytics.data_provenance.historical_recorded}
              </p>
            </div>
          </div>
        </>
      )}

      {activeTab === 'hospitals' && (
        <div className="grid gap-4 md:grid-cols-[1fr_360px]">
          <div className="space-y-2.5">
            <h2 className="text-base font-semibold text-slate-900">Hospitals & Verification ({hospitals.length})</h2>
            {hospitals.map((h) => (
              <div key={h.hospital_id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-semibold text-slate-900">{h.hospital_name}</span>
                    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium">{h.hospital_id}</span>
                    {h.is_simulated && <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">Simulated</span>}
                  </div>
                  <div className="text-xs text-slate-500">{h.address}</div>
                  <div className="mt-1 text-xs text-slate-600">
                    Verification: <b>{h.verification_status}</b> · Operating: <b>{h.operating_status}</b>
                  </div>
                </div>
                <div className="flex items-center gap-2 text-xs">
                  {h.verification_status !== 'verified' && (
                    <button
                      type="button"
                      onClick={async () => {
                        await verifyAdminHospital(h.hospital_id, { verification_status: 'verified', reason: 'Admin verified' }, token)
                        loadData()
                      }}
                      className="rounded-lg bg-green-700 px-3 py-1.5 font-medium text-white hover:bg-green-800"
                    >
                      Verify
                    </button>
                  )}
                  {h.verification_status !== 'suspended' && (
                    <button
                      type="button"
                      onClick={() =>
                        setConfirm({
                          title: 'Suspend hospital',
                          message: `Suspend ${h.hospital_name} from patient recommendations?`,
                          danger: true,
                          onConfirm: async () => {
                            await verifyAdminHospital(h.hospital_id, { verification_status: 'suspended', reason: 'Admin suspended' }, token)
                            setConfirm(null)
                            loadData()
                          },
                        })
                      }
                      className="rounded-lg border border-red-200 px-3 py-1.5 font-medium text-red-700 hover:bg-red-50"
                    >
                      Suspend
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>

          <form onSubmit={handleCreateHospital} className="h-fit space-y-3 rounded-xl border border-slate-200 bg-white p-4">
            <h3 className="text-sm font-semibold text-slate-900">Register New Hospital</h3>
            <label className="block text-xs">
              <span className="text-slate-600">Hospital Name</span>
              <input className={inputCls} value={newHosp.hospital_name} onChange={(e) => setNewHosp({ ...newHosp, hospital_name: e.target.value })} required />
            </label>
            <label className="block text-xs">
              <span className="text-slate-600">Address</span>
              <input className={inputCls} value={newHosp.address} onChange={(e) => setNewHosp({ ...newHosp, address: e.target.value })} required />
            </label>
            <div className="grid grid-cols-2 gap-2">
              <label className="block text-xs">
                <span className="text-slate-600">Latitude</span>
                <input className={inputCls} type="number" step="any" value={newHosp.lat} onChange={(e) => setNewHosp({ ...newHosp, lat: e.target.value })} required />
              </label>
              <label className="block text-xs">
                <span className="text-slate-600">Longitude</span>
                <input className={inputCls} type="number" step="any" value={newHosp.lng} onChange={(e) => setNewHosp({ ...newHosp, lng: e.target.value })} required />
              </label>
            </div>
            <label className="block text-xs">
              <span className="text-slate-600">Departments (comma-separated)</span>
              <input className={inputCls} value={newHosp.departments} onChange={(e) => setNewHosp({ ...newHosp, departments: e.target.value })} />
            </label>
            <div className="grid grid-cols-2 gap-2">
              <label className="block text-xs">
                <span className="text-slate-600">General beds</span>
                <input className={inputCls} type="number" min={0} value={newHosp.total_general_beds} onChange={(e) => setNewHosp({ ...newHosp, total_general_beds: e.target.value })} />
              </label>
              <label className="block text-xs">
                <span className="text-slate-600">ER beds</span>
                <input className={inputCls} type="number" min={0} value={newHosp.total_emergency_beds} onChange={(e) => setNewHosp({ ...newHosp, total_emergency_beds: e.target.value })} />
              </label>
            </div>
            <label className="flex items-center gap-2 text-xs text-slate-600">
              <input type="checkbox" checked={newHosp.is_simulated} onChange={(e) => setNewHosp({ ...newHosp, is_simulated: e.target.checked })} />
              Mark as simulated demonstration record
            </label>
            <button className="w-full rounded-lg bg-medical py-2 text-xs font-medium text-white hover:bg-medical-dark">Register Hospital</button>
          </form>
        </div>
      )}

      {(activeTab === 'users' || activeTab === 'staff') && (
        <div className="grid gap-4 md:grid-cols-[1fr_340px]">
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <h2 className="mb-3 text-base font-semibold text-slate-900">
              {activeTab === 'staff' ? 'Hospital Staff Accounts' : 'All Registered Users'}
            </h2>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-200 text-slate-500">
                  <tr>
                    <th className="py-2 pr-3">Name</th>
                    <th className="py-2 pr-3">Email</th>
                    <th className="py-2 pr-3">Role</th>
                    <th className="py-2 pr-3">Hospital</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {users
                    .filter((u) => activeTab !== 'staff' || u.role === 'hospital_staff')
                    .map((u) => (
                      <tr key={u.user_id}>
                        <td className="py-2 pr-3 font-medium text-slate-900">{u.name}</td>
                        <td className="py-2 pr-3 text-slate-600">{u.email}</td>
                        <td className="py-2 pr-3">{u.role}</td>
                        <td className="py-2 pr-3">{u.authorized_hospital_id || '-'}</td>
                        <td className="py-2 pr-3">
                          <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${u.account_status === 'active' ? 'bg-green-50 text-green-800' : 'bg-red-50 text-red-800'}`}>
                            {u.account_status}
                          </span>
                        </td>
                        <td className="py-2">
                          {u.user_id !== me?.user_id && (
                            <button
                              type="button"
                              onClick={() =>
                                setConfirm({
                                  title: u.account_status === 'active' ? 'Suspend user account' : 'Reactivate user account',
                                  message: `Change status for ${u.email}?`,
                                  danger: u.account_status === 'active',
                                  onConfirm: async () => {
                                    await patchAdminUser(
                                      u.user_id,
                                      { account_status: u.account_status === 'active' ? 'suspended' : 'active' },
                                      token,
                                    )
                                    setConfirm(null)
                                    loadData()
                                  },
                                })
                              }
                              className="text-medical hover:underline"
                            >
                              {u.account_status === 'active' ? 'Suspend' : 'Activate'}
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          </div>

          <form onSubmit={handleCreateStaff} className="h-fit space-y-3 rounded-xl border border-slate-200 bg-white p-4">
            <h3 className="text-sm font-semibold text-slate-900">Create Hospital Staff Account</h3>
            <label className="block text-xs">
              <span className="text-slate-600">Full name</span>
              <input className={inputCls} value={newStaff.name} onChange={(e) => setNewStaff({ ...newStaff, name: e.target.value })} required />
            </label>
            <label className="block text-xs">
              <span className="text-slate-600">Email</span>
              <input className={inputCls} type="email" value={newStaff.email} onChange={(e) => setNewStaff({ ...newStaff, email: e.target.value })} required />
            </label>
            <label className="block text-xs">
              <span className="text-slate-600">Temporary Password (min 8 chars)</span>
              <input className={inputCls} type="password" minLength={8} value={newStaff.password} onChange={(e) => setNewStaff({ ...newStaff, password: e.target.value })} required />
            </label>
            <label className="block text-xs">
              <span className="text-slate-600">Assign Hospital</span>
              <select className={inputCls} value={newStaff.authorized_hospital_id} onChange={(e) => setNewStaff({ ...newStaff, authorized_hospital_id: e.target.value })} required>
                <option value="">Select hospital…</option>
                {hospitals.map((h) => (
                  <option key={h.hospital_id} value={h.hospital_id}>{h.hospital_name} ({h.hospital_id})</option>
                ))}
              </select>
            </label>
            <button className="w-full rounded-lg bg-medical py-2 text-xs font-medium text-white hover:bg-medical-dark">Create Staff User</button>
          </form>
        </div>
      )}

      {activeTab === 'audit' && (
        <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-semibold text-slate-900">System Audit Logs ({auditLogs.length})</h2>
            <select
              aria-label="Filter audit logs by hospital"
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
              value={auditHospitalFilter}
              onChange={(e) => setAuditHospitalFilter(e.target.value)}
            >
              <option value="">All hospitals</option>
              {hospitals.map((h) => (
                <option key={h.hospital_id} value={h.hospital_id}>{h.hospital_name}</option>
              ))}
            </select>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>
                  <th className="py-2 pr-3">Timestamp</th>
                  <th className="py-2 pr-3">Hospital</th>
                  <th className="py-2 pr-3">Changed By</th>
                  <th className="py-2 pr-3">Reason</th>
                  <th className="py-2">Updated Fields</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {auditLogs.map((log, i) => (
                  <tr key={`${log.timestamp}-${i}`}>
                    <td className="py-2 pr-3 whitespace-nowrap text-slate-500">{new Date(log.timestamp).toLocaleString()}</td>
                    <td className="py-2 pr-3 font-medium text-slate-900">{log.hospital_name}</td>
                    <td className="py-2 pr-3 text-slate-700">{log.changed_by_name}</td>
                    <td className="py-2 pr-3 text-slate-600">{log.change_reason}</td>
                    <td className="py-2 font-mono text-[11px] text-slate-500">
                      {JSON.stringify(log.updated_values || log.updated_status || {})}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {activeTab === 'settings' && settings && (
        <form
          onSubmit={async (e) => {
            e.preventDefault()
            await patchAdminSettings(
              {
                stale_after_minutes: Number(settings.stale_after_minutes),
                default_radius_km: Number(settings.default_radius_km),
                route_history_retention_days: Number(settings.route_history_retention_days),
                emergency_number: settings.emergency_number,
              },
              token,
            )
            setNotice({ type: 'ok', text: 'System configuration saved.' })
          }}
          className="max-w-lg space-y-3 rounded-xl border border-slate-200 bg-white p-5"
        >
          <h2 className="text-base font-semibold text-slate-900">System Configuration</h2>
          <label className="block text-sm">
            <span className="text-slate-600">Stale data threshold (minutes)</span>
            <input className={inputCls} type="number" min={1} max={1440} value={settings.stale_after_minutes} onChange={(e) => setSettings({ ...settings, stale_after_minutes: e.target.value })} />
          </label>
          <label className="block text-sm">
            <span className="text-slate-600">Default search radius (km)</span>
            <input className={inputCls} type="number" min={1} max={200} value={settings.default_radius_km} onChange={(e) => setSettings({ ...settings, default_radius_km: e.target.value })} />
          </label>
          <label className="block text-sm">
            <span className="text-slate-600">Route history retention (days)</span>
            <input className={inputCls} type="number" min={1} max={365} value={settings.route_history_retention_days} onChange={(e) => setSettings({ ...settings, route_history_retention_days: e.target.value })} />
          </label>
          <label className="block text-sm">
            <span className="text-slate-600">Regional emergency contact number</span>
            <input className={inputCls} value={settings.emergency_number} onChange={(e) => setSettings({ ...settings, emergency_number: e.target.value })} />
          </label>
          <button className="rounded-lg bg-medical px-4 py-2 text-sm font-medium text-white hover:bg-medical-dark">Save Settings</button>
        </form>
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
