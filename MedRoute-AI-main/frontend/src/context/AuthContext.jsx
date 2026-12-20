import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import {
  fetchMe,
  fetchNotifications,
  login as apiLogin,
  logout as apiLogout,
  markAllNotificationsRead,
  markNotificationRead,
  register as apiRegister,
} from '../services/api.js'
import { createNotificationSocket } from '../services/websocket.js'

const SESSION_KEY = 'medroute_session'
const AuthContext = createContext(null)

function loadStoredSession() {
  try {
    return JSON.parse(sessionStorage.getItem(SESSION_KEY)) || null
  } catch {
    return null
  }
}

export function AuthProvider({ children }) {
  const [session, setSession] = useState(loadStoredSession)
  const [notifications, setNotifications] = useState([])
  const [unreadCount, setUnreadCount] = useState(0)

  const saveSession = useCallback((next) => {
    if (next) sessionStorage.setItem(SESSION_KEY, JSON.stringify(next))
    else sessionStorage.removeItem(SESSION_KEY)
    setSession(next)
  }, [])

  const refreshProfile = useCallback(async () => {
    if (!session?.token) return null
    try {
      const r = await fetchMe(session.token)
      const next = { token: session.token, user: r.user }
      saveSession(next)
      return r.user
    } catch (err) {
      if (err.status === 401 || err.status === 403) saveSession(null)
      return null
    }
  }, [session?.token, saveSession])

  const loadNotifications = useCallback(async () => {
    if (!session?.token) {
      setNotifications([])
      setUnreadCount(0)
      return
    }
    try {
      const r = await fetchNotifications(session.token)
      setNotifications(r.notifications || [])
      setUnreadCount(r.unread_count || 0)
    } catch {
      /* fallback polling handles recovery */
    }
  }, [session?.token])

  useEffect(() => {
    if (!session?.token) {
      setNotifications([])
      setUnreadCount(0)
      return undefined
    }
    loadNotifications()
    const sock = createNotificationSocket({
      token: session.token,
      onNotification: (notif) => {
        setNotifications((prev) => (prev.some((n) => n.notification_id === notif.notification_id) ? prev : [notif, ...prev]))
        setUnreadCount((c) => c + 1)
      },
    })
    // Fallback periodic refresh
    const poll = setInterval(loadNotifications, 45000)
    return () => {
      sock.close()
      clearInterval(poll)
    }
  }, [session?.token, loadNotifications])

  const login = useCallback(
    async (email, password) => {
      const r = await apiLogin(email, password)
      const next = { token: r.access_token, user: r.user }
      saveSession(next)
      return next
    },
    [saveSession],
  )

  const register = useCallback(
    async (payload) => {
      const r = await apiRegister(payload)
      const next = { token: r.access_token, user: r.user }
      saveSession(next)
      return next
    },
    [saveSession],
  )

  const signOut = useCallback(async () => {
    const tok = session?.token
    saveSession(null)
    setNotifications([])
    setUnreadCount(0)
    if (tok) {
      try {
        await apiLogout(tok)
      } catch {
        /* ignore network errors on sign out */
      }
    }
  }, [session?.token, saveSession])

  const markRead = useCallback(
    async (id) => {
      if (!session?.token) return
      await markNotificationRead(id, session.token)
      setNotifications((prev) => prev.map((n) => (n.notification_id === id ? { ...n, read: true } : n)))
      setUnreadCount((c) => Math.max(0, c - 1))
    },
    [session?.token],
  )

  const markAllRead = useCallback(async () => {
    if (!session?.token) return
    await markAllNotificationsRead(session.token)
    setNotifications((prev) => prev.map((n) => ({ ...n, read: true })))
    setUnreadCount(0)
  }, [session?.token])

  return (
    <AuthContext.Provider
      value={{
        session,
        token: session?.token || null,
        user: session?.user || null,
        notifications,
        unreadCount,
        login,
        register,
        signOut,
        refreshProfile,
        loadNotifications,
        markRead,
        markAllRead,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  return useContext(AuthContext)
}
