import { useCallback, useEffect, useMemo, useState } from 'react'
import HospitalMap from '../components/HospitalMap.jsx'
import HospitalCard from '../components/HospitalCard.jsx'
import RoutePanel from '../components/RoutePanel.jsx'
import { Legend } from '../components/CrowdIndicator.jsx'
import { useAuth } from '../context/AuthContext.jsx'
import {
  createVisit,
  fetchDepartments,
  fetchRecommendations,
  fetchRoute,
  fetchRouteCapabilities,
  fetchSavedHospitals,
  removeSavedHospital,
  saveHospital,
} from '../services/api.js'
import { DEMO_LOCATIONS, displayLevel, haversineKm, isOutdated } from '../utils.js'
import PatientWorkspace from './PatientWorkspace.jsx'

const GEO_ERRORS = {
  1: 'Location permission was denied.',
  2: 'Your position is currently unavailable.',
  3: 'The location request timed out.',
}
const field = 'rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-800'

export default function PatientPortal({ hospitals, loaded, error, recentUpdateId, now, activeTab, onTabChange, onRequireAuth }) {
  const { token, user } = useAuth()

  const [location, setLocation] = useState(null) // {lat,lng,source:'gps'|'demo',name?,accuracy?}
  const [geoError, setGeoError] = useState(null)
  const [geoBusy, setGeoBusy] = useState(false)

  // Discovery & recommendation filters
  const [need, setNeed] = useState('emergency')
  const [query, setQuery] = useState('')
  const [departmentFilter, setDepartmentFilter] = useState('all')
  const [minBeds, setMinBeds] = useState(0)
  const [radiusKm, setRadiusKm] = useState(25)
  const [crowdFilter, setCrowdFilter] = useState('all')
  const [statusFilter, setStatusFilter] = useState('all')
  const [emergencyOnly, setEmergencyOnly] = useState(false)
  const [sort, setSort] = useState('recommended')
  const [circles, setCircles] = useState(true)
  const [networkDepartments, setNetworkDepartments] = useState([])

  // Selection & recommendations
  const [highlightId, setHighlightId] = useState(null)
  const [focus, setFocus] = useState(null)
  const [recs, setRecs] = useState(null)
  const [recError, setRecError] = useState(null)

  // Integrated road routing state
  const [routeTargetId, setRouteTargetId] = useState(null)
  const [routeMode, setRouteMode] = useState('driving')
  const [supportedModes, setSupportedModes] = useState(['driving'])
  const [routeData, setRouteData] = useState(null)
  const [selectedRouteIndex, setSelectedRouteIndex] = useState(0)
  const [routeLoading, setRouteLoading] = useState(false)
  const [routeError, setRouteError] = useState(null)

  // Patient saved hospitals & visit modal
  const [savedIds, setSavedIds] = useState(new Set())
  const [visitModalHosp, setVisitModalHosp] = useState(null)
  const [visitDeptId, setVisitDeptId] = useState('')
  const [visitNeed, setVisitNeed] = useState('general')
  const [visitNote, setVisitNote] = useState('')
  const [visitNotice, setVisitNotice] = useState(null)

  useEffect(() => {
    fetchDepartments()
      .then((r) => setNetworkDepartments(r.departments || []))
      .catch(() => {})
  }, [hospitals.length])

  useEffect(() => {
    fetchRouteCapabilities()
      .then((r) => {
        if (Array.isArray(r?.supported_modes) && r.supported_modes.length > 0) {
          setSupportedModes(r.supported_modes)
          setRouteMode((prev) => (r.supported_modes.includes(prev) ? prev : r.supported_modes[0]))
        }
      })
      .catch(() => {})
  }, [])

  useEffect(() => {
    if (!token || user?.role !== 'patient') {
      setSavedIds(new Set())
      return
    }
    fetchSavedHospitals(token)
      .then((r) => setSavedIds(new Set((r.saved_hospitals || []).map((s) => s.hospital_id))))
      .catch(() => {})
  }, [token, user?.role])

  function enableLocation() {
    if (!('geolocation' in navigator)) {
      setGeoError('This browser does not support location. Choose a demo location instead.')
      return
    }
    setGeoBusy(true)
    setGeoError(null)
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLocation({ lat: pos.coords.latitude, lng: pos.coords.longitude, source: 'gps', accuracy: pos.coords.accuracy })
        setGeoBusy(false)
      },
      (err) => {
        setGeoBusy(false)
        setGeoError(`${GEO_ERRORS[err.code] || 'Could not get your location.'} Choose a demo location instead.`)
      },
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 30000 },
    )
  }

  function chooseDemo(e) {
    const d = DEMO_LOCATIONS[Number(e.target.value)]
    if (d) {
      setLocation({ lat: d.lat, lng: d.lng, source: 'demo', name: d.name })
      setGeoError(null)
    }
  }

  const liveKey = hospitals.map((h) => `${h.hospital_id}${h.last_updated}${isOutdated(h, now) ? 'x' : ''}`).join('|')
  useEffect(() => {
    if (!location || !hospitals.length) {
      setRecs(null)
      return undefined
    }
    let cancelled = false
    const t = setTimeout(() => {
      fetchRecommendations({
        lat: location.lat,
        lng: location.lng,
        need,
        radius_km: radiusKm,
        department: departmentFilter,
        min_beds: minBeds > 0 ? minBeds : undefined,
        crowd_level: crowdFilter,
        operating_status: statusFilter,
        q: query.trim() || undefined,
      })
        .then((r) => !cancelled && (setRecs(r), setRecError(null)))
        .catch((e) => !cancelled && setRecError(e.message))
    }, 200)
    return () => {
      cancelled = true
      clearTimeout(t)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location, need, radiusKm, departmentFilter, minBeds, crowdFilter, statusFilter, query, liveKey])

  const loadRoadRoute = useCallback(
    async (hid, orig, mode) => {
      const target = hospitals.find((h) => h.hospital_id === hid)
      if (!target || !orig) {
        setRouteData(null)
        setRouteError(null)
        return
      }
      setRouteLoading(true)
      setRouteError(null)
      setSelectedRouteIndex(0)
      try {
        const res = await fetchRoute(
          {
            origin_lat: orig.lat,
            origin_lng: orig.lng,
            dest_lat: target.lat,
            dest_lng: target.lng,
            mode,
            alternatives: true,
            hospital_id: target.hospital_id,
          },
          token,
        )
        setRouteData(res)
      } catch (ex) {
        setRouteData(null)
        setRouteError(ex.message)
      } finally {
        setRouteLoading(false)
      }
    },
    [hospitals, token],
  )

  // Recalculate automatically when target, origin, or travel mode changes
  useEffect(() => {
    if (!routeTargetId) {
      setRouteData(null)
      setRouteError(null)
      return
    }
    if (location) {
      loadRoadRoute(routeTargetId, location, routeMode)
    }
  }, [routeTargetId, location, routeMode, loadRoadRoute])

  const handleRouteHospital = useCallback(
    (hid) => {
      setHighlightId(hid)
      setRouteTargetId(hid)
      setFocus({ id: hid, n: Date.now() })
      if (activeTab === 'find' || activeTab === 'departments' || activeTab === 'saved' || activeTab === 'visits' || activeTab === 'profile') {
        onTabChange('map')
      }
    },
    [activeTab, onTabChange],
  )

  const rankById = useMemo(() => new Map((recs?.ranked || []).map((r) => [r.hospital_id, r])), [recs])
  const topId = recs?.ranked?.[0]?.hospital_id || null
  const routeTargetHospital = useMemo(
    () => hospitals.find((h) => h.hospital_id === routeTargetId) || null,
    [hospitals, routeTargetId],
  )

  const netStats = useMemo(() => {
    const live = hospitals.filter((h) => !isOutdated(h, now))
    const freeGen = live.reduce((s, h) => s + (h.available_general_beds || 0), 0)
    const freeEr = live.reduce((s, h) => s + (h.available_emergency_beds || 0), 0)
    return { total: hospitals.length, live: live.length, freeGen, freeEr }
  }, [hospitals, now])

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase()
    let list = hospitals.map((h) => ({
      h,
      d: location ? haversineKm(location.lat, location.lng, h.lat, h.lng) : null,
      level: displayLevel(h, now),
    }))
    if (q) list = list.filter(({ h }) => `${h.hospital_name} ${h.address}`.toLowerCase().includes(q))
    if (departmentFilter !== 'all') {
      const target = departmentFilter.toLowerCase()
      list = list.filter(({ h }) => {
        if (h.department_details?.length) {
          return h.department_details.some(
            (dep) => dep.department_name.toLowerCase() === target && dep.department_status !== 'closed',
          )
        }
        return (h.departments || []).some((d) => d.toLowerCase() === target)
      })
    }
    if (minBeds > 0) {
      list = list.filter(({ h }) =>
        need === 'emergency' ? (h.available_emergency_beds || 0) >= minBeds : (h.available_general_beds || 0) >= minBeds,
      )
    }
    if (location) list = list.filter((r) => r.d <= radiusKm)
    if (crowdFilter !== 'all') list = list.filter((r) => r.level === crowdFilter)
    if (statusFilter !== 'all') list = list.filter(({ h }) => (h.operating_status || 'operational') === statusFilter)
    if (emergencyOnly) list = list.filter(({ h }) => h.emergency_available && !isOutdated(h, now))

    const byDist = (a, b) => (a.d ?? 0) - (b.d ?? 0) || a.h.hospital_name.localeCompare(b.h.hospital_name)
    if (sort === 'crowd') list.sort((a, b) => (a.h.crowd_index ?? 1e9) - (b.h.crowd_index ?? 1e9))
    else if (sort === 'beds') {
      list.sort((a, b) => {
        const ba = need === 'emergency' ? a.h.available_emergency_beds : a.h.available_general_beds
        const bb = need === 'emergency' ? b.h.available_emergency_beds : b.h.available_general_beds
        return (bb || 0) - (ba || 0)
      })
    } else if (sort === 'distance' || !recs) list.sort(byDist)
    else
      list.sort((a, b) => {
        const ra = rankById.get(a.h.hospital_id)?.rank ?? 1e6
        const rb = rankById.get(b.h.hospital_id)?.rank ?? 1e6
        return ra - rb || byDist(a, b)
      })
    return list
  }, [hospitals, location, now, query, departmentFilter, minBeds, need, radiusKm, crowdFilter, statusFilter, emergencyOnly, sort, recs, rankById])

  const departmentCatalog = useMemo(() => {
    const map = new Map()
    hospitals.forEach((h) => {
      const details = h.department_details?.length
        ? h.department_details
        : (h.departments || []).map((name) => ({ department_name: name, department_status: 'active', available_services: [] }))
      details.forEach((dep) => {
        const entry = map.get(dep.department_name) || { name: dep.department_name, hospitals: [], services: new Set() }
        entry.hospitals.push({ hospital: h, status: dep.department_status || 'active' })
        ;(dep.available_services || []).forEach((s) => entry.services.add(s))
        map.set(dep.department_name, entry)
      })
    })
    return Array.from(map.values()).sort((a, b) => a.name.localeCompare(b.name))
  }, [hospitals])

  async function toggleSave(hospitalId, currentlySaved) {
    if (!token || user?.role !== 'patient') {
      onRequireAuth?.()
      return
    }
    if (currentlySaved) {
      await removeSavedHospital(hospitalId, token)
      setSavedIds((prev) => {
        const next = new Set(prev)
        next.delete(hospitalId)
        return next
      })
    } else {
      await saveHospital({ hospital_id: hospitalId }, token)
      setSavedIds((prev) => new Set(prev).add(hospitalId))
    }
  }

  function openVisitModal(h) {
    if (!token || user?.role !== 'patient') {
      onRequireAuth?.()
      return
    }
    setVisitModalHosp(h)
    setVisitDeptId('')
    setVisitNeed(need)
    setVisitNote('')
    setVisitNotice(null)
  }

  async function submitVisitRequest(e) {
    e.preventDefault()
    if (!visitModalHosp) return
    try {
      await createVisit(
        {
          hospital_id: visitModalHosp.hospital_id,
          department_id: visitDeptId || null,
          need_type: visitNeed,
          note: visitNote.trim() || null,
        },
        token,
      )
      setVisitModalHosp(null)
      onTabChange('visits')
    } catch (ex) {
      setVisitNotice(ex.message)
    }
  }

  if (['saved', 'visits', 'notifications', 'profile'].includes(activeTab)) {
    if (!token || user?.role !== 'patient') {
      return (
        <div className="mx-auto max-w-md p-6 text-center">
          <p className="text-sm text-slate-600">Sign in as a patient to access your saved hospitals, visits, and profile.</p>
          <button
            type="button"
            onClick={onRequireAuth}
            className="mt-3 rounded-lg bg-medical px-4 py-2 text-sm font-medium text-white hover:bg-medical-dark"
          >
            Sign in / Register
          </button>
        </div>
      )
    }
    return <PatientWorkspace section={activeTab} now={now} onRouteToHospital={handleRouteHospital} />
  }

  if (activeTab === 'departments') {
    return (
      <div className="mx-auto max-w-5xl space-y-4 p-4 md:p-6">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">Medical Departments Directory</h2>
          <p className="text-xs text-slate-500">
            Browse available departments across the network and filter hospitals offering the care you need.
          </p>
        </div>
        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
          {departmentCatalog.map((dept) => {
            const activeCount = dept.hospitals.filter((x) => x.status !== 'closed' && !isOutdated(x.hospital, now)).length
            return (
              <div key={dept.name} className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-4">
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-sm font-semibold text-slate-900">{dept.name}</h3>
                    <span className="rounded-full bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-medical">
                      {activeCount} live / {dept.hospitals.length} total
                    </span>
                  </div>
                  {dept.services.size > 0 && (
                    <p className="mt-1.5 text-xs text-slate-500">Services: {Array.from(dept.services).join(', ')}</p>
                  )}
                  <ul className="mt-2.5 space-y-1 text-xs">
                    {dept.hospitals.map(({ hospital: h, status }) => (
                      <li key={h.hospital_id} className="flex items-center justify-between gap-2 text-slate-700">
                        <span className="truncate">{h.hospital_name}</span>
                        <span className="shrink-0 text-[11px] text-slate-500">{status}</span>
                      </li>
                    ))}
                  </ul>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setDepartmentFilter(dept.name)
                    onTabChange('find')
                  }}
                  className="mt-3 w-full rounded-lg border border-medical px-3 py-1.5 text-xs font-medium text-medical hover:bg-medical-light"
                >
                  Filter Hospitals with {dept.name}
                </button>
              </div>
            )
          })}
        </div>
      </div>
    )
  }

  const filterBar = (
    <div className="grid grid-cols-2 gap-2">
      <input
        className={`${field} col-span-2`}
        placeholder="Search hospital name or address"
        aria-label="Search hospitals"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      <select className={field} aria-label="Department filter" value={departmentFilter} onChange={(e) => setDepartmentFilter(e.target.value)}>
        <option value="all">All departments</option>
        {networkDepartments.map((d) => (
          <option key={d} value={d}>{d}</option>
        ))}
      </select>
      <select className={field} aria-label="Crowd filter" value={crowdFilter} onChange={(e) => setCrowdFilter(e.target.value)}>
        <option value="all">All crowd levels</option>
        <option value="low">Low crowd</option>
        <option value="moderate">Moderate crowd</option>
        <option value="high">High crowd</option>
        <option value="unknown">Unavailable / outdated</option>
      </select>
      <select className={field} aria-label="Hospital status filter" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
        <option value="all">All statuses</option>
        <option value="operational">Operational</option>
        <option value="limited">Limited</option>
        <option value="closed">Closed</option>
      </select>
      <select className={field} aria-label="Sort hospitals" value={sort} onChange={(e) => setSort(e.target.value)}>
        <option value="recommended">Sort: best match</option>
        <option value="distance">Sort: nearest</option>
        <option value="beds">Sort: most free beds</option>
        <option value="crowd">Sort: lowest crowd</option>
      </select>
      <label className="flex items-center justify-between gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-700">
        <span>Min beds</span>
        <input
          type="number"
          min={0}
          max={500}
          aria-label="Minimum available beds"
          className="w-14 text-right font-medium text-slate-900 focus:outline-none"
          value={minBeds}
          onChange={(e) => setMinBeds(Math.max(0, Number(e.target.value) || 0))}
        />
      </label>
      <label className="flex items-center justify-between gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-700">
        <span>Radius (km)</span>
        <select
          aria-label="Search radius"
          className="bg-transparent font-medium text-slate-900 focus:outline-none"
          value={radiusKm}
          onChange={(e) => setRadiusKm(Number(e.target.value))}
        >
          {[5, 10, 25, 50, 100].map((km) => (
            <option key={km} value={km}>{km} km</option>
          ))}
        </select>
      </label>
      <label className="flex items-center gap-2 text-xs text-slate-700">
        <input type="checkbox" checked={emergencyOnly} onChange={(e) => setEmergencyOnly(e.target.checked)} />
        Emergency available only
      </label>
      <label className="flex items-center gap-2 text-xs text-slate-700">
        <input type="checkbox" checked={circles} onChange={(e) => setCircles(e.target.checked)} />
        Crowd circles on map
      </label>
    </div>
  )

  const locationToolbar = (
    <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-2.5">
      <select aria-label="Demo location" className={field} value="" onChange={chooseDemo}>
        <option value="">Choose demo area…</option>
        {DEMO_LOCATIONS.map((d, i) => (
          <option key={d.name} value={i}>{d.name}</option>
        ))}
      </select>
      <button
        type="button"
        onClick={enableLocation}
        disabled={geoBusy}
        className="rounded-lg bg-medical px-3 py-1.5 text-xs font-medium text-white hover:bg-medical-dark disabled:opacity-60"
      >
        {geoBusy ? 'Locating…' : 'Use My GPS'}
      </button>
      {location && (
        <span className="text-xs text-slate-600">
          {location.source === 'gps' ? (
            <b className="text-blue-700">Real GPS active</b>
          ) : (
            <b className="text-amber-700">Demo: {location.name}</b>
          )}
        </span>
      )}
    </div>
  )

  const visitModal = visitModalHosp && (
    <div className="fixed inset-0 z-[2000] flex items-center justify-center bg-slate-900/50 p-4" role="dialog" aria-modal="true">
      <form onSubmit={submitVisitRequest} className="w-full max-w-md space-y-3 rounded-xl border border-slate-200 bg-white p-5 shadow-xl">
        <h3 className="text-base font-semibold text-slate-900">Request Visit — {visitModalHosp.hospital_name}</h3>
        <p className="rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-900">
          This notifies the hospital desk of your intended arrival. It is <b>not</b> a confirmed medical appointment or admission guarantee.
        </p>
        <label className="block text-sm">
          <span className="text-slate-600">Need type</span>
          <select className={`${field} mt-1 w-full`} value={visitNeed} onChange={(e) => setVisitNeed(e.target.value)}>
            <option value="emergency">Emergency</option>
            <option value="general">General Bed</option>
            <option value="outpatient">Outpatient</option>
          </select>
        </label>
        {visitModalHosp.department_details?.length > 0 && (
          <label className="block text-sm">
            <span className="text-slate-600">Department (optional)</span>
            <select className={`${field} mt-1 w-full`} value={visitDeptId} onChange={(e) => setVisitDeptId(e.target.value)}>
              <option value="">Any / General desk</option>
              {visitModalHosp.department_details
                .filter((d) => d.department_status !== 'closed')
                .map((d) => (
                  <option key={d.department_id} value={d.department_id}>{d.department_name}</option>
                ))}
            </select>
          </label>
        )}
        <label className="block text-sm">
          <span className="text-slate-600">Arrival note (optional, non-clinical)</span>
          <input
            className={`${field} mt-1 w-full`}
            maxLength={200}
            placeholder="e.g., Arriving in ~20 mins"
            value={visitNote}
            onChange={(e) => setVisitNote(e.target.value)}
          />
        </label>
        {visitNotice && <p className="text-xs text-red-700">{visitNotice}</p>}
        <div className="flex justify-end gap-2 pt-2">
          <button type="button" onClick={() => setVisitModalHosp(null)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm text-slate-700">
            Cancel
          </button>
          <button type="submit" className="rounded-lg bg-medical px-4 py-1.5 text-sm font-medium text-white hover:bg-medical-dark">
            Send Request
          </button>
        </div>
      </form>
    </div>
  )

  if (activeTab === 'find') {
    return (
      <div className="mx-auto max-w-6xl space-y-4 p-4 md:p-6">
        <div className="grid gap-3 md:grid-cols-2">
          {locationToolbar}
          <div className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs text-slate-600">
            <span><b className="text-slate-900">{netStats.live}/{netStats.total}</b> hospitals live</span>
            <span><b className="text-slate-900">{netStats.freeGen}</b> general · <b className="text-slate-900">{netStats.freeEr}</b> ER beds free</span>
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-base font-semibold text-slate-900">Find Hospitals ({rows.length})</h2>
            <div className="inline-flex overflow-hidden rounded-lg border border-slate-300 text-xs" role="group" aria-label="Looking for">
              {[['emergency', 'Emergency'], ['general', 'General bed']].map(([v, l]) => (
                <button
                  key={v}
                  type="button"
                  onClick={() => setNeed(v)}
                  className={`px-3 py-1.5 ${need === v ? 'bg-medical text-white' : 'bg-white text-slate-700 hover:bg-slate-100'}`}
                >
                  {l}
                </button>
              ))}
            </div>
          </div>
          {filterBar}
        </div>
        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
          {rows.map(({ h, d }) => (
            <HospitalCard
              key={h.hospital_id}
              hospital={h}
              now={now}
              distanceKm={d}
              roadRoute={routeTargetId === h.hospital_id ? routeData?.routes?.[selectedRouteIndex] : null}
              rank={rankById.get(h.hospital_id)}
              selected={highlightId === h.hospital_id}
              justUpdated={recentUpdateId === h.hospital_id}
              isSaved={savedIds.has(h.hospital_id)}
              onSelect={(id) => setHighlightId(id)}
              onRoute={handleRouteHospital}
              onToggleSave={toggleSave}
              onRequestVisit={openVisitModal}
            />
          ))}
        </div>
        {visitModal}
      </div>
    )
  }

  // Default: 'dashboard' or 'map' split view with interactive Leaflet map + RoutePanel
  return (
    <div className="flex h-[calc(100vh-58px)] min-h-0 flex-col md:flex-row">
      <section className="relative h-[44vh] shrink-0 md:order-2 md:h-auto md:flex-1">
        <HospitalMap
          hospitals={hospitals}
          location={location}
          selected={focus}
          activeHospitalId={routeTargetId || highlightId}
          recommendedId={topId}
          now={now}
          showCircles={circles}
          routeData={routeData}
          selectedRouteIndex={selectedRouteIndex}
          onSelectRouteIndex={setSelectedRouteIndex}
          onMarkerClick={setHighlightId}
          onRouteHospital={handleRouteHospital}
        />
        <div className="absolute bottom-3 left-3 z-[500]">
          <Legend />
        </div>
      </section>

      <aside className="min-h-0 flex-1 space-y-3 overflow-y-auto border-slate-200 bg-slate-50 p-3 md:order-1 md:w-[445px] md:flex-none md:border-r">
        {locationToolbar}
        {geoError && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">{geoError}</p>}
        {error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">{error}</p>}

        {loaded && netStats.total > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-600">
            <span><b className="text-slate-900">{netStats.live}/{netStats.total}</b> hospitals live</span>
            <span><b className="text-slate-900">{netStats.freeGen}</b> general · <b className="text-slate-900">{netStats.freeEr}</b> ER beds free</span>
          </div>
        )}

        <RoutePanel
          hospital={routeTargetHospital}
          origin={location}
          mode={routeMode}
          supportedModes={supportedModes}
          onModeChange={setRouteMode}
          routeData={routeData}
          selectedRouteIndex={selectedRouteIndex}
          onSelectRouteIndex={setSelectedRouteIndex}
          loading={routeLoading}
          error={routeError}
          onRetry={() => loadRoadRoute(routeTargetId, location, routeMode)}
          onClear={() => {
            setRouteTargetId(null)
            setRouteData(null)
            setRouteError(null)
          }}
        />

        <div className="rounded-xl border border-slate-200 bg-white p-3">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-slate-900">Suggested Hospital</h2>
            <div className="inline-flex overflow-hidden rounded-lg border border-slate-300 text-xs" role="group" aria-label="Looking for">
              {[['emergency', 'Emergency'], ['general', 'General bed']].map(([v, l]) => (
                <button
                  key={v}
                  type="button"
                  onClick={() => setNeed(v)}
                  aria-pressed={need === v}
                  className={`px-2.5 py-1.5 ${need === v ? 'bg-medical text-white' : 'bg-white text-slate-700 hover:bg-slate-100'}`}
                >
                  {l}
                </button>
              ))}
            </div>
          </div>
          {!location && (
            <p className="mt-2 text-xs text-slate-500">
              Enable GPS or pick a demo area to rank nearby hospitals and calculate integrated road routes.
            </p>
          )}
          {recError && <p className="mt-2 text-xs text-red-700">{recError}</p>}
          {recs && recs.ranked.length > 0 && (
            <div className="mt-2 space-y-1.5 text-xs text-slate-700">
              <p>
                <b>{recs.ranked[0].hospital_name}</b> ranks first ({Math.round(recs.ranked[0].score)}/100).{' '}
                {recs.ranked[0].explanation}
              </p>
              <button
                type="button"
                onClick={() => handleRouteHospital(recs.ranked[0].hospital_id)}
                className="rounded-md bg-medical px-3 py-1 text-xs font-medium text-white hover:bg-medical-dark"
              >
                Route to Best Match
              </button>
            </div>
          )}
          {recs && recs.ranked.length === 0 && <p className="mt-2 text-xs text-slate-700">{recs.message}</p>}
          {recs && recs.excluded.length > 0 && (
            <details className="mt-2 text-xs text-slate-600">
              <summary className="cursor-pointer">{recs.excluded.length} excluded from recommendations</summary>
              <ul className="mt-1 space-y-0.5">
                {recs.excluded.map((e) => (
                  <li key={e.hospital_id}><b>{e.hospital_name}:</b> {e.reason}</li>
                ))}
              </ul>
            </details>
          )}
          <p className="mt-2 text-[11px] text-slate-400">
            Based on hospital-reported availability, not a clinical diagnosis or admission guarantee. In an emergency call 112.
          </p>
        </div>

        {filterBar}

        {!loaded && <p className="text-sm text-slate-500">Loading hospitals…</p>}
        {loaded && hospitals.length > 0 && rows.length === 0 && (
          <p className="rounded-lg border border-slate-200 bg-white p-3 text-sm text-slate-600">No hospitals match these filters.</p>
        )}
        <div className="space-y-2.5">
          {rows.map(({ h, d }) => (
            <HospitalCard
              key={h.hospital_id}
              hospital={h}
              now={now}
              distanceKm={d}
              roadRoute={routeTargetId === h.hospital_id ? routeData?.routes?.[selectedRouteIndex] : null}
              rank={rankById.get(h.hospital_id)}
              selected={highlightId === h.hospital_id}
              justUpdated={recentUpdateId === h.hospital_id}
              isSaved={savedIds.has(h.hospital_id)}
              onSelect={(id) => {
                setHighlightId(id)
                setFocus({ id, n: Date.now() })
              }}
              onRoute={handleRouteHospital}
              onToggleSave={toggleSave}
              onRequestVisit={openVisitModal}
            />
          ))}
        </div>
      </aside>
      {visitModal}
    </div>
  )
}
