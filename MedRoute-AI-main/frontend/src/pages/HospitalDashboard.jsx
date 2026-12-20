import { useCallback, useEffect, useMemo, useState } from 'react'
import ConfirmDialog from '../components/ConfirmDialog.jsx'
import CrowdIndicator from '../components/CrowdIndicator.jsx'
import HospitalCard from '../components/HospitalCard.jsx'
import { useAuth } from '../context/AuthContext.jsx'
import {
  createStaffDepartment,
  fetchStaffBeds,
  fetchStaffDepartments,
  fetchStaffHistory,
  fetchStaffTeam,
  fetchVisits,
  patchStaffBed,
  patchStaffDepartment,
  patchStaffHospitalProfile,
  patchStatus,
  updateVisitStatus,
} from '../services/api.js'
import { LEVEL_META } from '../utils.js'

const FIELDS = [
  ['staffed_patient_capacity', 'Staffed patient capacity (ED)'],
  ['current_emergency_patients', 'Current emergency patients'],
  ['total_general_beds', 'Total general beds'],
  ['occupied_general_beds', 'Occupied general beds'],
  ['total_emergency_beds', 'Total emergency beds'],
  ['occupied_emergency_beds', 'Occupied emergency beds'],
]
const inputCls = 'mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900'

function validate(f) {
  const errors = []
  const n = {}
  for (const [k, label] of FIELDS) {
    if (!/^\d{1,6}$/.test(String(f[k]).trim())) errors.push(`${label} must be a whole number of 0 or more.`)
    else n[k] = Number(f[k])
  }
  if (!errors.length) {
    if (n.occupied_general_beds > n.total_general_beds) errors.push('Occupied general beds cannot exceed total general beds.')
    if (n.occupied_emergency_beds > n.total_emergency_beds) errors.push('Occupied emergency beds cannot exceed total emergency beds.')
  }
  return { errors, n }
}

export default function HospitalDashboard({ hospitals, now, applyHospital, activeTab, onTabChange }) {
  const { token, user } = useAuth()
  const myId = user?.authorized_hospital_id
  const hospital = hospitals.find((h) => h.hospital_id === myId) || null

  const [form, setForm] = useState(null)
  const [changeReason, setChangeReason] = useState('')
  const [opStatus, setOpStatus] = useState('operational')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState(null)
  const [confirm, setConfirm] = useState(null)

  // Staff workspace collections
  const [departments, setDepartments] = useState([])
  const [beds, setBeds] = useState([])
  const [visits, setVisits] = useState([])
  const [history, setHistory] = useState([])
  const [team, setTeam] = useState([])
  const [loadingSub, setLoadingSub] = useState(false)

  // Profile form
  const [prof, setProf] = useState({ hospital_name: '', address: '', facility_type: '', phone: '', email: '', operating_status: 'operational' })
  // New department form
  const [newDept, setNewDept] = useState({ department_name: '', services: '', total_beds: '10', occupied_beds: '0' })
  // Bed edit draft
  const [bedEdits, setBedEdits] = useState({})

  const fillForm = useCallback((h) => {
    if (!h) return
    setForm({
      ...Object.fromEntries(FIELDS.map(([k]) => [k, String(h[k])])),
      emergency_available: Boolean(h.emergency_available),
    })
    setOpStatus(h.operating_status || 'operational')
    setProf({
      hospital_name: h.hospital_name || '',
      address: h.address || '',
      facility_type: h.facility_type || '',
      phone: h.contact_info?.phone || '',
      email: h.contact_info?.email || '',
      operating_status: h.operating_status || 'operational',
    })
  }, [])

  useEffect(() => {
    if (hospital && !form) fillForm(hospital)
  }, [hospital, form, fillForm])

  const loadWorkspaceData = useCallback(async () => {
    if (!token || !myId) return
    setLoadingSub(true)
    try {
      if (activeTab === 'dashboard' || activeTab === 'visits') {
        const v = await fetchVisits({}, token)
        setVisits(v.visits || [])
      }
      if (activeTab === 'departments') {
        const d = await fetchStaffDepartments(myId, token)
        setDepartments(d.departments || [])
      }
      if (activeTab === 'beds') {
        const b = await fetchStaffBeds(myId, token)
        const list = b.bed_inventory || []
        setBeds(list)
        setBedEdits(Object.fromEntries(list.map((inv) => [inv.inventory_id, { total_beds: String(inv.total_beds), occupied_beds: String(inv.occupied_beds) }])))
      }
      if (activeTab === 'history' || activeTab === 'dashboard') {
        const h = await fetchStaffHistory(myId, token)
        setHistory(h.history || [])
      }
      if (activeTab === 'profile') {
        const t = await fetchStaffTeam(myId, token)
        setTeam(t.staff || [])
      }
    } catch (ex) {
      setNotice({ type: 'err', list: [ex.message] })
    } finally {
      setLoadingSub(false)
    }
  }, [token, myId, activeTab])

  useEffect(() => {
    loadWorkspaceData()
  }, [loadWorkspaceData])

  const { errors, n } = useMemo(() => (form ? validate(form) : { errors: [], n: {} }), [form])
  const preview = useMemo(() => {
    if (errors.length || !form) return null
    const idx = n.staffed_patient_capacity > 0 ? Math.round((n.current_emergency_patients / n.staffed_patient_capacity) * 1000) / 10 : null
    const level = idx == null ? 'unknown' : idx < 40 ? 'low' : idx <= 75 ? 'moderate' : 'high'
    return { idx, level, gen: n.total_general_beds - n.occupied_general_beds, er: n.total_emergency_beds - n.occupied_emergency_beds }
  }, [errors, n, form])

  async function executePublish() {
    setBusy(true)
    setNotice(null)
    try {
      const r = await patchStatus(
        myId,
        {
          ...n,
          emergency_available: form.emergency_available,
          operating_status: opStatus,
          expected_version: hospital?.version,
          change_reason: changeReason.trim() || undefined,
        },
        token,
      )
      applyHospital(r.hospital)
      fillForm(r.hospital)
      setChangeReason('')
      setNotice({ type: 'ok', text: `Published v${r.hospital.version} at ${new Date(r.hospital.last_updated).toLocaleTimeString()}.` })
    } catch (ex) {
      if (ex.status === 409 && hospital) fillForm(hospital)
      setNotice({ type: 'err', list: [ex.message] })
    } finally {
      setBusy(false)
    }
  }

  function handlePublishSubmit(e) {
    e.preventDefault()
    if (errors.length) return setNotice({ type: 'err', list: errors })
    if (!form.emergency_available && hospital?.emergency_available) {
      setConfirm({
        title: 'Disable emergency service?',
        message: 'Turning emergency service off will exclude this hospital from emergency recommendations until re-enabled.',
        danger: true,
        onConfirm: () => {
          setConfirm(null)
          executePublish()
        },
      })
      return
    }
    executePublish()
  }

  async function handleProfileSave(e) {
    e.preventDefault()
    setNotice(null)
    try {
      const r = await patchStaffHospitalProfile(myId, { ...prof, expected_version: hospital?.version }, token)
      applyHospital(r.hospital)
      fillForm(r.hospital)
      setNotice({ type: 'ok', text: 'Hospital profile updated.' })
    } catch (ex) {
      setNotice({ type: 'err', list: [ex.message] })
    }
  }

  async function handleAddDepartment(e) {
    e.preventDefault()
    setNotice(null)
    try {
      await createStaffDepartment(
        myId,
        {
          department_name: newDept.department_name.trim(),
          available_services: newDept.services.split(',').map((s) => s.trim()).filter(Boolean),
          total_beds: Number(newDept.total_beds) || 0,
          occupied_beds: Number(newDept.occupied_beds) || 0,
        },
        token,
      )
      setNewDept({ department_name: '', services: '', total_beds: '10', occupied_beds: '0' })
      setNotice({ type: 'ok', text: 'Department added.' })
      loadWorkspaceData()
    } catch (ex) {
      setNotice({ type: 'err', list: [ex.message] })
    }
  }

  async function handleSaveBed(inv) {
    const draft = bedEdits[inv.inventory_id]
    if (!draft) return
    setNotice(null)
    try {
      await patchStaffBed(
        myId,
        inv.inventory_id,
        {
          total_beds: Number(draft.total_beds),
          occupied_beds: Number(draft.occupied_beds),
          expected_version: inv.version,
          change_reason: `Updated ${inv.bed_type} bed inventory`,
        },
        token,
      )
      setNotice({ type: 'ok', text: `Updated ${inv.inventory_id}.` })
      loadWorkspaceData()
    } catch (ex) {
      setNotice({ type: 'err', list: [ex.message] })
      if (ex.status === 409) loadWorkspaceData()
    }
  }

  if (!hospital) {
    return <div className="p-6 text-sm text-slate-600">Loading authorized hospital ({myId || 'unassigned'})…</div>
  }

  return (
    <div className="mx-auto max-w-6xl space-y-4 p-4 md:p-6">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3">
        <div>
          <h1 className="text-base font-bold text-slate-900">{hospital.hospital_name}</h1>
          <p className="text-xs text-slate-500">
            Authorized Hospital ID: <b>{myId}</b> · Record version v{hospital.version} · {hospital.verification_status}
          </p>
        </div>
        <div className="flex items-center gap-2 text-xs">
          <CrowdIndicator level={hospital.display_crowd_level} index={hospital.crowd_index} outdated={hospital.data_status === 'outdated'} />
          <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 font-medium capitalize text-slate-700">
            {hospital.operating_status}
          </span>
        </div>
      </div>

      {notice?.type === 'err' && (
        <ul role="alert" className="list-disc space-y-0.5 rounded-lg border border-red-200 bg-red-50 py-2 pl-7 pr-3 text-xs text-red-800">
          {notice.list.map((m) => <li key={m}>{m}</li>)}
        </ul>
      )}
      {notice?.type === 'ok' && (
        <p role="status" className="rounded-lg border border-green-200 bg-green-50 px-3 py-2 text-xs text-green-800">{notice.text}</p>
      )}

      {activeTab === 'dashboard' && (
        <div className="grid gap-4 md:grid-cols-[1fr_380px]">
          <div className="space-y-4">
            <div className="grid grid-cols-3 gap-3">
              <div className="rounded-xl border border-slate-200 bg-white p-3.5">
                <div className="text-xs text-slate-500">Pending Visit Requests</div>
                <div className="mt-1 text-2xl font-bold text-slate-900">
                  {visits.filter((v) => v.visit_status === 'requested').length}
                </div>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-3.5">
                <div className="text-xs text-slate-500">General Beds Free</div>
                <div className="mt-1 text-2xl font-bold text-medical">{hospital.available_general_beds}</div>
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-3.5">
                <div className="text-xs text-slate-500">ER Beds Free</div>
                <div className="mt-1 text-2xl font-bold text-slate-900">{hospital.available_emergency_beds}</div>
              </div>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-slate-900">Recent Audit Changes</h2>
                <button type="button" onClick={() => onTabChange('history')} className="text-xs text-medical hover:underline">
                  View all
                </button>
              </div>
              <ul className="mt-2 space-y-2 text-xs">
                {history.slice(0, 5).map((h, i) => (
                  <li key={`${h.timestamp}-${i}`} className="flex items-center justify-between border-b border-slate-100 pb-1.5 last:border-0">
                    <span className="text-slate-700"><b>{h.changed_by_name}</b>: {h.change_reason}</span>
                    <span className="text-slate-400">{new Date(h.timestamp).toLocaleString()}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
          <div className="space-y-2">
            <h2 className="text-sm font-semibold text-slate-700">Live view patients see</h2>
            <HospitalCard hospital={hospital} now={now} />
          </div>
        </div>
      )}

      {activeTab === 'availability' && form && (
        <div className="grid gap-4 md:grid-cols-[1fr_380px]">
          <form onSubmit={handlePublishSubmit} className="space-y-4 rounded-xl border border-slate-200 bg-white p-4">
            <h2 className="text-base font-semibold text-slate-900">Availability & Crowd Management</h2>
            <div className="grid gap-3 sm:grid-cols-2">
              {FIELDS.map(([k, label]) => (
                <label key={k} className="block text-sm">
                  <span className="text-slate-600">{label}</span>
                  <input
                    className={inputCls}
                    inputMode="numeric"
                    value={form[k]}
                    onChange={(e) => setForm({ ...form, [k]: e.target.value })}
                  />
                </label>
              ))}
              <label className="block text-sm">
                <span className="text-slate-600">Operating Status</span>
                <select className={inputCls} value={opStatus} onChange={(e) => setOpStatus(e.target.value)}>
                  <option value="operational">Operational</option>
                  <option value="limited">Limited</option>
                  <option value="closed">Closed</option>
                </select>
              </label>
              <label className="block text-sm">
                <span className="text-slate-600">Change reason (audit log)</span>
                <input
                  className={inputCls}
                  maxLength={250}
                  placeholder="e.g. Shift handoff update"
                  value={changeReason}
                  onChange={(e) => setChangeReason(e.target.value)}
                />
              </label>
            </div>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={form.emergency_available}
                onChange={(e) => setForm({ ...form, emergency_available: e.target.checked })}
              />
              Emergency service available
            </label>
            <div className="rounded-lg bg-slate-50 p-3 text-sm">
              <p className="mb-1 text-xs text-slate-500">Calculated preview (concurrency version v{hospital.version})</p>
              {preview ? (
                <div className="flex flex-wrap items-center gap-x-5 gap-y-1">
                  <span>General beds free: <b>{preview.gen}</b></span>
                  <span>Emergency beds free: <b>{preview.er}</b></span>
                  <span className="flex items-center gap-1.5">
                    Crowd: <CrowdIndicator level={preview.level} index={preview.idx} />
                  </span>
                </div>
              ) : (
                <p className="text-xs text-red-700">Fix invalid values above.</p>
              )}
            </div>
            <button disabled={busy || errors.length > 0} className="rounded-lg bg-medical px-4 py-2 text-sm font-medium text-white hover:bg-medical-dark disabled:opacity-50">
              {busy ? 'Publishing…' : 'Publish status'}
            </button>
          </form>
          <section className="space-y-2">
            <h2 className="text-sm font-semibold text-slate-700">Live view patients see</h2>
            <HospitalCard hospital={hospital} now={now} />
            <p className="text-xs text-slate-500">
              Crowd thresholds: {Object.entries(LEVEL_META).slice(0, 3).map(([, m]) => `${m.short} ${m.range}`).join(', ')}.
            </p>
          </section>
        </div>
      )}

      {activeTab === 'profile' && (
        <div className="grid gap-4 md:grid-cols-2">
          <form onSubmit={handleProfileSave} className="space-y-3 rounded-xl border border-slate-200 bg-white p-5">
            <h2 className="text-base font-semibold text-slate-900">Hospital Profile</h2>
            <label className="block text-sm">
              <span className="text-slate-600">Hospital Name</span>
              <input className={inputCls} value={prof.hospital_name} onChange={(e) => setProf({ ...prof, hospital_name: e.target.value })} required />
            </label>
            <label className="block text-sm">
              <span className="text-slate-600">Address</span>
              <input className={inputCls} value={prof.address} onChange={(e) => setProf({ ...prof, address: e.target.value })} required />
            </label>
            <label className="block text-sm">
              <span className="text-slate-600">Facility Type</span>
              <input className={inputCls} value={prof.facility_type} onChange={(e) => setProf({ ...prof, facility_type: e.target.value })} required />
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className="block text-sm">
                <span className="text-slate-600">Desk Phone</span>
                <input className={inputCls} value={prof.phone} onChange={(e) => setProf({ ...prof, phone: e.target.value })} />
              </label>
              <label className="block text-sm">
                <span className="text-slate-600">Desk Email</span>
                <input className={inputCls} type="email" value={prof.email} onChange={(e) => setProf({ ...prof, email: e.target.value })} />
              </label>
            </div>
            <label className="block text-sm">
              <span className="text-slate-600">Operating Status</span>
              <select className={inputCls} value={prof.operating_status} onChange={(e) => setProf({ ...prof, operating_status: e.target.value })}>
                <option value="operational">Operational</option>
                <option value="limited">Limited</option>
                <option value="closed">Closed</option>
              </select>
            </label>
            <button className="rounded-lg bg-medical px-4 py-2 text-sm font-medium text-white hover:bg-medical-dark">Save Profile</button>
          </form>
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <h2 className="text-base font-semibold text-slate-900">Assigned Staff Accounts</h2>
            <ul className="mt-3 space-y-2 text-xs">
              {team.map((m) => (
                <li key={m.user_id} className="flex items-center justify-between rounded-lg border border-slate-200 p-2.5">
                  <div>
                    <div className="font-semibold text-slate-900">{m.name}</div>
                    <div className="text-slate-500">{m.email}</div>
                  </div>
                  <span className="rounded-full bg-green-50 px-2 py-0.5 font-medium text-green-800">{m.account_status}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {activeTab === 'departments' && (
        <div className="grid gap-4 md:grid-cols-[1fr_340px]">
          <div className="space-y-2.5">
            <h2 className="text-base font-semibold text-slate-900">Hospital Departments ({departments.length})</h2>
            {loadingSub && <p className="text-xs text-slate-500">Loading…</p>}
            {departments.map((d) => (
              <div key={d.department_id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-3.5">
                <div>
                  <div className="text-sm font-semibold text-slate-900">{d.department_name}</div>
                  <div className="text-xs text-slate-500">{(d.available_services || []).join(', ') || 'General services'}</div>
                </div>
                <select
                  aria-label={`Status for ${d.department_name}`}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs"
                  value={d.department_status}
                  onChange={async (e) => {
                    await patchStaffDepartment(myId, d.department_id, { department_status: e.target.value }, token)
                    loadWorkspaceData()
                  }}
                >
                  <option value="active">Active</option>
                  <option value="limited">Limited</option>
                  <option value="closed">Closed</option>
                </select>
              </div>
            ))}
          </div>
          <form onSubmit={handleAddDepartment} className="h-fit space-y-3 rounded-xl border border-slate-200 bg-white p-4">
            <h3 className="text-sm font-semibold text-slate-900">Add Department</h3>
            <label className="block text-xs">
              <span className="text-slate-600">Department Name</span>
              <input className={inputCls} value={newDept.department_name} onChange={(e) => setNewDept({ ...newDept, department_name: e.target.value })} required />
            </label>
            <label className="block text-xs">
              <span className="text-slate-600">Services (comma-separated)</span>
              <input className={inputCls} placeholder="ECG, ICU" value={newDept.services} onChange={(e) => setNewDept({ ...newDept, services: e.target.value })} />
            </label>
            <div className="grid grid-cols-2 gap-2">
              <label className="block text-xs">
                <span className="text-slate-600">Total beds</span>
                <input className={inputCls} type="number" min={0} value={newDept.total_beds} onChange={(e) => setNewDept({ ...newDept, total_beds: e.target.value })} />
              </label>
              <label className="block text-xs">
                <span className="text-slate-600">Occupied</span>
                <input className={inputCls} type="number" min={0} value={newDept.occupied_beds} onChange={(e) => setNewDept({ ...newDept, occupied_beds: e.target.value })} />
              </label>
            </div>
            <button className="w-full rounded-lg bg-medical py-2 text-xs font-medium text-white hover:bg-medical-dark">Add Department</button>
          </form>
        </div>
      )}

      {activeTab === 'beds' && (
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <h2 className="mb-3 text-base font-semibold text-slate-900">Bed Inventory (Optimistic Locking Enabled)</h2>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>
                  <th className="py-2 pr-3">Pool</th>
                  <th className="py-2 pr-3">Version</th>
                  <th className="py-2 pr-3">Total Beds</th>
                  <th className="py-2 pr-3">Occupied Beds</th>
                  <th className="py-2 pr-3">Available</th>
                  <th className="py-2">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {beds.map((inv) => {
                  const d = bedEdits[inv.inventory_id] || { total_beds: inv.total_beds, occupied_beds: inv.occupied_beds }
                  const avail = Math.max(0, Number(d.total_beds || 0) - Number(d.occupied_beds || 0))
                  return (
                    <tr key={inv.inventory_id}>
                      <td className="py-2 pr-3 font-medium text-slate-900">
                        {inv.department_name ? `${inv.department_name} (${inv.bed_type})` : `${inv.bed_type.toUpperCase()} Pool`}
                      </td>
                      <td className="py-2 pr-3 text-slate-500">v{inv.version}</td>
                      <td className="py-2 pr-3">
                        <input
                          type="number"
                          min={0}
                          className="w-20 rounded border border-slate-300 px-2 py-1"
                          value={d.total_beds}
                          onChange={(e) => setBedEdits({ ...bedEdits, [inv.inventory_id]: { ...d, total_beds: e.target.value } })}
                        />
                      </td>
                      <td className="py-2 pr-3">
                        <input
                          type="number"
                          min={0}
                          className="w-20 rounded border border-slate-300 px-2 py-1"
                          value={d.occupied_beds}
                          onChange={(e) => setBedEdits({ ...bedEdits, [inv.inventory_id]: { ...d, occupied_beds: e.target.value } })}
                        />
                      </td>
                      <td className="py-2 pr-3 font-semibold text-medical">{avail}</td>
                      <td className="py-2">
                        <button type="button" onClick={() => handleSaveBed(inv)} className="rounded bg-medical px-2.5 py-1 text-white hover:bg-medical-dark">
                          Save
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {activeTab === 'visits' && (
        <div className="space-y-2.5">
          <h2 className="text-base font-semibold text-slate-900">Incoming Visit Requests ({visits.length})</h2>
          {visits.length === 0 && <div className="rounded-xl border border-slate-200 bg-white p-6 text-center text-sm text-slate-500">No visit requests for this hospital.</div>}
          {visits.map((v) => (
            <div key={v.visit_id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4">
              <div>
                <div className="flex items-center gap-2">
                  <span className="text-sm font-semibold text-slate-900">{v.patient_name}</span>
                  <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium uppercase text-slate-700">{v.visit_status}</span>
                </div>
                <div className="mt-0.5 text-xs text-slate-600">
                  Need: <b>{v.need_type}</b>
                  {v.department_name ? ` · Dept: ${v.department_name}` : ''}
                  {v.note ? ` · Note: "${v.note}"` : ''}
                </div>
                <div className="mt-1 text-[11px] text-slate-400">{new Date(v.created_at).toLocaleString()}</div>
              </div>
              <div className="flex items-center gap-2">
                {v.visit_status === 'requested' && (
                  <button
                    type="button"
                    onClick={async () => {
                      await updateVisitStatus(v.visit_id, { visit_status: 'acknowledged', staff_note: 'Desk notified' }, token)
                      loadWorkspaceData()
                    }}
                    className="rounded-lg bg-medical px-3 py-1.5 text-xs font-medium text-white hover:bg-medical-dark"
                  >
                    Acknowledge
                  </button>
                )}
                {v.visit_status === 'acknowledged' && (
                  <button
                    type="button"
                    onClick={async () => {
                      await updateVisitStatus(v.visit_id, { visit_status: 'completed' }, token)
                      loadWorkspaceData()
                    }}
                    className="rounded-lg bg-green-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-green-800"
                  >
                    Mark Completed
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {activeTab === 'history' && (
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <h2 className="mb-3 text-base font-semibold text-slate-900">Hospital Status History</h2>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>
                  <th className="py-2 pr-3">Timestamp</th>
                  <th className="py-2 pr-3">Updated By</th>
                  <th className="py-2 pr-3">Reason</th>
                  <th className="py-2">Updated Snapshot</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {history.map((row, i) => (
                  <tr key={`${row.timestamp}-${i}`}>
                    <td className="py-2 pr-3 whitespace-nowrap text-slate-500">{new Date(row.timestamp).toLocaleString()}</td>
                    <td className="py-2 pr-3 font-medium text-slate-800">{row.changed_by_name}</td>
                    <td className="py-2 pr-3 text-slate-700">{row.change_reason}</td>
                    <td className="py-2 font-mono text-[11px] text-slate-600">
                      {JSON.stringify(row.updated_values || row.updated_status || {})}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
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
