import CrowdIndicator from './CrowdIndicator.jsx'
import { displayLevel, formatDuration, formatKm, isOutdated, timeAgo } from '../utils.js'

function Stat({ label, value, sub, pct, barColor = '#0369a1', dim }) {
  const w = pct == null ? 0 : Math.max(0, Math.min(100, pct))
  return (
    <div className={`rounded-md bg-slate-50 px-2 py-1.5 ${dim ? 'opacity-60' : ''}`}>
      <div className="text-[11px] text-slate-500">{label}</div>
      <div className="text-sm font-semibold text-slate-900">
        {value}
        {sub != null && <span className="font-normal text-slate-500"> / {sub}</span>}
      </div>
      {pct != null && (
        <div className="mt-1 h-1 w-full overflow-hidden rounded-full bg-slate-200">
          <div className="h-full rounded-full transition-all" style={{ width: `${w}%`, background: barColor }} />
        </div>
      )}
    </div>
  )
}

export default function HospitalCard({
  hospital: h,
  now,
  distanceKm,
  roadRoute,
  rank,
  selected,
  justUpdated,
  isSaved,
  onSelect,
  onRoute,
  onToggleSave,
  onRequestVisit,
}) {
  const outdated = isOutdated(h, now)
  const level = displayLevel(h, now)
  const top = rank?.rank === 1
  const edPct = h.staffed_patient_capacity > 0 ? Math.min(100, (h.current_emergency_patients / h.staffed_patient_capacity) * 100) : 0
  const genPct = h.total_general_beds > 0 ? (h.available_general_beds / h.total_general_beds) * 100 : 0
  const erPct = h.total_emergency_beds > 0 ? (h.available_emergency_beds / h.total_emergency_beds) * 100 : 0
  const edColor = level === 'high' ? '#dc2626' : level === 'moderate' ? '#eab308' : level === 'low' ? '#2563eb' : '#6b7280'

  return (
    <article
      onClick={() => onSelect?.(h.hospital_id)}
      className={`rounded-xl border bg-white p-3 transition-shadow ${onSelect ? 'cursor-pointer' : ''} ${
        justUpdated
          ? 'border-emerald-500 ring-2 ring-emerald-200'
          : selected
            ? 'border-medical ring-1 ring-medical'
            : 'border-slate-200 hover:border-slate-300'
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <h3 className="truncate text-sm font-semibold text-slate-900">{h.hospital_name}</h3>
            {justUpdated && (
              <span className="shrink-0 rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800">
                Updated
              </span>
            )}
            {h.operating_status && h.operating_status !== 'operational' && (
              <span className="shrink-0 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-amber-800">
                {h.operating_status}
              </span>
            )}
          </div>
          <p className="truncate text-xs text-slate-500">{h.address}</p>
        </div>
        <div className="shrink-0 text-right">
          {roadRoute ? (
            <>
              <div className="text-sm font-semibold text-medical">{formatKm(roadRoute.distance_km)} road</div>
              <div className="text-[11px] font-medium text-slate-600">{formatDuration(roadRoute.duration_minutes)}</div>
            </>
          ) : (
            distanceKm != null && (
              <>
                <div className="text-sm font-semibold text-slate-900">{formatKm(distanceKm)}</div>
                <div className="text-[10px] text-slate-400">straight-line</div>
              </>
            )
          )}
        </div>
      </div>

      {h.departments?.length > 0 && (
        <div className="mt-1.5 flex flex-wrap items-center gap-1">
          {h.facility_type && <span className="text-[11px] font-medium text-slate-500">{h.facility_type} ·</span>}
          {h.departments.map((d) => (
            <span key={d} className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
              {d}
            </span>
          ))}
        </div>
      )}

      {rank && (
        <div className={`mt-2 rounded-md px-2 py-1.5 text-xs ${top ? 'bg-medical-light text-medical-dark' : 'bg-slate-100 text-slate-700'}`}>
          <span className="font-semibold">{top ? 'Best match' : `Match #${rank.rank}`}</span>
          <span className="text-slate-500"> · score {Math.round(rank.score)}/100</span>
          <p className="mt-0.5">{rank.explanation}</p>
        </div>
      )}

      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        <CrowdIndicator level={level} index={h.crowd_index} outdated={outdated} />
        <span
          className={`rounded-full border px-2 py-0.5 text-xs font-medium ${
            h.emergency_available ? 'border-green-200 bg-green-50 text-green-800' : 'border-slate-200 bg-slate-100 text-slate-600'
          }`}
        >
          Emergency {h.emergency_available ? 'available' : 'unavailable'}
        </span>
      </div>

      <div className="mt-2 grid grid-cols-3 gap-1.5">
        <Stat label="ED patients" value={h.current_emergency_patients} sub={h.staffed_patient_capacity} pct={edPct} barColor={edColor} dim={outdated} />
        <Stat label="General beds free" value={h.available_general_beds} sub={h.total_general_beds} pct={genPct} barColor="#0369a1" dim={outdated} />
        <Stat label="Emergency beds free" value={h.available_emergency_beds} sub={h.total_emergency_beds} pct={erPct} barColor={h.available_emergency_beds > 0 ? '#16a34a' : '#dc2626'} dim={outdated} />
      </div>

      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
        <p className={`text-xs ${outdated ? 'font-medium text-slate-700' : 'text-slate-500'}`} title={h.last_updated}>
          {outdated ? 'Outdated · last update ' : 'Updated '}
          {timeAgo(h.last_updated, now)}
        </p>
        <div className="flex items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
          {onToggleSave && (
            <button
              type="button"
              onClick={() => onToggleSave(h.hospital_id, isSaved)}
              className={`rounded-md border px-2.5 py-1.5 text-xs font-medium ${
                isSaved ? 'border-amber-300 bg-amber-50 text-amber-800' : 'border-slate-300 text-slate-700 hover:bg-slate-50'
              }`}
            >
              {isSaved ? 'Saved' : 'Save'}
            </button>
          )}
          {onRequestVisit && (
            <button
              type="button"
              onClick={() => onRequestVisit(h)}
              className="rounded-md border border-slate-300 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Request Visit
            </button>
          )}
          {onRoute && (
            <button
              type="button"
              onClick={() => onRoute(h.hospital_id)}
              className="rounded-md bg-medical px-3 py-1.5 text-xs font-medium text-white hover:bg-medical-dark"
            >
              Route Here
            </button>
          )}
        </div>
      </div>
      {h.is_simulated && <p className="mt-1.5 text-[11px] text-slate-400">OpenStreetMap location · Simulated capacity feed</p>}
    </article>
  )
}
