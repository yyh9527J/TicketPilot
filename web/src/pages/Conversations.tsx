import { useCallback, useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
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
import type {
  ChatResponse,
  Citation,
  ConversationDetail,
  ConversationOut,
  ListResponse,
} from '../types'
import { STATUS_LABELS, formatDate, timeAgo } from '../util'

const ROLE_LABELS: Record<string, string> = {
  user: '客户',
  assistant: 'AI',
  agent: '人工客服',
  system: '系统',
}

export function ConversationsPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const [items, setItems] = useState<ConversationOut[]>([])
  const [total, setTotal] = useState(0)
  const [status, setStatus] = useState('')
  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [detail, setDetail] = useState<ConversationDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState('')
  const [sending, setSending] = useState(false)
  const [handoffOpen, setHandoffOpen] = useState(false)
  const [handoffReason, setHandoffReason] = useState('')
  const [handoffBusy, setHandoffBusy] = useState(false)

  const loadList = useCallback(async () => {
    setLoading(true)
    try {
      const params = new URLSearchParams({ limit: '50' })
      if (status) params.set('status', status)
      if (query.trim()) params.set('q', query.trim())
      const data = await api.get<ListResponse<ConversationOut>>(`/conversations?${params.toString()}`)
      setItems(data.items)
      setTotal(data.total)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载会话失败')
    } finally {
      setLoading(false)
    }
  }, [status, query])

  const loadMore = async () => {
    setLoadingMore(true)
    try {
      const params = new URLSearchParams({ limit: '50', offset: String(items.length) })
      if (status) params.set('status', status)
      if (query.trim()) params.set('q', query.trim())
      const data = await api.get<ListResponse<ConversationOut>>(`/conversations?${params.toString()}`)
      setItems((current) => [...current, ...data.items])
      setTotal(data.total)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载更多会话失败')
    } finally {
      setLoadingMore(false)
    }
  }

  const loadDetail = useCallback(async (conversationId: string) => {
    setDetailLoading(true)
    setError(null)
    try {
      const data = await api.get<ConversationDetail>(`/conversations/${conversationId}`)
      setDetail(data)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载会话详情失败')
      setDetail(null)
    } finally {
      setDetailLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadList()
  }, [loadList])

  useEffect(() => {
    if (id) void loadDetail(id)
    else setDetail(null)
  }, [id, loadDetail])

  const select = (conversation: ConversationOut) => {
    navigate(`/conversations/${conversation.id}`)
  }

  const sendMessage = async () => {
    if (!id || !message.trim()) return
    setSending(true)
    setError(null)
    try {
      if (detail?.conversation.status === 'escalated') {
        await api.post(`/conversations/${id}/messages`, { content: message })
      } else {
        await api.post<ChatResponse>('/chat', {
          message,
          conversation_id: id,
          channel: 'admin',
        })
      }
      setMessage('')
      await loadDetail(id)
      await loadList()
    } catch (err) {
      setError(err instanceof Error ? err.message : '发送失败')
    } finally {
      setSending(false)
    }
  }

  const handoff = async () => {
    if (!id || !handoffReason.trim()) return
    setHandoffBusy(true)
    try {
      await api.post(`/conversations/${id}/handoff`, { reason: handoffReason.trim() })
      setHandoffOpen(false)
      setHandoffReason('')
      await loadDetail(id)
      await loadList()
    } catch (err) {
      setError(err instanceof Error ? err.message : '转人工失败')
    } finally {
      setHandoffBusy(false)
    }
  }

  return (
    <>
      <PageHeader title="对话" description={`共 ${total} 段会话 · 支持查看引用与人工接管`} />
      <ErrorBanner message={error} />

      <div className="conversation-layout">
        <aside className="conversation-list card">
          <div className="conversation-filters">
            <Input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="搜索标题…"
            />
            <Select value={status} onChange={(event) => setStatus(event.target.value)}>
              <option value="">全部</option>
              <option value="open">进行中</option>
              <option value="escalated">已转人工</option>
              <option value="closed">已关闭</option>
            </Select>
          </div>
          <div className="conversation-items">
            {loading ? (
              <Spinner />
            ) : items.length === 0 ? (
              <EmptyState title="没有会话" />
            ) : (
              items.map((conversation) => (
                <button
                  key={conversation.id}
                  className={`conversation-item ${conversation.id === id ? 'selected' : ''}`}
                  onClick={() => select(conversation)}
                >
                  <div className="conversation-item-head">
                    <strong>{conversation.title || '未命名会话'}</strong>
                    <Badge tone={toneForStatus(conversation.status)}>
                      {STATUS_LABELS[conversation.status] ?? conversation.status}
                    </Badge>
                  </div>
                  <div className="conversation-item-meta">
                    <span>{conversation.channel}</span>
                    <span>{conversation.end_user_id ?? '匿名客户'}</span>
                    <span>{timeAgo(conversation.updated_at)}</span>
                  </div>
                </button>
              ))
            )}
            {!loading && items.length < total && (
              <div className="list-more">
                <Button variant="secondary" size="sm" loading={loadingMore} onClick={() => void loadMore()}>
                  加载更多（{items.length}/{total}）
                </Button>
              </div>
            )}
          </div>
        </aside>

        <section className="conversation-detail card">
          {!id ? (
            <EmptyState title="选择一段会话" description="左侧列表展示所有 AI 与客户的互动记录。" />
          ) : detailLoading ? (
            <Spinner label="加载对话…" />
          ) : !detail ? (
            <EmptyState title="会话不存在" description="可能已被删除或不属于当前租户。" />
          ) : (
            <>
              <header className="conversation-head">
                <div>
                  <h2>{detail.conversation.title || '未命名会话'}</h2>
                  <p>
                    {detail.conversation.channel} · {detail.conversation.end_user_id ?? '匿名客户'} ·{' '}
                    创建于 {formatDate(detail.conversation.created_at)}
                  </p>
                </div>
                <div className="conversation-head-actions">
                  <Badge tone={toneForStatus(detail.conversation.status)}>
                    {STATUS_LABELS[detail.conversation.status] ?? detail.conversation.status}
                  </Badge>
                  {detail.conversation.status === 'open' && (
                    <Button variant="secondary" size="sm" onClick={() => setHandoffOpen(true)}>
                      转人工
                    </Button>
                  )}
                </div>
              </header>

              {detail.conversation.handoff_reason && (
                <div className="handoff-note">
                  <strong>转人工原因：</strong>
                  {detail.conversation.handoff_reason}
                </div>
              )}

              <div className="messages">
                {detail.messages.map((item) => (
                  <div className={`message message-${item.role}`} key={item.id}>
                    <div className="bubble">
                      <div className="bubble-head">
                        <span>{ROLE_LABELS[item.role] ?? item.role}</span>
                        <time>{formatDate(item.created_at)}</time>
                      </div>
                      <p className="bubble-text">{item.content}</p>
                      {item.citations && item.citations.length > 0 && (
                        <div className="citations">
                          {item.citations.map((citation: Citation, index: number) => (
                            <span className="citation" key={`${citation.source_id}-${index}`}>
                              [{index + 1}] {citation.title}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                ))}
              </div>

              <div className="composer">
                <Textarea
                  rows={2}
                  value={message}
                  onChange={(event) => setMessage(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' && !event.shiftKey) {
                      event.preventDefault()
                      void sendMessage()
                    }
                  }}
                  placeholder="以人工客服身份继续这段对话（Enter 发送，Shift+Enter 换行）"
                  disabled={detail.conversation.status === 'closed'}
                />
                <Button
                  onClick={() => void sendMessage()}
                  loading={sending}
                  disabled={!message.trim() || detail.conversation.status === 'closed'}
                >
                  <Icon name="send" size={16} /> 发送
                </Button>
              </div>
            </>
          )}
        </section>
      </div>

      <Modal
        open={handoffOpen}
        title="转人工"
        onClose={() => setHandoffOpen(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setHandoffOpen(false)}>
              取消
            </Button>
            <Button onClick={() => void handoff()} loading={handoffBusy} disabled={!handoffReason.trim()}>
              确认转人工
            </Button>
          </>
        }
      >
        <Field label="原因" hint="会写入会话与审计日志，便于后续复盘">
          <Textarea
            rows={4}
            value={handoffReason}
            onChange={(event) => setHandoffReason(event.target.value)}
            placeholder="例如：客户要求修改已支付订单的收货地址"
          />
        </Field>
        <div className="mt-8">
          <Card title="会话信息">
            <dl className="kv">
              <div>
                <dt>会话 ID</dt>
                <dd>{detail?.conversation.id}</dd>
              </div>
              <div>
                <dt>消息数</dt>
                <dd>{detail?.messages.length ?? 0}</dd>
              </div>
            </dl>
          </Card>
        </div>
      </Modal>
    </>
  )
}
