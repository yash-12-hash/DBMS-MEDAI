import { LEVEL_META } from '../utils.js'

export default function CrowdIndicator({ level, index, outdated }) {
  const m = LEVEL_META[level] || LEVEL_META.unknown
  const label = outdated
    ? 'Outdated'
    : level === 'unknown' || index == null
      ? 'Crowd unavailable'
      : `${m.short} crowd, ${Math.round(index)}%`
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs font-medium"
      style={{ borderColor: m.color, color: m.text, background: `${m.color}1a` }}
    >
      <span className="h-2 w-2 rounded-full" style={{ background: m.color }} />
      {label}
    </span>
  )
}

export function Legend() {
  return (
    <div className="rounded-lg border border-slate-200 bg-white/95 p-2.5 text-xs shadow-sm">
      <ul className="space-y-1">
        {Object.values(LEVEL_META).map((m) => (
          <li key={m.label} className="flex items-center gap-2">
            <span className="h-3 w-3 rounded-full" style={{ background: m.color }} />
            <span className="font-medium text-slate-700">{m.label}</span>
            <span className="text-slate-500">{m.range}</span>
          </li>
        ))}
      </ul>
      <p className="mt-2 max-w-[230px] text-slate-500">
        Circles show hospital emergency department crowding, not road traffic.
      </p>
    </div>
  )
}
