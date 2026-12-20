import { formatDuration, formatKm } from '../utils.js'

const MODES = [
  ['driving', 'Driving'],
  ['walking', 'Walking'],
  ['cycling', 'Cycling'],
]

export default function RoutePanel({
  hospital,
  origin,
  mode,
  supportedModes = ['driving'],
  onModeChange,
  routeData,
  selectedRouteIndex,
  onSelectRouteIndex,
  loading,
  error,
  onRetry,
  onClear,
}) {
  if (!hospital) return null

  const routes = routeData?.routes || []
  const activeRoute = routes[selectedRouteIndex] || routeData?.primary_route || null
  const steps = activeRoute?.steps || []
  const hasDisabledModes = MODES.some(([val]) => !supportedModes.includes(val))

  return (
    <section
      aria-label="Integrated road navigation"
      className="rounded-xl border border-sky-200 bg-white p-3.5 shadow-sm"
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-medical">
            Integrated Road Navigation
          </div>
          <h3 className="truncate text-sm font-semibold text-slate-900">
            {origin ? `${origin.source === 'demo' ? origin.name : 'Your GPS'} → ` : 'Destination: '}
            {hospital.hospital_name}
          </h3>
        </div>
        <button
          type="button"
          onClick={onClear}
          className="shrink-0 rounded-md border border-slate-200 px-2 py-1 text-xs text-slate-600 hover:bg-slate-100"
        >
          Close
        </button>
      </div>

      <div className="mt-2.5 flex flex-wrap items-center gap-1.5" role="group" aria-label="Travel mode">
        {MODES.map(([val, label]) => {
          const enabled = supportedModes.includes(val)
          return (
            <button
              key={val}
              type="button"
              onClick={() => enabled && onModeChange(val)}
              disabled={loading || !enabled}
              title={enabled ? label : `${label} is disabled on the configured routing server`}
              className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors ${
                mode === val
                  ? 'border-medical bg-medical text-white'
                  : enabled
                    ? 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                    : 'cursor-not-allowed border-slate-200 bg-slate-100 text-slate-400'
              }`}
            >
              {label}
            </button>
          )
        })}
      </div>
      {hasDisabledModes && (
        <p className="mt-1 text-[11px] text-slate-500">
          Driving profile active. Additional profiles require a multi-profile routing server.
        </p>
      )}

      {!origin && (
        <p className="mt-2.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          Enable your GPS location or select a demo starting point above to calculate a road route to{' '}
          <b>{hospital.hospital_name}</b>.
        </p>
      )}

      {origin && loading && (
        <div className="mt-3 flex items-center gap-2 rounded-lg bg-slate-50 px-3 py-2.5 text-xs text-slate-700" role="status">
          <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-medical border-t-transparent" />
          Calculating road route via {routeData?.provider?.name?.toUpperCase() || 'routing engine'}…
        </div>
      )}

      {origin && error && !loading && (
        <div role="alert" className="mt-3 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-800">
          <p className="font-medium">Road route unavailable</p>
          <p className="mt-0.5">{error}</p>
          <p className="mt-1 text-[11px] text-red-700">
            Selected hospital ({hospital.hospital_name}) is preserved. No straight-line route is shown as a road route.
          </p>
          <button
            type="button"
            onClick={onRetry}
            className="mt-2 rounded-md bg-red-700 px-3 py-1 text-xs font-medium text-white hover:bg-red-800"
          >
            Retry Route
          </button>
        </div>
      )}

      {origin && !loading && !error && activeRoute && (
        <div className="mt-3 space-y-2.5">
          <div className="grid grid-cols-2 gap-2 rounded-lg bg-sky-50 p-2.5">
            <div>
              <div className="text-[11px] text-slate-600">Road distance</div>
              <div className="text-base font-bold text-slate-900">{formatKm(activeRoute.distance_km)}</div>
            </div>
            <div>
              <div className="text-[11px] text-slate-600">Estimated travel time</div>
              <div className="text-base font-bold text-slate-900">{formatDuration(activeRoute.duration_minutes)}</div>
            </div>
            <div className="col-span-2 flex items-center justify-between border-t border-sky-100 pt-1.5 text-[11px] text-slate-600">
              <span className="truncate">Via {activeRoute.summary}</span>
              <span className="shrink-0 font-medium uppercase text-medical">
                {routeData?.provider?.name || 'OSRM'}
              </span>
            </div>
          </div>

          {routes.length > 1 && (
            <div>
              <div className="mb-1 text-[11px] font-medium text-slate-600">
                Available routes ({routes.length})
              </div>
              <div className="space-y-1">
                {routes.map((r, idx) => (
                  <button
                    key={r.route_index ?? idx}
                    type="button"
                    onClick={() => onSelectRouteIndex(idx)}
                    className={`flex w-full items-center justify-between rounded-lg border px-2.5 py-1.5 text-left text-xs ${
                      idx === selectedRouteIndex
                        ? 'border-medical bg-sky-50/70 font-medium text-slate-900'
                        : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                    }`}
                  >
                    <span className="truncate">
                      {idx === 0 ? 'Primary' : `Alternative ${idx}`}: {r.summary}
                    </span>
                    <span className="ml-2 shrink-0">
                      {formatKm(r.distance_km)} · {formatDuration(r.duration_minutes)}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {steps.length > 0 && (
            <details open className="rounded-lg border border-slate-200 bg-slate-50/70 p-2.5">
              <summary className="cursor-pointer text-xs font-semibold text-slate-800">
                Turn-by-turn directions ({steps.length} steps)
              </summary>
              <ol className="mt-2 max-h-48 space-y-1.5 overflow-y-auto pr-1 text-xs">
                {steps.map((st, idx) => (
                  <li key={`${idx}-${st.name}`} className="flex items-start justify-between gap-2 border-b border-slate-200/70 pb-1 last:border-0">
                    <span className="text-slate-700">
                      <span className="mr-1 font-semibold text-slate-500">{idx + 1}.</span>
                      {st.instruction}
                    </span>
                    {st.distance_meters > 0 && (
                      <span className="shrink-0 text-[11px] text-slate-500">
                        {st.distance_meters >= 1000
                          ? `${(st.distance_meters / 1000).toFixed(1)} km`
                          : `${Math.round(st.distance_meters)} m`}
                      </span>
                    )}
                  </li>
                ))}
              </ol>
            </details>
          )}

          <p className="text-[11px] text-slate-400">
            {routeData?.provider?.disclaimer ||
              'Estimated road travel time only; does not guarantee arrival time under live traffic.'}
          </p>
        </div>
      )}
    </section>
  )
}
