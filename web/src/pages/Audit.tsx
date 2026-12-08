import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../api'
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
  Spinner,
} from '../components/Ui'
import type { AuditLogOut, ListResponse } from '../types'
import { formatDate, prettyJson, roleAtLeast } from '../util'

const ACTION_LABELS: Record<string, string> = {
  'user.registered': '用户注册',
  'user.logged_in': '用户登录',
  'member.invited': '邀请成员',
  'member.role_changed': '调整成员角色',
  'knowledge.source_created': '新建知识来源',
  'knowledge.source_reprocess_requested': '请求重新处理来源',
  'knowledge.source_deleted': '删除知识来源',
  'order.created': '创建演示订单',
  'ticket.created': '创建工单',
  'ticket.updated': '更新工单',
  'action.approved': '批准动作',
  'action.rejected': '拒绝动作',
  'conversation.handoff_requested': '对话请求转人工',
  'tenant.settings_updated': '更新租户设置',
  'tenant.publishable_key_rotated': '轮换发布密钥',
}

const PAGE_SIZE = 50

export function AuditPage() {
  const { me } = useAuth()
  const isAdmin = roleAtLeast(me?.role, 'admin')
  const [items, setItems] = useState<AuditLogOut[]>([])
  const [total, setTotal] = useState(0)
  const [offset, setOffset] = useState(0)
  const [action, setAction] = useState('')
  const [actorId, setActorId] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<AuditLogOut | null>(null)

  const load = useCallback(async () => {
    if (!isAdmin) return
    setLoading(true)
    setError(null)
    try {
      const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) })
      if (action.trim()) params.set('action', action.trim())
      if (actorId.trim()) params.set('actor_id', actorId.trim())
      const data = await api.get<ListResponse<AuditLogOut>>(`/admin/audit?${params.toString()}`)
      setItems(data.items)
      setTotal(data.total)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载审计日志失败')
    } finally {
      setLoading(false)
    }
  }, [action, actorId, isAdmin, offset])

  useEffect(() => {
    void load()
  }, [load])

  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const currentPage = Math.floor(offset / PAGE_SIZE) + 1

  const exportCsv = () => {
    const header = ['时间', '操作者类型', '操作者', '动作', '对象类型', '对象', '请求ID']
    const rows = items.map((row) => [
      formatDate(row.created_at),
      row.actor_type,
      row.actor_id ?? '',
      row.action,
      row.target_type ?? '',
      row.target_id ?? '',
      row.request_id ?? '',
    ])
    const escape = (value: string) => `"${value.replaceAll('"', '""')}"`
    const csv = [header, ...rows].map((line) => line.map(escape).join(',')).join('\r\n')
    const blob = new Blob([`\ufeff${csv}`], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = `audit-${new Date().toISOString().slice(0, 10)}.csv`
    anchor.click()
    URL.revokeObjectURL(url)
  }

  const actions = useMemo(
    () => Array.from(new Set([...Object.keys(ACTION_LABELS), ...items.map((item) => item.action)])).sort(),
    [items],
  )

  if (!isAdmin) {
    return (
      <>
        <PageHeader title="审计日志" description="仅管理员可查看租户内审计记录" />
        <Card>
          <EmptyState title="权限不足" description="当前角色无法访问审计日志，请联系租户管理员。" />
        </Card>
      </>
    )
  }

  return (
    <>
      <PageHeader
        title="审计日志"
        description={`共 ${total} 条记录 · 覆盖登录、知识库、工单与审批`}
        actions={
          <>
            <Button variant="secondary" size="sm" onClick={exportCsv} disabled={items.length === 0}>
              导出本页 CSV
            </Button>
            <Button variant="secondary" size="sm" onClick={() => void load()}>
              <Icon name="refresh" size={15} /> 刷新
            </Button>
          </>
        }
      />
      <ErrorBanner message={error} />

      <Card bodyClassName="flush">
        <div className="filters">
          <Field label="动作筛选">
            <Input
              list="audit-actions"
              value={action}
              placeholder="如 action.approved"
              onChange={(event) => {
                setAction(event.target.value)
                setOffset(0)
              }}
            />
            <datalist id="audit-actions">
              {actions.map((value) => (
                <option key={value} value={value}>
                  {ACTION_LABELS[value] ?? value}
                </option>
              ))}
            </datalist>
          </Field>
          <Field label="操作者 ID">
            <Input
              value={actorId}
              placeholder="用户 UUID"
              onChange={(event) => {
                setActorId(event.target.value)
                setOffset(0)
              }}
            />
          </Field>
        </div>

        {loading ? (
          <Spinner label="加载审计日志…" />
        ) : items.length === 0 ? (
          <EmptyState title="没有审计记录" description="调整筛选条件，或先进行一次知识库/工单操作。" />
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>时间</th>
                  <th>操作者</th>
                  <th>动作</th>
                  <th>对象</th>
                  <th>请求 ID</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {items.map((row) => (
                  <tr key={row.id}>
                    <td className="muted nowrap">{formatDate(row.created_at)}</td>
                    <td>
                      <Badge tone={row.actor_type === 'system' ? 'info' : 'neutral'}>{row.actor_type}</Badge>
                      <div className="cell-sub mono">{row.actor_id?.slice(0, 8) ?? '—'}</div>
                    </td>
                    <td>
                      <span className="mono">{row.action}</span>
                      <div className="cell-sub">{ACTION_LABELS[row.action] ?? '—'}</div>
                    </td>
                    <td>
                      {row.target_type ?? '—'}
                      <div className="cell-sub mono">{row.target_id?.slice(0, 12) ?? '—'}</div>
                    </td>
                    <td className="muted mono">{row.request_id?.slice(0, 8) ?? '—'}</td>
                    <td>
                      <button className="link-btn" onClick={() => setSelected(row)}>
                        详情
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {total > PAGE_SIZE && (
          <div className="pager">
            <span className="muted">
              第 {currentPage} / {pages} 页
            </span>
            <Button
              variant="secondary"
              size="sm"
              disabled={offset === 0}
              onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
            >
              上一页
            </Button>
            <Button
              variant="secondary"
              size="sm"
              disabled={offset + PAGE_SIZE >= total}
              onClick={() => setOffset(offset + PAGE_SIZE)}
            >
              下一页
            </Button>
          </div>
        )}
      </Card>

      <Modal open={Boolean(selected)} title="审计详情" onClose={() => setSelected(null)} wide>
        {selected && (
          <dl className="kv">
            <div>
              <dt>动作</dt>
              <dd className="mono">{selected.action}</dd>
            </div>
            <div>
              <dt>操作者</dt>
              <dd className="mono">
                {selected.actor_type} / {selected.actor_id ?? '—'}
              </dd>
            </div>
            <div>
              <dt>对象</dt>
              <dd className="mono">
                {selected.target_type ?? '—'} / {selected.target_id ?? '—'}
              </dd>
            </div>
            <div>
              <dt>请求 ID</dt>
              <dd className="mono">{selected.request_id ?? '—'}</dd>
            </div>
            <div>
              <dt>时间</dt>
              <dd>{formatDate(selected.created_at)}</dd>
            </div>
            <div className="span-2">
              <dt>详情</dt>
              <dd>
                <pre className="args-block">{prettyJson(selected.detail)}</pre>
              </dd>
            </div>
          </dl>
        )}
      </Modal>
    </>
  )
}
