import { useCallback, useEffect, useState } from 'react'
import { api, authApi } from '../api'
import { useAuth } from '../auth'
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorBanner,
  Field,
  Icon,
  Input,
  Modal,
  PageHeader,
  Select,
  Spinner,
  SuccessBanner,
} from '../components/Ui'
import type { InviteResponse, MemberOut, Role, TenantSettings } from '../types'
import { ROLE_LABELS, formatDate, roleAtLeast } from '../util'

const ROLES: Role[] = ['owner', 'admin', 'agent', 'viewer']

export function SettingsPage() {
  const { me, refreshMe } = useAuth()
  const isAdmin = roleAtLeast(me?.role, 'admin')
  const isOwner = me?.role === 'owner'
  const [settings, setSettings] = useState<TenantSettings | null>(null)
  const [members, setMembers] = useState<MemberOut[]>([])
  const [name, setName] = useState('')
  const [origins, setOrigins] = useState('')
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [inviteOpen, setInviteOpen] = useState(false)
  const [inviteEmail, setInviteEmail] = useState('')
  const [inviteRole, setInviteRole] = useState<Role>('agent')
  const [invited, setInvited] = useState<InviteResponse | null>(null)
  const [rotating, setRotating] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const memberList = await authApi.members()
      setMembers(memberList)
      if (isAdmin) {
        const tenant = await api.get<TenantSettings>('/admin/tenant')
        setSettings(tenant)
        setName(tenant.name)
        setOrigins((tenant.allowed_origins ?? []).join('\n'))
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载设置失败')
    } finally {
      setLoading(false)
    }
  }, [isAdmin])

  useEffect(() => {
    void load()
  }, [load])

  const save = async () => {
    setSaving(true)
    setError(null)
    setSuccess(null)
    try {
      const updated = await api.patch<TenantSettings>('/admin/tenant', {
        name: name.trim(),
        allowed_origins: origins
          .split('\n')
          .map((line) => line.trim())
          .filter(Boolean),
      })
      setSettings(updated)
      setName(updated.name)
      setOrigins((updated.allowed_origins ?? []).join('\n'))
      setSuccess('租户设置已保存。')
      await refreshMe()
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存失败')
    } finally {
      setSaving(false)
    }
  }

  const rotate = async () => {
    setRotating(true)
    setError(null)
    try {
      const updated = await api.post<TenantSettings>('/admin/tenant/rotate-key')
      setSettings(updated)
      setSuccess('公钥已轮换，请更新已部署的 widget 代码。')
    } catch (err) {
      setError(err instanceof Error ? err.message : '轮换失败')
    } finally {
      setRotating(false)
    }
  }

  const invite = async () => {
    setError(null)
    try {
      const response = await authApi.invite(inviteEmail.trim(), inviteRole)
      setInvited(response)
      setInviteOpen(false)
      setInviteEmail('')
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : '邀请失败')
    }
  }

  const updateRole = async (member: MemberOut, role: Role) => {
    setError(null)
    try {
      const updated = await authApi.updateMember(member.user_id, role)
      setMembers((current) =>
        current.map((item) => (item.user_id === updated.user_id ? updated : item)),
      )
      setSuccess(`${member.email} 的角色已更新为 ${ROLE_LABELS[role]}。`)
    } catch (err) {
      setError(err instanceof Error ? err.message : '更新角色失败')
    }
  }

  const copy = async (text: string, label: string) => {
    try {
      await navigator.clipboard.writeText(text)
      setSuccess(`${label}已复制到剪贴板。`)
    } catch {
      setError('复制失败，请手动选择复制。')
    }
  }

  const widgetSnippet = settings
    ? `<script src="${window.location.origin}/widget.js?key=${settings.publishable_key}" async></script>`
    : ''

  if (loading) return <Spinner label="加载设置…" />

  return (
    <>
      <PageHeader
        title="设置"
        description="租户信息、成员权限与网站小组件接入"
        actions={
          isAdmin && (
            <Button variant="secondary" size="sm" onClick={() => void load()}>
              <Icon name="refresh" size={15} /> 刷新
            </Button>
          )
        }
      />
      <ErrorBanner message={error} />
      <SuccessBanner message={success} />

      {!isAdmin && (
        <Card>
          <EmptyState
            title="当前角色为只读"
            description="只有管理员可以修改租户设置与邀请成员；你仍可在下方查看成员列表。"
          />
        </Card>
      )}

      <div className="settings-grid">
        {isAdmin && settings && (
          <>
            <Card title="租户信息" subtitle={`计划：${settings.plan} · 标识：${settings.slug}`}>
              <div className="form-grid">
                <Field label="工作区名称" className="span-2">
                  <Input value={name} onChange={(event) => setName(event.target.value)} />
                </Field>
                <Field
                  label="允许嵌入的网站 Origin"
                  hint="每行一个，例如 https://shop.example.com；留空时仅允许非生产环境任意来源。"
                  className="span-2"
                >
                  <textarea
                    className="input textarea mono"
                    rows={4}
                    value={origins}
                    onChange={(event) => setOrigins(event.target.value)}
                    placeholder="https://shop.example.com"
                  />
                </Field>
              </div>
              <div className="card-actions">
                <Button onClick={() => void save()} loading={saving}>
                  保存设置
                </Button>
              </div>
            </Card>

            <Card
              title="网站小组件"
              subtitle="把下面代码放到你的网页 </body> 前即可启用"
              action={
                <Badge tone="info">
                  <Icon name="spark" size={13} /> 1 行接入
                </Badge>
              }
            >
              <div className="stack">
                <div className="field-label">Publishable key</div>
                <div className="key-row">
                  <code className="code-block">{settings.publishable_key}</code>
                  <Button variant="secondary" size="sm" onClick={() => void copy(settings.publishable_key, '公钥')}>
                    <Icon name="copy" size={14} /> 复制
                  </Button>
                </div>
                <div className="field-label">嵌入代码</div>
                <pre className="code-block snippet">{widgetSnippet}</pre>
                <div className="card-actions between">
                  <Button variant="secondary" size="sm" onClick={() => void copy(widgetSnippet, '嵌入代码')}>
                    <Icon name="copy" size={14} /> 复制代码
                  </Button>
                  <Button variant="ghost" size="sm" loading={rotating} onClick={() => void rotate()}>
                    <Icon name="refresh" size={14} /> 轮换公钥
                  </Button>
                </div>
                <p className="field-hint">
                  widget 会校验 Origin 白名单；轮换公钥后旧代码立即失效，需要重新嵌入。当前页面本身也可作为客服控制台使用。
                </p>
              </div>
            </Card>
          </>
        )}

        <Card
          title="成员与权限"
          subtitle={`${members.length} 位成员 · owner 可管理 owner，其他管理员可管理客服/只读`}
          className="span-all"
          action={
            isAdmin && (
              <Button size="sm" onClick={() => setInviteOpen(true)}>
                <Icon name="plus" size={15} /> 邀请成员
              </Button>
            )
          }
        >
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>成员</th>
                  <th>角色</th>
                  <th>加入时间</th>
                </tr>
              </thead>
              <tbody>
                {members.map((member) => (
                  <tr key={member.user_id}>
                    <td>
                      <div>{member.name || member.email.split('@')[0]}</div>
                      <div className="cell-sub">{member.email}</div>
                    </td>
                    <td>
                      {isAdmin && (isOwner || (member.role !== 'owner' && member.user_id !== me?.user.id)) ? (
                        <Select
                          className="inline-select"
                          value={member.role}
                          onChange={(event) => void updateRole(member, event.target.value as Role)}
                        >
                          {ROLES.filter((role) => isOwner || role !== 'owner').map((role) => (
                            <option key={role} value={role}>
                              {ROLE_LABELS[role]}
                            </option>
                          ))}
                        </Select>
                      ) : (
                        <Badge tone={member.role === 'owner' ? 'brand' : 'neutral'}>
                          {ROLE_LABELS[member.role]}
                        </Badge>
                      )}
                    </td>
                    <td className="muted">{formatDate(member.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>

        {isAdmin && (
          <Card title="安全与配额" subtitle="当前环境默认值" className="span-all">
            <dl className="kv">
              <div>
                <dt>当前角色</dt>
                <dd>
                  <Badge tone="brand">{ROLE_LABELS[me?.role ?? 'viewer']}</Badge>
                </dd>
              </div>
              <div>
                <dt>租户 ID</dt>
                <dd className="mono">{me?.tenant_id}</dd>
              </div>
              <div>
                <dt>月度配额</dt>
                <dd>由后端 TP_QUOTA_MONTHLY_* 控制；超出后按软降级策略转人工。</dd>
              </div>
              <div>
                <dt>数据隔离</dt>
                <dd>应用层强制 tenant_id，Postgres 额外启用 RLS；跨租户访问返回 404。</dd>
              </div>
            </dl>
          </Card>
        )}
      </div>

      <Modal
        open={inviteOpen}
        title="邀请成员"
        onClose={() => setInviteOpen(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setInviteOpen(false)}>
              取消
            </Button>
            <Button onClick={() => void invite()} disabled={!inviteEmail.trim()}>
              发送邀请
            </Button>
          </>
        }
      >
        <div className="form-grid">
          <Field label="邮箱" className="span-2">
            <Input
              type="email"
              value={inviteEmail}
              placeholder="colleague@example.com"
              onChange={(event) => setInviteEmail(event.target.value)}
            />
          </Field>
          <Field label="角色">
            <Select value={inviteRole} onChange={(event) => setInviteRole(event.target.value as Role)}>
              {ROLES.filter((role) => isOwner || role !== 'owner').map((role) => (
                <option key={role} value={role}>
                  {ROLE_LABELS[role]}
                </option>
              ))}
            </Select>
          </Field>
        </div>
      </Modal>

      <Modal
        open={Boolean(invited)}
        title="成员邀请已创建"
        onClose={() => setInvited(null)}
        footer={<Button onClick={() => setInvited(null)}>知道了</Button>}
      >
        {invited && (
          <div className="stack">
            <p>
              已为 {invited.email} 创建邀请（角色 {ROLE_LABELS[invited.role]}），
              对方需打开下面链接并确认后才会加入工作区。
            </p>
            <p className="muted">邀请链接（{new Date(invited.expires_at).toLocaleString()} 前有效）：</p>
            <code className="code-block">{invited.invite_url}</code>
            {invited.note ? <p className="muted">{invited.note}</p> : null}
            <p className="muted">生产环境请配置邮件发送，或将链接通过安全渠道转交；链接只可使用一次。</p>
          </div>
        )}
      </Modal>
    </>
  )
}
