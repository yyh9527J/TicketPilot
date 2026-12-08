import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorBanner,
  Icon,
  PageHeader,
  Spinner,
  StatCard,
  toneForStatus,
} from '../components/Ui'
import type {
  ConversationOut,
  DashboardStats,
  HealthOut,
  ListResponse,
  UsageSummary,
} from '../types'
import { STATUS_LABELS, formatNumber, formatPercent, timeAgo } from '../util'

const KIND_LABELS: Record<string, string> = {
  chat: '对话',
  embedding: '向量化',
  llm: '大模型',
  ingestion: '知识摄取',
}

export function DashboardPage() {
  const [stats, setStats] = useState<DashboardStats | null>(null)
  const [usage, setUsage] = useState<UsageSummary | null>(null)
  const [recent, setRecent] = useState<ConversationOut[]>([])
  const [health, setHealth] = useState<HealthOut | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [statsData, usageData, conversations] = await Promise.all([
        api.get<DashboardStats>('/admin/dashboard'),
        api.get<UsageSummary>('/admin/usage'),
        api.get<ListResponse<ConversationOut>>('/conversations?limit=6'),
      ])
      setStats(statsData)
      setUsage(usageData)
      setRecent(conversations.items)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载失败')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
    fetch('/api/v1/health')
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => data && setHealth(data as HealthOut))
      .catch(() => undefined)
  }, [load])

  const maxBucket = Math.max(1, ...(usage?.buckets ?? []).map((bucket) => bucket.events))
  const autoRate = stats?.auto_resolution_rate ?? null
  const p95 = stats?.p95_latency_ms ?? null

  return (
    <>
      <PageHeader
        title="运营概览"
        description="今日自动客服表现与待处理事项"
        actions={
          <Button variant="secondary" onClick={() => void load()} loading={loading}>
            <Icon name="refresh" size={16} /> 刷新
          </Button>
        }
      />
      <ErrorBanner message={error} />

      {loading && !stats ? (
        <Spinner label="正在加载概览数据…" />
      ) : (
        <>
          <div className="stat-grid">
            <StatCard label="累计对话" value={formatNumber(stats?.conversations_total)} hint={`近 30 天 ${formatNumber(stats?.conversations_30d)}`} />
            <StatCard
              label="自动解决率"
              value={formatPercent(autoRate)}
              hint="未转人工且未关闭的会话占比"
              tone="success"
            />
            <StatCard
              label="待审批动作"
              value={formatNumber(stats?.actions_pending)}
              hint="写操作需人工确认"
              tone={(stats?.actions_pending ?? 0) > 0 ? 'warning' : 'neutral'}
            />
            <StatCard
              label="未结工单"
              value={formatNumber(stats?.tickets_open)}
              hint={`工单总数 ${formatNumber(stats?.tickets_total)}`}
              tone="info"
            />
            <StatCard
              label="P95 首次响应"
              value={p95 === null ? '—' : `${Math.round(p95)} ms`}
              hint="目标 ≤ 8000 ms"
              tone={p95 !== null && p95 > 8000 ? 'danger' : 'brand'}
            />
            <StatCard
              label="知识分块"
              value={formatNumber(stats?.knowledge_chunks)}
              hint={`${formatNumber(stats?.knowledge_sources)} 个来源`}
            />
          </div>

          <div className="grid-2">
            <Card
              title="本月用量"
              subtitle={usage ? `${usage.month} · ${formatNumber(usage.tokens)} tokens` : '按事件类型统计'}
              action={<Badge tone="brand">{usage ? `${usage.conversations} 次对话` : '—'}</Badge>}
            >
              {!usage || usage.buckets.length === 0 ? (
                <EmptyState title="暂无用量" description="发起一次对话后这里会显示统计。" />
              ) : (
                <div className="bars">
                  {usage.buckets.map((bucket) => (
                    <div className="bar-row" key={bucket.kind}>
                      <span className="bar-label">{KIND_LABELS[bucket.kind] ?? bucket.kind}</span>
                      <div className="bar-track">
                        <div
                          className="bar-fill"
                          style={{ width: `${Math.max(6, (bucket.events / maxBucket) * 100)}%` }}
                        />
                      </div>
                      <span className="bar-value">{formatNumber(bucket.events)}</span>
                    </div>
                  ))}
                </div>
              )}
              <div className="usage-foot">
                <span>消息 {formatNumber(usage?.messages)}</span>
                <span>工单 {formatNumber(usage?.tickets)}</span>
                <span>Token {formatNumber(usage?.tokens)}</span>
              </div>
            </Card>

            <Card title="质量与风险" subtitle="基于真实会话与审批队列">
              <div className="quality">
                <div
                  className="ring"
                  style={{
                    background: `conic-gradient(var(--brand) ${Math.round((autoRate ?? 0) * 360)}deg, var(--border) 0deg)`,
                  }}
                >
                  <div className="ring-inner">
                    <strong>{formatPercent(autoRate, 0)}</strong>
                    <span>自动解决</span>
                  </div>
                </div>
                <div className="quality-list">
                  <div>
                    <span>升级人工</span>
                    <strong>{formatNumber(stats?.escalated_total)}</strong>
                  </div>
                  <div>
                    <span>升级率</span>
                    <strong>{formatPercent(stats?.escalation_rate)}</strong>
                  </div>
                  <div>
                    <span>P50 响应</span>
                    <strong>{stats?.p50_latency_ms ? `${Math.round(stats.p50_latency_ms)} ms` : '—'}</strong>
                  </div>
                </div>
              </div>
              <div className="health-strip">
                <span className={`dot ${health?.status === 'ok' ? 'dot-ok' : 'dot-warn'}`} />
                <span>
                  服务 {health?.status ?? '未知'} · DB {health?.database ?? '—'} · 队列{' '}
                  {health?.queue ?? '—'} · LLM {health?.llm ?? '—'}
                </span>
              </div>
            </Card>
          </div>

          <Card
            title="最近对话"
            subtitle="来自 API、后台与公开 widget 的最新会话"
            action={
              <Link className="text-link" to="/conversations">
                查看全部
              </Link>
            }
            bodyClassName="flush"
          >
            {recent.length === 0 ? (
              <EmptyState title="还没有对话" description="在公开 widget 或 API 中发起第一段对话。" />
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>会话</th>
                      <th>渠道</th>
                      <th>状态</th>
                      <th>更新时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    {recent.map((conversation) => (
                      <tr key={conversation.id}>
                        <td>
                          <Link to={`/conversations/${conversation.id}`} className="row-link">
                            {conversation.title || '未命名会话'}
                          </Link>
                          <div className="cell-sub">{conversation.end_user_id ?? conversation.id.slice(0, 8)}</div>
                        </td>
                        <td>{conversation.channel}</td>
                        <td>
                          <Badge tone={toneForStatus(conversation.status)}>
                            {STATUS_LABELS[conversation.status] ?? conversation.status}
                          </Badge>
                        </td>
                        <td className="muted">{timeAgo(conversation.updated_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </>
      )}
    </>
  )
}
