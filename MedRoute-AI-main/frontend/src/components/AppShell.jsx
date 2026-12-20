import Logo from './Logo.jsx'
import ConnectionBadge from './ConnectionBadge.jsx'
import { useAuth } from '../context/AuthContext.jsx'

export const PATIENT_NAV = [
  { id: 'dashboard', label: 'Dashboard' },
  { id: 'find', label: 'Find Hospitals' },
  { id: 'departments', label: 'Departments' },
  { id: 'map', label: 'Map & Navigation' },
  { id: 'saved', label: 'Saved Hospitals', auth: true },
  { id: 'visits', label: 'My Visits', auth: true },
  { id: 'notifications', label: 'Notifications', auth: true },
  { id: 'profile', label: 'Profile', auth: true },
]

export const STAFF_NAV = [
  { id: 'dashboard', label: 'Dashboard' },
  { id: 'profile', label: 'Hospital Profile' },
  { id: 'departments', label: 'Departments' },
  { id: 'beds', label: 'Bed Inventory' },
  { id: 'availability', label: 'Availability Management' },
  { id: 'visits', label: 'Visit Requests' },
  { id: 'history', label: 'Status History' },
]

export const ADMIN_NAV = [
  { id: 'overview', label: 'Overview' },
  { id: 'hospitals', label: 'Hospitals' },
  { id: 'users', label: 'Users' },
  { id: 'staff', label: 'Staff' },
  { id: 'analytics', label: 'Analytics' },
  { id: 'audit', label: 'Audit Logs' },
  { id: 'settings', label: 'Settings' },
]

export default function AppShell({ conn, activeTab, onTabChange, onOpenAuth, children }) {
  const { user, unreadCount, signOut } = useAuth()
  const role = user?.role || 'guest'

  let navItems = PATIENT_NAV.filter((item) => !item.auth || role === 'patient')
  if (role === 'hospital_staff') navItems = STAFF_NAV
  else if (role === 'admin') navItems = ADMIN_NAV

  return (
    <div className="flex min-h-full flex-col bg-slate-50">
      <header className="border-b border-slate-200 bg-white px-3 py-2 md:px-5">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <Logo className="h-8 w-8 shrink-0" />
            <div>
              <div className="text-sm font-bold leading-tight text-slate-900">MedRoute-AI</div>
              <div className="text-[11px] text-slate-500">
                {role === 'hospital_staff'
                  ? 'Hospital Staff Workspace'
                  : role === 'admin'
                    ? 'Administrator Workspace'
                    : 'Hospital Discovery & Navigation'}
              </div>
            </div>
          </div>

          <nav aria-label="Primary navigation" className="flex flex-wrap items-center gap-1">
            {navItems.map((item) => {
              const active = activeTab === item.id
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onTabChange(item.id)}
                  className={`rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors ${
                    active ? 'bg-medical text-white' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                  }`}
                >
                  {item.label}
                  {item.id === 'notifications' && unreadCount > 0 && (
                    <span className="ml-1.5 rounded-full bg-red-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                      {unreadCount}
                    </span>
                  )}
                </button>
              )
            })}
          </nav>

          <div className="ml-auto flex flex-wrap items-center gap-2">
            <ConnectionBadge status={conn} />
            <a
              href="tel:112"
              className="rounded-lg border border-red-300 bg-red-50 px-2.5 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-100"
            >
              Emergency 112
            </a>
            {user ? (
              <div className="flex items-center gap-2">
                <span className="hidden text-xs text-slate-600 sm:inline">
                  <b className="text-slate-900">{user.name}</b> ({user.role.replace('_', ' ')})
                </span>
                <button
                  type="button"
                  onClick={signOut}
                  className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
                >
                  Sign out
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={onOpenAuth}
                className="rounded-lg border border-medical px-3 py-1.5 text-xs font-medium text-medical hover:bg-medical-light"
              >
                Sign in / Register
              </button>
            )}
          </div>
        </div>
      </header>

      <div className="min-h-0 flex-1">{children}</div>
    </div>
  )
}
