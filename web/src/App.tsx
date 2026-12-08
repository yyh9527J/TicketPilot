import type { ReactNode } from 'react'
import { HashRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AuthProvider, useAuth } from './auth'
import { Layout } from './components/Layout'
import { Spinner } from './components/Ui'
import { roleAtLeast } from './util'
import { ApprovalsPage } from './pages/Approvals'
import { AuditPage } from './pages/Audit'
import { ConversationsPage } from './pages/Conversations'
import { DashboardPage } from './pages/Dashboard'
import { KnowledgePage } from './pages/Knowledge'
import { InvitePage } from './pages/Invite'
import { LoginPage } from './pages/Login'
import { SettingsPage } from './pages/Settings'
import { TicketsPage } from './pages/Tickets'

function RequireAuth({ children }: { children: ReactNode }) {
  const { session, loading } = useAuth()
  if (loading) {
    return (
      <div className="app-loading">
        <Spinner label="正在校验登录状态…" />
      </div>
    )
  }
  if (!session) return <Navigate to="/login" replace />
  return <>{children}</>
}

function RequireRole({ role, children }: { role: 'viewer' | 'agent' | 'admin'; children: ReactNode }) {
  const { me, session } = useAuth()
  const current = me?.role ?? session?.tenant.role ?? 'viewer'
  if (!roleAtLeast(current, role)) {
    return <Navigate to="/conversations" replace />
  }
  return <>{children}</>
}

export function App() {
  return (
    <AuthProvider>
      <HashRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/invite/:token" element={<InvitePage />} />
          <Route
            element={
              <RequireAuth>
                <Layout />
              </RequireAuth>
            }
          >
            <Route index element={<RequireRole role="admin"><DashboardPage /></RequireRole>} />
            <Route path="knowledge" element={<KnowledgePage />} />
            <Route path="conversations" element={<ConversationsPage />} />
            <Route path="conversations/:id" element={<ConversationsPage />} />
            <Route path="tickets" element={<TicketsPage />} />
            <Route path="approvals" element={<RequireRole role="agent"><ApprovalsPage /></RequireRole>} />
            <Route path="audit" element={<RequireRole role="admin"><AuditPage /></RequireRole>} />
            <Route path="settings" element={<RequireRole role="admin"><SettingsPage /></RequireRole>} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </HashRouter>
    </AuthProvider>
  )
}
