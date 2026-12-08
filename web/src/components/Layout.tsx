import { useEffect, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth'
import { ROLE_LABELS, cx, roleAtLeast } from '../util'
import { Badge, Icon } from './Ui'

const NAV = [
  { to: '/', label: '概览', icon: 'dashboard', end: true, minRole: 'admin' as const },
  { to: '/knowledge', label: '知识库', icon: 'knowledge', minRole: 'viewer' as const },
  { to: '/conversations', label: '对话', icon: 'chat', minRole: 'viewer' as const },
  { to: '/tickets', label: '工单', icon: 'tickets', minRole: 'viewer' as const },
  { to: '/approvals', label: '人工审批', icon: 'approval', minRole: 'agent' as const },
  { to: '/audit', label: '审计日志', icon: 'audit', minRole: 'admin' as const },
  { to: '/settings', label: '设置', icon: 'settings', minRole: 'admin' as const },
]

const TITLES: Record<string, { title: string; subtitle: string }> = {
  '/': { title: '运营概览', subtitle: '实时掌握自动客服的运行质量' },
  '/knowledge': { title: '知识库', subtitle: '摄取、检索与验证你的支持资料' },
  '/conversations': { title: '对话', subtitle: '查看每一次 AI 与客户的互动' },
  '/tickets': { title: '工单', subtitle: '跟踪需要人工跟进的客户问题' },
  '/approvals': { title: '人工审批', subtitle: '写操作必须由人确认后才会执行' },
  '/audit': { title: '审计日志', subtitle: '所有关键动作与租户内操作记录' },
  '/settings': { title: '设置', subtitle: '租户、成员与 widget 接入配置' },
}

export function Layout() {
  const { me, session, logout, switchTenant } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [mobileOpen, setMobileOpen] = useState(false)
  const [switching, setSwitching] = useState(false)
  const active = me ?? null
  const heading = TITLES[location.pathname] ?? { title: 'TicketPilot', subtitle: '' }
  const memberships = active?.memberships ?? []
  const role = active?.role ?? session?.tenant.role ?? 'viewer'
  const nav = NAV.filter((item) => roleAtLeast(role, item.minRole))
  const name = active?.user.name ?? session?.user.name ?? ''
  const email = active?.user.email ?? session?.user.email ?? ''

  useEffect(() => {
    setMobileOpen(false)
  }, [location.pathname])

  const onSwitch = async (tenantId: string) => {
    if (tenantId === active?.tenant_id) return
    setSwitching(true)
    try {
      await switchTenant(tenantId)
      navigate('/')
      window.location.reload()
    } finally {
      setSwitching(false)
    }
  }

  return (
    <div className="shell">
      <aside className={cx('sidebar', mobileOpen && 'sidebar-open')}>
        <div className="brand">
          <div className="brand-mark">
            <Icon name="spark" size={20} />
          </div>
          <div>
            <strong>TicketPilot</strong>
            <span>AI 售后客服</span>
          </div>
        </div>

        <nav className="nav">
          {nav.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) => cx('nav-item', isActive && 'active')}
            >
              <Icon name={item.icon} />
              <span>{item.label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="sidebar-foot">
          <div className="tenant-chip">
            <span className="tenant-initial">{active?.tenant_name?.slice(0, 1) ?? 'T'}</span>
            <div>
              <strong>{active?.tenant_name ?? session?.tenant.name}</strong>
              <span>{ROLE_LABELS[(role ?? 'viewer') as keyof typeof ROLE_LABELS]}</span>
            </div>
          </div>
          <p className="sidebar-note">写操作默认需要人工审批 · 多租户隔离</p>
        </div>
      </aside>

      {mobileOpen && <div className="sidebar-scrim" onClick={() => setMobileOpen(false)} />}

      <main className="main">
        <header className="topbar">
          <button className="icon-btn mobile-menu" onClick={() => setMobileOpen(true)} aria-label="菜单">
            <Icon name="menu" />
          </button>
          <div className="topbar-title">
            <h1>{heading.title}</h1>
            <p>{heading.subtitle}</p>
          </div>
          <div className="topbar-actions">
            {memberships.length > 1 && (
              <select
                className="tenant-select"
                value={active?.tenant_id ?? ''}
                onChange={(event) => onSwitch(event.target.value)}
                disabled={switching}
                aria-label="切换租户"
              >
                {memberships.map((membership) => (
                  <option key={membership.id} value={membership.id}>
                    {membership.name}
                  </option>
                ))}
              </select>
            )}
            {role && <Badge tone="brand">{ROLE_LABELS[role]}</Badge>}
            <div className="user-chip" title={email}>
              <span className="avatar">{name.slice(0, 1).toUpperCase()}</span>
              <span className="user-name">{name}</span>
            </div>
            <button className="icon-btn" onClick={logout} aria-label="退出登录" title="退出登录">
              <Icon name="logout" />
            </button>
          </div>
        </header>

        <div className="content">
          <Outlet />
        </div>
      </main>
    </div>
  )
}
