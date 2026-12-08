import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import { api, sessionFromMe, type Session } from './api'
import type { Me } from './types'

interface AuthContextValue {
  session: Session | null
  me: Me | null
  loading: boolean
  login: (email: string, password: string) => Promise<void>
  logout: () => Promise<void>
  switchTenant: (tenantId: string) => Promise<void>
  refreshMe: () => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSessionState] = useState<Session | null>(null)
  const [me, setMe] = useState<Me | null>(null)
  const [loading, setLoading] = useState(true)

  const applyMe = useCallback((next: Me) => {
    setMe(next)
    setSessionState(sessionFromMe(next))
  }, [])

  const refreshMe = useCallback(async () => {
    if (!session) return
    applyMe(await api.me())
  }, [applyMe, session])

  useEffect(() => {
    let cancelled = false
    api
      .bootstrap()
      .then(async (next) => {
        if (cancelled) return
        setSessionState(next)
        setMe(await api.me())
      })
      .catch(() => {
        if (!cancelled) {
          setSessionState(null)
          setMe(null)
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  const login = useCallback(
    async (email: string, password: string) => {
      await api.login(email, password)
      applyMe(await api.me())
    },
    [applyMe],
  )

  const logout = useCallback(async () => {
    await api.logout()
    setMe(null)
    setSessionState(null)
  }, [])

  const switchTenant = useCallback(
    async (tenantId: string) => {
      await api.switchTenant(tenantId)
      applyMe(await api.me())
    },
    [applyMe],
  )

  const value = useMemo<AuthContextValue>(
    () => ({ session, me, loading, login, logout, switchTenant, refreshMe }),
    [session, me, loading, login, logout, switchTenant, refreshMe],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext)
  if (!context) throw new Error('useAuth must be used inside AuthProvider')
  return context
}
