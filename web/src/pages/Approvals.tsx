import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorBanner,
  Field,
  Icon,
  Modal,
  PageHeader,
  Select,
  Spinner,
  Textarea,
  toneForStatus,
} from '../components/Ui'
import type { ActionOut, ListResponse } from '../types'
import { STATUS_LABELS, formatDate, prettyJson } from '../util'

const TOOL_LABELS: Record<string, string> = {
  create_ticket: '创建工单',
  escalate_to_human: '转人工',
  search_knowledge: '知识检索',
  get_order: '查询订单',
  check_refund_eligibility: '退款资格',
}

export function ApprovalsPage() {
  const [items, setItems] = useState<ActionOut[]>([])
  const [total, setTotal] = useState(0)
  const [status, setStatus] = useState('pending')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [rejecting, setRejecting] = useState<ActionOut | null>(null)
  const [reason, setReason] = useState('')
  const [notice, setNotice] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const params = new URLSearchParams({ limit: '100' })
      if (status) params.set('status', status)
      const data = await api.get<ListResponse<ActionOut>>(`/actions?${params.toString()}`)
      setItems(data.items)
      setTotal(data.total)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载审批队列失败')
    } finally {
      setLoading(false)
    }
  }, [status])

  useEffect(() => {
    void load()
  }, [load])

  const approve = async (action: ActionOut) => {
    setBusyId(action.id)
    setError(null)
    try {
      const response = await api.post<{ action: ActionOut; replayed: boolean }>(
        `/actions/${action.id}/approve`,
      )
      setNotice(response.replayed ? '该审批已处理过，已返回原结果。' : '已批准并执行。')
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : '批准失败')
    } finally {
      setBusyId(null)
    }
  }

  const reject = async () => {
    if (!rejecting || !reason.trim()) return
    setBusyId(rejecting.id)
    try {
      await api.post(`/actions/${rejecting.id}/reject`, { reason: reason.trim() })
      setRejecting(null)
      setReason('')
      setNotice('已拒绝该操作。')
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : '拒绝失败')
    } finally {
      setBusyId(null)
    }
  }

  return (
    <>
      <PageHeader
        title="人工审批"
        description={`共 ${total} 条动作 · 所有写操作都会进入这里`}
        actions={
          <Select value={status} onChange={(event) => setStatus(event.target.value)}>
            <option value="pending">待审批</option>
            <option value="executed">已执行</option>
            <option value="rejected">已拒绝</option>
            <option value="failed">失败</option>
            <option value="">全部</option>
          </Select>
        }
      />
      <ErrorBanner message={error} />
      {notice && <div className="banner banner-success">{notice}</div>}

      {loading ? (
        <Spinner label="加载审批队列…" />
      ) : items.length === 0 ? (
        <Card>
          <EmptyState
            title={status === 'pending' ? '没有待审批动作' : '没有符合条件的动作'}
            description="当客户要求创建工单等写操作时，这里会出现待确认记录。"
          />
        </Card>
      ) : (
        <div className="approval-grid">
          {items.map((action) => (
            <Card
              key={action.id}
              title={
                <span className="approval-title">
                  <Icon name="approval" size={18} />
                  {TOOL_LABELS[action.tool_name] ?? action.tool_name}
                </span>
              }
              subtitle={`请求于 ${formatDate(action.created_at)}`}
              action={
                <Badge tone={toneForStatus(action.status)}>
                  {STATUS_LABELS[action.status] ?? action.status}
                </Badge>
              }
            >
              <div className="approval-body">
                <div className="approval-args">
                  <span className="field-label">参数</span>
                  <pre>{prettyJson(action.args)}</pre>
                </div>
                {action.result && (
                  <div className="approval-result">
                    <span className="field-label">执行结果</span>
                    <pre>{prettyJson(action.result)}</pre>
                  </div>
                )}
                {action.error && <div className="banner banner-error">{action.error}</div>}
                <div className="approval-meta">
                  {action.conversation_id ? (
                    <Link className="text-link" to={`/conversations/${action.conversation_id}`}>
                      查看来源会话
                    </Link>
                  ) : (
                    <span className="muted">无关联会话</span>
                  )}
                  <span className="muted">动作 {action.id.slice(0, 8)}</span>
                </div>
                {action.status === 'pending' && (
                  <div className="approval-actions">
                    <Button
                      variant="danger"
                      size="sm"
                      onClick={() => setRejecting(action)}
                      disabled={busyId === action.id}
                    >
                      <Icon name="x" size={15} /> 拒绝
                    </Button>
                    <Button
                      size="sm"
                      loading={busyId === action.id}
                      onClick={() => void approve(action)}
                    >
                      <Icon name="check" size={15} /> 批准并执行
                    </Button>
                  </div>
                )}
              </div>
            </Card>
          ))}
        </div>
      )}

      <Modal
        open={Boolean(rejecting)}
        title="拒绝操作"
        onClose={() => setRejecting(null)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setRejecting(null)}>
              取消
            </Button>
            <Button variant="danger" onClick={() => void reject()} loading={Boolean(busyId)} disabled={!reason.trim()}>
              确认拒绝
            </Button>
          </>
        }
      >
        <Field label="拒绝原因" hint="会写入审批记录与审计日志">
          <Textarea rows={4} value={reason} onChange={(event) => setReason(event.target.value)} />
        </Field>
        {rejecting && <pre className="args-block">{prettyJson(rejecting.args)}</pre>}
      </Modal>
    </>
  )
}
