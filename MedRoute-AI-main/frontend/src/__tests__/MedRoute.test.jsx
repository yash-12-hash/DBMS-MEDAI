import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AppShell from '../components/AppShell.jsx'
import HospitalCard from '../components/HospitalCard.jsx'
import RoutePanel from '../components/RoutePanel.jsx'
import { AuthProvider } from '../context/AuthContext.jsx'
import AuthPage from '../pages/AuthPage.jsx'
import HospitalDashboard from '../pages/HospitalDashboard.jsx'
import PatientPortal from '../pages/PatientPortal.jsx'
import { popupHtml } from '../utils.js'

const SAMPLE_HOSPITAL = {
  hospital_id: 'H001',
  hospital_name: 'Sancheti Hospital',
  address: 'Shivajinagar, Pune',
  facility_type: 'Multi-speciality & Trauma',
  departments: ['Trauma', 'Orthopaedics'],
  department_details: [
    { department_id: 'H001-DEP-TRAUMA', department_name: 'Trauma', department_status: 'active' },
    { department_id: 'H001-DEP-ORTHO', department_name: 'Orthopaedics', department_status: 'active' },
  ],
  lat: 18.5299,
  lng: 73.8529,
  staffed_patient_capacity: 40,
  current_emergency_patients: 12,
  total_general_beds: 120,
  occupied_general_beds: 78,
  available_general_beds: 42,
  total_emergency_beds: 20,
  occupied_emergency_beds: 6,
  available_emergency_beds: 14,
  emergency_available: true,
  crowd_index: 30,
  crowd_level: 'low',
  display_crowd_level: 'low',
  operating_status: 'operational',
  verification_status: 'verified',
  version: 1,
  last_updated: new Date().toISOString(),
  stale_after_seconds: 1800,
  is_simulated: true,
}

const SAMPLE_HOSPITAL_2 = {
  ...SAMPLE_HOSPITAL,
  hospital_id: 'H002',
  hospital_name: 'Deenanath Mangeshkar Hospital',
  address: 'Erandwane, Pune',
  departments: ['Cardiology', 'Emergency'],
  department_details: [
    { department_id: 'H002-DEP-CARD', department_name: 'Cardiology', department_status: 'active' },
  ],
  crowd_index: 60,
  crowd_level: 'moderate',
  display_crowd_level: 'moderate',
}

const SAMPLE_ROUTE = {
  status: 'ok',
  provider: { name: 'osrm', disclaimer: 'Estimated road ETA only.' },
  routes: [
    {
      route_index: 0,
      distance_km: 4.3,
      duration_minutes: 11,
      summary: 'JM Road',
      geometry: { type: 'LineString', coordinates: [[73.85, 18.52], [73.852, 18.529]] },
      steps: [
        { instruction: 'Depart onto JM Road', distance_meters: 500 },
        { instruction: 'Arrive at destination', distance_meters: 0 },
      ],
    },
    {
      route_index: 1,
      distance_km: 5.1,
      duration_minutes: 14,
      summary: 'FC Road',
      geometry: { type: 'LineString', coordinates: [[73.85, 18.52], [73.853, 18.529]] },
      steps: [],
    },
  ],
}

beforeEach(() => {
  sessionStorage.clear()
  globalThis.fetch = vi.fn((url) => {
    if (String(url).includes('/api/departments')) {
      return Promise.resolve({
        ok: true,
        json: async () => ({ departments: ['Cardiology', 'Orthopaedics', 'Trauma'] }),
      })
    }
    return Promise.resolve({ ok: true, json: async () => ({ visits: [], history: [], notifications: [], unread_count: 0 }) })
  })
})

describe('Integrated Navigation & No External Redirects', () => {
  it('HospitalCard triggers internal routing and contains no external OSM directions redirect', () => {
    const onRoute = vi.fn()
    render(<HospitalCard hospital={SAMPLE_HOSPITAL} now={Date.now()} distanceKm={2.4} onRoute={onRoute} />)

    expect(screen.queryByRole('link', { name: /navigate/i })).not.toBeInTheDocument()
    const btn = screen.getByRole('button', { name: /route here/i })
    fireEvent.click(btn)
    expect(onRoute).toHaveBeenCalledWith('H001')
  })

  it('popupHtml renders an internal Route Here button without external directions links', () => {
    const html = popupHtml(SAMPLE_HOSPITAL, 2.4, { lat: 18.52, lng: 73.85 }, Date.now())
    expect(html).toContain('data-route-hospital="H001"')
    expect(html).not.toContain('openstreetmap.org/directions')
  })

  it('RoutePanel renders road distance, ETA, turn-by-turn steps, and alternative route switching', () => {
    const onSelectIdx = vi.fn()
    render(
      <RoutePanel
        hospital={SAMPLE_HOSPITAL}
        origin={{ lat: 18.52, lng: 73.85, source: 'demo', name: 'Swargate' }}
        mode="driving"
        onModeChange={vi.fn()}
        routeData={SAMPLE_ROUTE}
        selectedRouteIndex={0}
        onSelectRouteIndex={onSelectIdx}
        loading={false}
        error={null}
        onRetry={vi.fn()}
        onClear={vi.fn()}
      />,
    )
    expect(screen.getByText('4.3 km')).toBeInTheDocument()
    expect(screen.getByText('11 min')).toBeInTheDocument()
    expect(screen.getByText(/Depart onto JM Road/)).toBeInTheDocument()
    fireEvent.click(screen.getByText(/Alternative 1: FC Road/))
    expect(onSelectIdx).toHaveBeenCalledWith(1)
  })

  it('RoutePanel disables unsupported travel modes when only driving is configured', () => {
    render(
      <RoutePanel
        hospital={SAMPLE_HOSPITAL}
        origin={{ lat: 18.52, lng: 73.85, source: 'demo', name: 'Swargate' }}
        mode="driving"
        supportedModes={['driving']}
        onModeChange={vi.fn()}
        routeData={SAMPLE_ROUTE}
        selectedRouteIndex={0}
        onSelectRouteIndex={vi.fn()}
        loading={false}
        error={null}
        onRetry={vi.fn()}
        onClear={vi.fn()}
      />,
    )
    expect(screen.getByRole('button', { name: 'Driving' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Walking' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Cycling' })).toBeDisabled()
  })

  it('RoutePanel preserves selected hospital and provides Retry on routing error', () => {
    const onRetry = vi.fn()
    render(
      <RoutePanel
        hospital={SAMPLE_HOSPITAL}
        origin={{ lat: 18.52, lng: 73.85, source: 'gps' }}
        mode="driving"
        onModeChange={vi.fn()}
        routeData={null}
        selectedRouteIndex={0}
        onSelectRouteIndex={vi.fn()}
        loading={false}
        error="Routing service timed out. Please retry."
        onRetry={onRetry}
        onClear={vi.fn()}
      />,
    )
    expect(screen.getByRole('alert')).toHaveTextContent(/Routing service timed out/)
    expect(screen.getByRole('heading', { name: /Sancheti Hospital/ })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /retry route/i }))
    expect(onRetry).toHaveBeenCalled()
  })
})

describe('Role-Based Navigation & Filtering', () => {
  it('hides staff and admin navigation items from guest/patient view', () => {
    render(
      <AuthProvider>
        <AppShell conn="live" activeTab="dashboard" onTabChange={vi.fn()} onOpenAuth={vi.fn()}>
          <div>content</div>
        </AppShell>
      </AuthProvider>,
    )
    expect(screen.getByRole('button', { name: 'Find Hospitals' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Audit Logs' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Bed Inventory' })).not.toBeInTheDocument()
  })

  it('shows only admin navigation when signed in as admin', () => {
    sessionStorage.setItem(
      'medroute_session',
      JSON.stringify({ token: 'tok', user: { user_id: 'UA001', name: 'Admin', role: 'admin' } }),
    )
    render(
      <AuthProvider>
        <AppShell conn="live" activeTab="overview" onTabChange={vi.fn()} onOpenAuth={vi.fn()}>
          <div>content</div>
        </AppShell>
      </AuthProvider>,
    )
    expect(screen.getByRole('button', { name: 'Audit Logs' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Analytics' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Find Hospitals' })).not.toBeInTheDocument()
  })

  it('PatientPortal filters hospitals by department and search query', async () => {
    render(
      <AuthProvider>
        <PatientPortal
          hospitals={[SAMPLE_HOSPITAL, SAMPLE_HOSPITAL_2]}
          loaded
          error={null}
          recentUpdateId={null}
          now={Date.now()}
          activeTab="find"
          onTabChange={vi.fn()}
          onRequireAuth={vi.fn()}
        />
      </AuthProvider>,
    )
    await waitFor(() => expect(screen.getByRole('option', { name: 'Cardiology' })).toBeInTheDocument())
    expect(screen.getByText('Sancheti Hospital')).toBeInTheDocument()
    expect(screen.getByText('Deenanath Mangeshkar Hospital')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Department filter'), { target: { value: 'Cardiology' } })
    expect(screen.queryByText('Sancheti Hospital')).not.toBeInTheDocument()
    expect(screen.getByText('Deenanath Mangeshkar Hospital')).toBeInTheDocument()
  })

  it('AuthPage validates short registration password client-side', () => {
    render(
      <AuthProvider>
        <AuthPage onSuccess={vi.fn()} onCancel={vi.fn()} initialMode="register" />
      </AuthProvider>,
    )
    fireEvent.change(screen.getByLabelText(/full name/i), { target: { value: 'Aarav' } })
    fireEvent.change(screen.getByLabelText(/email/i), { target: { value: 'aarav@example.com' } })
    fireEvent.change(screen.getByLabelText(/password/i), { target: { value: '123' } })
    fireEvent.click(screen.getByRole('button', { name: /create account/i }))
    expect(screen.getByRole('alert')).toHaveTextContent(/at least 8 characters/i)
  })

  it('HospitalDashboard validates overfull beds on staff availability form', () => {
    sessionStorage.setItem(
      'medroute_session',
      JSON.stringify({
        token: 'tok',
        user: { user_id: 'U001', name: 'Staff A', role: 'hospital_staff', authorized_hospital_id: 'H001' },
      }),
    )
    render(
      <AuthProvider>
        <HospitalDashboard
          hospitals={[SAMPLE_HOSPITAL]}
          now={Date.now()}
          applyHospital={vi.fn()}
          activeTab="availability"
          onTabChange={vi.fn()}
        />
      </AuthProvider>,
    )
    const occInput = screen.getByLabelText(/occupied general beds/i)
    fireEvent.change(occInput, { target: { value: '999' } })
    expect(screen.getByRole('button', { name: /publish status/i })).toBeDisabled()
  })
})
