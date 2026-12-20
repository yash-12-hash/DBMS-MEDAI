// Native WebSocket clients with automatic reconnection (exponential backoff + jitter),
// heartbeat, and event deduplication.

export function createHospitalSocket({ onStatus, onSnapshot, onUpdate, onError }) {
  const url =
    import.meta.env.VITE_WS_URL ||
    `${window.location.protocol === 'https:' ? 'wss' : 'ws'}://${window.location.host}/ws/hospitals`
  let ws = null
  let closed = false
  let attempt = 0
  let retryTimer = null
  let pingTimer = null
  let pongTimer = null

  const stopHeartbeat = () => {
    clearInterval(pingTimer)
    clearTimeout(pongTimer)
  }

  function startHeartbeat() {
    stopHeartbeat()
    pingTimer = setInterval(() => {
      if (ws?.readyState !== WebSocket.OPEN) return
      ws.send('ping')
      clearTimeout(pongTimer)
      pongTimer = setTimeout(() => ws?.close(), 8000)
    }, 20000)
  }

  function schedule() {
    if (closed) return
    onStatus(navigator.onLine ? 'reconnecting' : 'offline')
    const delay = Math.min(15000, 1000 * 2 ** attempt) + Math.random() * 500
    attempt += 1
    clearTimeout(retryTimer)
    retryTimer = setTimeout(connect, delay)
  }

  function connect() {
    if (closed) return
    onStatus(attempt === 0 ? 'connecting' : 'reconnecting')
    try {
      ws = new WebSocket(url)
    } catch {
      schedule()
      return
    }
    ws.onopen = () => {
      attempt = 0
      onStatus('live')
      startHeartbeat()
    }
    ws.onmessage = (ev) => {
      let msg
      try {
        msg = JSON.parse(ev.data)
      } catch {
        return
      }
      if (msg.type === 'snapshot') onSnapshot(msg.hospitals)
      else if (msg.type === 'hospital_update') onUpdate(msg.hospital)
      else if (msg.type === 'error') onError?.(msg.message)
      else if (msg.type === 'pong') clearTimeout(pongTimer)
    }
    ws.onclose = () => {
      stopHeartbeat()
      if (!closed) schedule()
    }
    ws.onerror = () => ws?.close()
  }

  const goOnline = () => {
    if (ws?.readyState !== WebSocket.OPEN) {
      attempt = 0
      clearTimeout(retryTimer)
      connect()
    }
  }
  const goOffline = () => onStatus('offline')
  window.addEventListener('online', goOnline)
  window.addEventListener('offline', goOffline)
  connect()

  return {
    close() {
      closed = true
      clearTimeout(retryTimer)
      stopHeartbeat()
      window.removeEventListener('online', goOnline)
      window.removeEventListener('offline', goOffline)
      ws?.close()
    },
  }
}

export function createNotificationSocket({ token, onNotification, onStatus }) {
  if (!token) return { close() {} }
  const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
  const base = import.meta.env.VITE_WS_URL
    ? import.meta.env.VITE_WS_URL.replace(/\/ws\/hospitals$/, '')
    : `${proto}://${window.location.host}`
  const url = `${base}/ws/notifications?token=${encodeURIComponent(token)}`

  let ws = null
  let closed = false
  let attempt = 0
  let retryTimer = null
  let pingTimer = null
  const seenEvents = new Set()

  function connect() {
    if (closed) return
    try {
      ws = new WebSocket(url)
    } catch {
      return
    }
    ws.onopen = () => {
      attempt = 0
      onStatus?.('live')
      clearInterval(pingTimer)
      pingTimer = setInterval(() => {
        if (ws?.readyState === WebSocket.OPEN) ws.send('ping')
      }, 25000)
    }
    ws.onmessage = (ev) => {
      let msg
      try {
        msg = JSON.parse(ev.data)
      } catch {
        return
      }
      if (msg.type === 'notification' && msg.notification) {
        if (msg.event_id && seenEvents.has(msg.event_id)) return
        if (msg.event_id) seenEvents.add(msg.event_id)
        onNotification?.(msg.notification)
      }
    }
    ws.onclose = (ev) => {
      clearInterval(pingTimer)
      onStatus?.('reconnecting')
      if (!closed && ev.code !== 1008) {
        const delay = Math.min(15000, 1500 * 2 ** attempt)
        attempt += 1
        retryTimer = setTimeout(connect, delay)
      }
    }
    ws.onerror = () => ws?.close()
  }

  connect()
  return {
    close() {
      closed = true
      clearTimeout(retryTimer)
      clearInterval(pingTimer)
      ws?.close()
    },
  }
}
