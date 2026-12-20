const MAP = {
  live: { text: 'Live', dot: '#16a34a', cls: 'text-green-800 bg-green-50 border-green-200' },
  connecting: { text: 'Connecting', dot: '#ca8a04', cls: 'text-amber-800 bg-amber-50 border-amber-200' },
  reconnecting: { text: 'Reconnecting', dot: '#ca8a04', cls: 'text-amber-800 bg-amber-50 border-amber-200' },
  offline: { text: 'Offline', dot: '#dc2626', cls: 'text-red-800 bg-red-50 border-red-200' },
}

export default function ConnectionBadge({ status }) {
  const m = MAP[status] || MAP.offline
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${m.cls}`} role="status">
      <span className="h-2 w-2 rounded-full" style={{ background: m.dot }} />
      {m.text}
    </span>
  )
}
