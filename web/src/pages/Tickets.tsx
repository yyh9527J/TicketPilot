import { useCallback, useEffect, useState } from 'react'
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
  Select,
  Spinner,
  Textarea,
  toneForStatus,
} from '../components/Ui'
import type { ListResponse, TicketOut } from '../types'
import { STATUS_LABELS, formatDate, roleAtLeast } from '../util'

const PRIORITIES = ['low', 'normal', 'high', 'urgent'] as const
const STATUSES = ['open', 'pending', 'resolved', 'closed'] as const

export function TicketsPage() {
  const { me } = useAuth()
  const canEdit = roleAtLeast(me?.role, 'agent')
  const [items, setItems] = useState<TicketOut[]>([])
  const [total, setTotal] = useState(0)
  const [status, setStatus] = useState('')
  const [priority, setPriority] = useState('')
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [createOpen, setCreateOpen] = useState(false)
  const [form, setForm] = useState({ title: '', description: '', priority: 'normal' })
  const [saving, setSaving] = useState(false)
  const [selected, setSelected] = useState<TicketOut | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const params = new URLSearchParams({ limit: '50' })
      if (status) params.set('status', status)
      if (priority) params.set('priority', priority)
      const data = await api.get<ListResponse<TicketOut>>(`/tickets?${params.toString()}`)
      setItems(data.items)
      setTotal(data.total)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载工单失败')
    } finally {
      setLoading(false)
    }
  }, [status, priority])

  useEffect(() => {
    void load()
  }, [load])

  const loadMore = async () => {
    setLoadingMore(true)
    try {
      const params = new URLSearchParams({ limit: '50', offset: String(items.length) })
      if (status) params.set('status', status)
      if (priority) params.set('priority', priority)
      const data = await api.get<ListResponse<TicketOut>>(`/tickets?${params.toString()}`)
      setItems((current) => [...current, ...data.items])
      setTotal(data.total)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载更多工单失败')
    } finally {
      setLoadingMore(false)
    }
  }

  const create = async () => {
    setSaving(true)
    try {
      await api.post('/tickets', {
        title: form.title,
        description: form.description,
        priority: form.priority,
      })
      setCreateOpen(false)
      setForm({ title: '', description: '', priority: 'normal' })
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建工单失败')
    } finally {
      setSaving(false)
    }
  }

  const patch = async (ticket: TicketOut, changes: Partial<TicketOut>) => {
    try {
      const updated = await api.patch<TicketOut>(`/tickets/${ticket.id}`, changes)
      setItems((current) => current.map((item) => (item.id === ticket.id ? updated : item)))
      if (selected?.id === ticket.id) setSelected(updated)
    } catch (err) {
      setError(err instanceof Error ? err.message : '更新失败')
    }
  }

  return (
    <>
      <PageHeader
        title="工单"
        description={`共 ${total} 张工单 · 来自对话升级或人工创建`}
        actions={
          canEdit && (
            <Button onClick={() => setCreateOpen(true)}>
              <Icon name="plus" size={16} /> 新建工单
            </Button>
          )
        }
      />
      <ErrorBanner message={error} />

      <Card bodyClassName="flush">
        <div className="filters">
          <Select value={status} onChange={(event) => setStatus(event.target.value)}>
            <option value="">全部状态</option>
            {STATUSES.map((value) => (
              <option key={value} value={value}>
                {STATUS_LABELS[value]}
              </option>
            ))}
          </Select>
          <Select value={priority} onChange={(event) => setPriority(event.target.value)}>
            <option value="">全部优先级</option>
            {PRIORITIES.map((value) => (
              <option key={value} value={value}>
                {STATUS_LABELS[value]}
              </option>
            ))}
          </Select>
        </div>
        {loading ? (
          <Spinner label="加载工单…" />
        ) : items.length === 0 ? (
          <EmptyState title="没有工单" description="当客户要求创建工单并完成审批后，这里会出现记录。" />
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>工单</th>
                  <th>优先级</th>
                  <th>状态</th>
                  <th>创建时间</th>
                  <th>更新时间</th>
                </tr>
              </thead>
              <tbody>
                {items.map((ticket) => (
                  <tr key={ticket.id}>
                    <td>
                      <button className="link-btn row-link" onClick={() => setSelected(ticket)}>
                        {ticket.title}
                      </button>
                      <div className="cell-sub">{ticket.description?.slice(0, 60) || '—'}</div>
                    </td>
                    <td>
                      <Badge tone={toneForStatus(ticket.priority)}>
                        {STATUS_LABELS[ticket.priority] ?? ticket.priority}
                      </Badge>
                    </td>
                    <td>
                      {canEdit ? (
                        <Select
                          className="inline-select"
                          value={ticket.status}
                          onChange={(event) =>
                            void patch(ticket, { status: event.target.value as TicketOut['status'] })
                          }
                        >
                          {STATUSES.map((value) => (
                            <option key={value} value={value}>
                              {STATUS_LABELS[value]}
                            </option>
                          ))}
                        </Select>
                      ) : (
                        <Badge tone={toneForStatus(ticket.status)}>
                          {STATUS_LABELS[ticket.status] ?? ticket.status}
                        </Badge>
                      )}
                    </td>
                    <td className="muted">{formatDate(ticket.created_at)}</td>
                    <td className="muted">{formatDate(ticket.updated_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {items.length < total && (
              <div className="list-more">
                <Button variant="secondary" size="sm" loading={loadingMore} onClick={() => void loadMore()}>
                  加载更多（{items.length}/{total}）
                </Button>
              </div>
            )}
          </div>
        )}
      </Card>

      <Modal
        open={createOpen}
        title="新建工单"
        onClose={() => setCreateOpen(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setCreateOpen(false)}>
              取消
            </Button>
            <Button onClick={() => void create()} loading={saving} disabled={!form.title.trim()}>
              创建
            </Button>
          </>
        }
      >
        <div className="form-grid">
          <Field label="标题" className="span-2">
            <Input value={form.title} onChange={(event) => setForm({ ...form, title: event.target.value })} />
          </Field>
          <Field label="优先级">
            <Select value={form.priority} onChange={(event) => setForm({ ...form, priority: event.target.value })}>
              {PRIORITIES.map((value) => (
                <option key={value} value={value}>
                  {STATUS_LABELS[value]}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="描述" className="span-2">
            <Textarea
              rows={5}
              value={form.description}
              onChange={(event) => setForm({ ...form, description: event.target.value })}
              placeholder="补充客户诉求、已尝试的步骤等…"
            />
          </Field>
        </div>
      </Modal>

      <Modal open={Boolean(selected)} title={selected?.title ?? '工单'} onClose={() => setSelected(null)}>
        {selected && (
          <div className="stack">
            <dl className="kv">
              <div>
                <dt>状态</dt>
                <dd>
                  {canEdit ? (
                    <Select
                      value={selected.status}
                      onChange={(event) => {
                        void patch(selected, { status: event.target.value as TicketOut['status'] })
                      }}
                    >
                      {STATUSES.map((value) => (
                        <option key={value} value={value}>
                          {STATUS_LABELS[value]}
                        </option>
                      ))}
                    </Select>
                  ) : (
                    STATUS_LABELS[selected.status]
                  )}
                </dd>
              </div>
              <div>
                <dt>优先级</dt>
                <dd>
                  {canEdit ? (
                    <Select
                      value={selected.priority}
                      onChange={(event) => {
                        void patch(selected, { priority: event.target.value as TicketOut['priority'] })
                      }}
                    >
                      {PRIORITIES.map((value) => (
                        <option key={value} value={value}>
                          {STATUS_LABELS[value]}
                        </option>
                      ))}
                    </Select>
                  ) : (
                    STATUS_LABELS[selected.priority]
                  )}
                </dd>
              </div>
              <div>
                <dt>创建于</dt>
                <dd>{formatDate(selected.created_at)}</dd>
              </div>
            </dl>
            <p className="pre-wrap">{selected.description || '暂无描述'}</p>
          </div>
        )}
      </Modal>
    </>
  )
}
