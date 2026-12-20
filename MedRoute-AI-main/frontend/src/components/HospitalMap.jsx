import { useEffect, useRef } from 'react'
import L from 'leaflet'
import { LEVEL_META, displayLevel, haversineKm, popupHtml } from '../utils.js'

const PUNE = [18.5204, 73.8567]

const pinIcon = (color, highlighted, isDestination) =>
  L.divIcon({
    className: 'hosp-pin',
    iconSize: [38, 38],
    iconAnchor: [19, 36],
    popupAnchor: [0, -32],
    html: `<svg width="38" height="38" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">
      <path d="M12 22s7-6.2 7-12a7 7 0 1 0-14 0c0 5.8 7 12 7 12z" fill="${color}" stroke="${isDestination ? '#0f172a' : highlighted ? '#0369a1' : '#fff'}" stroke-width="${isDestination ? 2.4 : highlighted ? 2 : 1.5}"/>
      <path d="M12 6.5v7M8.5 10h7" stroke="#fff" stroke-width="2" stroke-linecap="round"/></svg>`,
  })

const userIcon = (demo) =>
  L.divIcon({
    className: '',
    iconSize: [20, 20],
    iconAnchor: [10, 10],
    html: `<div class="user-dot" style="width:20px;height:20px;background:${demo ? '#f59e0b' : '#0369a1'};${demo ? 'border-style:dashed;border-color:#78350f;' : ''}"></div>`,
  })

export default function HospitalMap({
  hospitals,
  location,
  selected,
  activeHospitalId,
  recommendedId,
  now,
  showCircles,
  routeData,
  selectedRouteIndex = 0,
  onSelectRouteIndex,
  onMarkerClick,
  onRouteHospital,
}) {
  const elRef = useRef(null)
  const mapRef = useRef(null)
  const markers = useRef(new Map())
  const circles = useRef(new Map())
  const popupCache = useRef(new Map())
  const userMarker = useRef(null)
  const routeLayers = useRef([])
  const fitted = useRef(false)
  const clickRef = useRef(onMarkerClick)
  const routeHospitalRef = useRef(onRouteHospital)
  const selectRouteIdxRef = useRef(onSelectRouteIndex)
  clickRef.current = onMarkerClick
  routeHospitalRef.current = onRouteHospital
  selectRouteIdxRef.current = onSelectRouteIndex

  // Initialize Leaflet map once
  useEffect(() => {
    const map = L.map(elRef.current).setView(PUNE, 12)
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution: '&copy; OpenStreetMap contributors',
    }).addTo(map)

    const onPopupOpen = (e) => {
      const container = e.popup?.getElement()
      if (!container) return
      const btn = container.querySelector('[data-route-hospital]')
      if (btn) {
        btn.onclick = (ev) => {
          ev.preventDefault()
          ev.stopPropagation()
          const hid = btn.getAttribute('data-route-hospital')
          if (hid) routeHospitalRef.current?.(hid)
        }
      }
    }
    map.on('popupopen', onPopupOpen)

    mapRef.current = map
    const ro = new ResizeObserver(() => map.invalidateSize())
    ro.observe(elRef.current)
    return () => {
      map.off('popupopen', onPopupOpen)
      ro.disconnect()
      map.remove()
      mapRef.current = null
      markers.current.clear()
      circles.current.clear()
      popupCache.current.clear()
      userMarker.current = null
      routeLayers.current = []
    }
  }, [])

  // Sync hospital markers + circles
  useEffect(() => {
    const map = mapRef.current
    if (!map) return
    const seen = new Set()
    hospitals.forEach((h) => {
      seen.add(h.hospital_id)
      const color = LEVEL_META[displayLevel(h, now)].color
      const ll = [h.lat, h.lng]
      const dist = location ? haversineKm(location.lat, location.lng, h.lat, h.lng) : null
      const html = popupHtml(h, dist, location, now)
      const isDest = h.hospital_id === activeHospitalId
      const icon = pinIcon(color, h.hospital_id === recommendedId, isDest)
      let mk = markers.current.get(h.hospital_id)
      if (mk) {
        mk.setLatLng(ll).setIcon(icon)
        if (popupCache.current.get(h.hospital_id) !== html) {
          mk.getPopup().setContent(html)
          popupCache.current.set(h.hospital_id, html)
        }
      } else {
        mk = L.marker(ll, { icon, title: h.hospital_name }).addTo(map).bindPopup(html, { maxWidth: 300 })
        mk.on('click', () => clickRef.current?.(h.hospital_id))
        markers.current.set(h.hospital_id, mk)
        popupCache.current.set(h.hospital_id, html)
      }
      let c = circles.current.get(h.hospital_id)
      if (showCircles) {
        const style = { radius: 700, color, fillColor: color, fillOpacity: 0.16, weight: 1, interactive: false }
        if (c) c.setLatLng(ll).setStyle(style)
        else {
          c = L.circle(ll, style).addTo(map)
          circles.current.set(h.hospital_id, c)
        }
      } else if (c) {
        c.remove()
        circles.current.delete(h.hospital_id)
      }
    })
    for (const [id, mk] of markers.current) {
      if (!seen.has(id)) {
        mk.remove()
        markers.current.delete(id)
        popupCache.current.delete(id)
        circles.current.get(id)?.remove()
        circles.current.delete(id)
      }
    }
    if (!fitted.current && hospitals.length && !location) {
      map.fitBounds(L.latLngBounds(hospitals.map((h) => [h.lat, h.lng])), { padding: [50, 50], maxZoom: 14 })
      fitted.current = true
    }
  }, [hospitals, now, location, recommendedId, activeHospitalId, showCircles])

  // User origin marker
  useEffect(() => {
    const map = mapRef.current
    if (!map) return
    userMarker.current?.remove()
    userMarker.current = null
    if (!location) return
    const demo = location.source === 'demo'
    userMarker.current = L.marker([location.lat, location.lng], { icon: userIcon(demo), zIndexOffset: 1000 })
      .addTo(map)
      .bindTooltip(demo ? `Start: ${location.name} (demo location)` : 'Start: Your GPS location')
    if (!routeData) {
      const pts = [[location.lat, location.lng], ...hospitals.map((h) => [h.lat, h.lng])]
      map.fitBounds(L.latLngBounds(pts), { padding: [50, 50], maxZoom: 14 })
      fitted.current = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location])

  // Render real GeoJSON road routes from /api/routes (no straight-line fallback!)
  useEffect(() => {
    const map = mapRef.current
    if (!map) return
    routeLayers.current.forEach((layer) => layer.remove())
    routeLayers.current = []

    const routes = routeData?.routes || []
    if (!routes.length) return

    // Render alternative routes first underneath, then active route on top
    routes.forEach((r, idx) => {
      if (idx === selectedRouteIndex) return
      const alt = L.geoJSON(r.geometry, {
        style: { color: '#64748b', weight: 4, opacity: 0.65, dashArray: '6 6' },
      }).addTo(map)
      alt.bindTooltip(`Alternative (${r.distance_km} km, ~${r.duration_minutes} min) — click to select`)
      alt.on('click', () => selectRouteIdxRef.current?.(idx))
      routeLayers.current.push(alt)
    })

    const active = routes[selectedRouteIndex] || routes[0]
    if (active?.geometry) {
      const casing = L.geoJSON(active.geometry, {
        style: { color: '#ffffff', weight: 9, opacity: 0.85 },
        interactive: false,
      }).addTo(map)
      const mainLine = L.geoJSON(active.geometry, {
        style: { color: '#0369a1', weight: 5, opacity: 0.95 },
      }).addTo(map)
      routeLayers.current.push(casing, mainLine)
      const bounds = mainLine.getBounds()
      if (bounds.isValid()) {
        map.fitBounds(bounds, { padding: [55, 55], maxZoom: 15 })
      }
    }
  }, [routeData, selectedRouteIndex])

  // Card click / marker focus
  useEffect(() => {
    const map = mapRef.current
    const mk = selected && markers.current.get(selected.id)
    if (map && mk) {
      map.setView(mk.getLatLng(), Math.max(map.getZoom(), 13))
      mk.openPopup()
    }
  }, [selected])

  return <div ref={elRef} className="absolute inset-0" />
}
