import { useCallback, useEffect, useState } from 'react'
import { fetchHospitals } from '../services/api.js'
import { createHospitalSocket } from '../services/websocket.js'

const EMPTY_MSG = 'No hospital records found. Run the seed script (python seed_data.py).'
const newer = (a, b) => Date.parse(a.last_updated || 0) >= Date.parse(b.last_updated || 0)

function upsert(list, h) {
  const i = list.findIndex((x) => x.hospital_id === h.hospital_id)
  if (i === -1) return [...list, h].sort((a, b) => a.hospital_id.localeCompare(b.hospital_id))
  if (!newer(h, list[i])) return list
  const copy = list.slice()
  copy[i] = h
  return copy
}

export function useNow(intervalMs = 15000) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), intervalMs)
    return () => clearInterval(t)
  }, [intervalMs])
  return now
}

/** Initial REST load + live WebSocket sync. conn: connecting | live | reconnecting | offline */
export function useLiveHospitals() {
  const [hospitals, setHospitals] = useState([])
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState(null)
  const [conn, setConn] = useState('connecting')
  const [recentUpdateId, setRecentUpdateId] = useState(null)

  const applyHospital = useCallback((h) => setHospitals((prev) => upsert(prev, h)), [])

  useEffect(() => {
    if (!recentUpdateId) return undefined
    const t = setTimeout(() => setRecentUpdateId(null), 2500)
    return () => clearTimeout(t)
  }, [recentUpdateId])

  useEffect(() => {
    let cancelled = false
    fetchHospitals()
      .then((d) => {
        if (cancelled) return
        setHospitals((prev) => d.hospitals.reduce(upsert, prev))
        setError(d.hospitals.length ? null : d.message || EMPTY_MSG)
      })
      .catch((e) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoaded(true))

    const sock = createHospitalSocket({
      onStatus: setConn,
      onSnapshot: (list) => {
        setHospitals(list)
        setError(list.length ? null : EMPTY_MSG)
        setLoaded(true)
      },
      onUpdate: (h) => {
        applyHospital(h)
        setRecentUpdateId(h.hospital_id)
      },
      onError: setError,
    })
    return () => {
      cancelled = true
      sock.close()
    }
  }, [applyHospital])

  return { hospitals, loaded, error, conn, applyHospital, recentUpdateId }
}
