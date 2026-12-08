import type { Role } from './types'

export function cx(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(' ')
}

export function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  if (Math.abs(value) >= 100000) return `${(value / 10000).toFixed(1)}万`
  return new Intl.NumberFormat('zh-CN').format(value)
}

export function formatPercent(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return `${(value * 100).toFixed(digits)}%`
}

export function formatMoney(cents: number | null | undefined): string {
  if (cents === null || cents === undefined) return '—'
  return `¥${(cents / 100).toFixed(2)}`
}

export function formatDate(value: string | null | undefined, withTime = true): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const options: Intl.DateTimeFormatOptions = withTime
    ? { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }
    : { year: 'numeric', month: '2-digit', day: '2-digit' }
  return new Intl.DateTimeFormat('zh-CN', options).format(date)
}

export function timeAgo(value: string | null | undefined): string {
  if (!value) return '—'
  const then = new Date(value).getTime()
  if (Number.isNaN(then)) return '—'
  const seconds = Math.max(1, Math.floor((Date.now() - then) / 1000))
  if (seconds < 60) return `${seconds} 秒前`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes} 分钟前`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} 小时前`
  const days = Math.floor(hours / 24)
  if (days < 30) return `${days} 天前`
  return formatDate(value, false)
}

export const ROLE_LABELS: Record<Role, string> = {
  owner: '所有者',
  admin: '管理员',
  agent: '客服',
  viewer: '只读',
}

export const STATUS_LABELS: Record<string, string> = {
  open: '进行中',
  escalated: '已转人工',
  closed: '已关闭',
  pending: '待处理',
  processing: '处理中',
  ready: '就绪',
  failed: '失败',
  dead: '已终止',
  queued: '排队中',
  running: '运行中',
  succeeded: '已完成',
  approved: '已批准',
  rejected: '已拒绝',
  executed: '已执行',
  resolved: '已解决',
  low: '低',
  normal: '普通',
  high: '高',
  urgent: '紧急',
}

export function roleAtLeast(role: Role | undefined | null, minimum: Role): boolean {
  const rank: Record<Role, number> = { viewer: 1, agent: 2, admin: 3, owner: 4 }
  return Boolean(role) && rank[role as Role] >= rank[minimum]
}

export function prettyJson(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return String(value)
  }
}
