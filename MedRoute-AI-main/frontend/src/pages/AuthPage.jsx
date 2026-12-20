import { useState } from 'react'
import { useAuth } from '../context/AuthContext.jsx'

const inputCls = 'mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900'

export default function AuthPage({ onSuccess, onCancel, initialMode = 'login' }) {
  const { login, register } = useAuth()
  const [mode, setMode] = useState(initialMode) // 'login' | 'register'
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [phone, setPhone] = useState('')
  const [consent, setConsent] = useState(false)
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(false)

  async function handleSubmit(e) {
    e.preventDefault()
    setErr(null)
    if (mode === 'register') {
      if (name.trim().length < 2) return setErr('Full name must be at least 2 characters.')
      if (password.length < 8) return setErr('Password must be at least 8 characters.')
    }
    setBusy(true)
    try {
      const session =
        mode === 'login'
          ? await login(email, password)
          : await register({ name: name.trim(), email, password, phone: phone.trim() || null, route_history_consent: consent })
      onSuccess?.(session)
    } catch (ex) {
      setErr(ex.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mx-auto max-w-md px-4 py-10">
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex items-center justify-between">
          <h1 className="text-lg font-semibold text-slate-900">
            {mode === 'login' ? 'Sign in to MedRoute-AI' : 'Create Patient Account'}
          </h1>
          {onCancel && (
            <button type="button" onClick={onCancel} className="text-xs text-slate-500 hover:text-slate-800">
              Back to map
            </button>
          )}
        </div>

        <div className="mt-4 grid grid-cols-2 rounded-lg border border-slate-200 bg-slate-50 p-1 text-xs font-medium">
          <button
            type="button"
            onClick={() => { setMode('login'); setErr(null) }}
            className={`rounded-md py-1.5 ${mode === 'login' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600'}`}
          >
            Sign In
          </button>
          <button
            type="button"
            onClick={() => { setMode('register'); setErr(null) }}
            className={`rounded-md py-1.5 ${mode === 'register' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600'}`}
          >
            Patient Register
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-4 space-y-3">
          {mode === 'register' && (
            <label className="block text-sm">
              <span className="text-slate-700">Full name</span>
              <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} required />
            </label>
          )}

          <label className="block text-sm">
            <span className="text-slate-700">Email</span>
            <input className={inputCls} type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
          </label>

          <label className="block text-sm">
            <span className="text-slate-700">Password</span>
            <input
              className={inputCls}
              type="password"
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </label>

          {mode === 'register' && (
            <>
              <label className="block text-sm">
                <span className="text-slate-700">Phone (optional, for visit coordination)</span>
                <input className={inputCls} type="tel" value={phone} onChange={(e) => setPhone(e.target.value)} />
              </label>
              <label className="flex items-start gap-2 rounded-lg bg-slate-50 p-2.5 text-xs text-slate-600">
                <input type="checkbox" className="mt-0.5" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
                <span>
                  Allow saving coarse route search history (origin rounded to ~1 km for privacy). You can turn this off or delete history anytime.
                </span>
              </label>
            </>
          )}

          {err && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">{err}</p>}

          <button
            disabled={busy}
            className="w-full rounded-lg bg-medical py-2 text-sm font-medium text-white hover:bg-medical-dark disabled:opacity-60"
          >
            {busy ? 'Please wait…' : mode === 'login' ? 'Sign in' : 'Create account'}
          </button>
        </form>

        <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-3 text-[11px] text-slate-600">
          <div className="font-semibold text-slate-700">Demo Prototype Accounts (Password: <code>Demo@12345</code>)</div>
          <ul className="mt-1 space-y-0.5">
            <li>Patient: <code>patient@example.com</code></li>
            <li>Staff: <code>staff.a@example.com</code> … <code>staff.e@example.com</code></li>
            <li>Admin: <code>admin@example.com</code></li>
          </ul>
        </div>
      </div>
    </div>
  )
}
