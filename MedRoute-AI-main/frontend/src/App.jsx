import { useEffect, useState } from 'react'
import AppShell, { ADMIN_NAV, PATIENT_NAV, STAFF_NAV } from './components/AppShell.jsx'
import { AuthProvider, useAuth } from './context/AuthContext.jsx'
import { useLiveHospitals, useNow } from './hooks/useLiveHospitals.js'
import AdminDashboard from './pages/AdminDashboard.jsx'
import AuthPage from './pages/AuthPage.jsx'
import HospitalDashboard from './pages/HospitalDashboard.jsx'
import PatientPortal from './pages/PatientPortal.jsx'

function WorkspaceRouter() {
  const { user } = useAuth()
  const { hospitals, loaded, error, conn, applyHospital, recentUpdateId } = useLiveHospitals()
  const now = useNow()

  const [showAuth, setShowAuth] = useState(() => window.location.pathname.startsWith('/staff') || window.location.pathname.startsWith('/admin'))
  const [tab, setTab] = useState('dashboard')

  // Reset to a valid default tab whenever role changes
  useEffect(() => {
    if (user?.role === 'hospital_staff') {
      setTab((prev) => (STAFF_NAV.some((n) => n.id === prev) ? prev : 'dashboard'))
      setShowAuth(false)
    } else if (user?.role === 'admin') {
      setTab((prev) => (ADMIN_NAV.some((n) => n.id === prev) ? prev : 'overview'))
      setShowAuth(false)
    } else {
      setTab((prev) => (PATIENT_NAV.some((n) => n.id === prev && (!n.auth || user?.role === 'patient')) ? prev : 'dashboard'))
    }
  }, [user?.role])

  return (
    <AppShell conn={conn} activeTab={tab} onTabChange={(next) => { setShowAuth(false); setTab(next) }} onOpenAuth={() => setShowAuth(true)}>
      {showAuth ? (
        <AuthPage
          onSuccess={() => setShowAuth(false)}
          onCancel={() => setShowAuth(false)}
        />
      ) : user?.role === 'hospital_staff' ? (
        <HospitalDashboard
          hospitals={hospitals}
          now={now}
          applyHospital={applyHospital}
          activeTab={tab}
          onTabChange={setTab}
        />
      ) : user?.role === 'admin' ? (
        <AdminDashboard activeTab={tab} />
      ) : (
        <PatientPortal
          hospitals={hospitals}
          loaded={loaded}
          error={error}
          recentUpdateId={recentUpdateId}
          now={now}
          activeTab={tab}
          onTabChange={setTab}
          onRequireAuth={() => setShowAuth(true)}
        />
      )}
    </AppShell>
  )
}

export default function App() {
  return (
    <AuthProvider>
      <WorkspaceRouter />
    </AuthProvider>
  )
}
