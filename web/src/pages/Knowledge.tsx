import { useCallback, useEffect, useRef, useState } from 'react'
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
  SuccessBanner,
  Textarea,
  toneForStatus,
} from '../components/Ui'
import type { ChunkOut, JobOut, ListResponse, SearchResponse, SourceCreated, SourceOut } from '../types'
import { STATUS_LABELS, formatDate, roleAtLeast } from '../util'

const TYPE_LABELS: Record<string, string> = {
  text: '文本',
  faq: 'FAQ',
  url: '网页',
  pdf: 'PDF',
}

const EMPTY_FORM = { type: 'text', title: '', content: '', uri: '' }

export function KnowledgePage() {
  const { me } = useAuth()
  const canEdit = roleAtLeast(me?.role, 'agent')
  const [sources, setSources] = useState<SourceOut[]>([])
  const [total, setTotal] = useState(0)
  const [status, setStatus] = useState('')
  const [type, setType] = useState('')
  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [createOpen, setCreateOpen] = useState(false)
  const [form, setForm] = useState(EMPTY_FORM)
  const [saving, setSaving] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [searchQuery, setSearchQuery] = useState('退款政策')
  const [searching, setSearching] = useState(false)
  const [searchResult, setSearchResult] = useState<SearchResponse | null>(null)
  const [chunkSource, setChunkSource] = useState<SourceOut | null>(null)
  const [chunks, setChunks] = useState<ChunkOut[]>([])
  const [chunksLoading, setChunksLoading] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const params = new URLSearchParams({ limit: '50' })
      if (status) params.set('status', status)
      if (type) params.set('type', type)
      if (query.trim()) params.set('q', query.trim())
      const data = await api.get<ListResponse<SourceOut>>(`/knowledge/sources?${params.toString()}`)
      setSources(data.items)
      setTotal(data.total)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载知识库失败')
    } finally {
      setLoading(false)
    }
  }, [status, type, query])

  const loadMore = async () => {
    setLoadingMore(true)
    try {
      const params = new URLSearchParams({ limit: '50', offset: String(sources.length) })
      if (status) params.set('status', status)
      if (type) params.set('type', type)
      if (query.trim()) params.set('q', query.trim())
      const data = await api.get<ListResponse<SourceOut>>(`/knowledge/sources?${params.toString()}`)
      setSources((current) => [...current, ...data.items])
      setTotal(data.total)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载更多知识失败')
    } finally {
      setLoadingMore(false)
    }
  }

  useEffect(() => {
    void load()
  }, [load])

  const waitForJob = async (jobId: string) => {
    for (let attempt = 0; attempt < 40; attempt += 1) {
      await new Promise((resolve) => setTimeout(resolve, 800))
      try {
        const job = await api.get<JobOut>(`/knowledge/jobs/${jobId}`)
        if (job.status === 'succeeded' || job.status === 'failed' || job.status === 'dead') {
          if (job.status === 'succeeded') {
            setNotice('知识处理完成，可以检索了。')
          } else {
            setError(job.error ?? '知识处理失败，请检查内容或文件。')
          }
          await load()
          return
        }
      } catch {
        break
      }
    }
    await load()
  }

  const createSource = async () => {
    setSaving(true)
    setError(null)
    try {
      const body =
        form.type === 'url'
          ? { type: form.type, title: form.title, uri: form.uri }
          : { type: form.type, title: form.title, content: form.content }
      const created = await api.post<SourceCreated>('/knowledge/sources', body)
      setCreateOpen(false)
      setForm(EMPTY_FORM)
      setNotice('已提交，正在切分与向量化…')
      await load()
      void waitForJob(created.job_id)
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建失败')
    } finally {
      setSaving(false)
    }
  }

  const uploadPdf = async (file: File) => {
    setUploading(true)
    setError(null)
    try {
      const data = new FormData()
      data.append('file', file)
      data.append('title', file.name.replace(/\.pdf$/i, ''))
      const created = await api.upload<SourceCreated>('/knowledge/sources/upload', data)
      setNotice('PDF 已上传，正在解析…')
      await load()
      void waitForJob(created.job_id)
    } catch (err) {
      setError(err instanceof Error ? err.message : '上传失败')
    } finally {
      setUploading(false)
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  const reprocess = async (source: SourceOut) => {
    setError(null)
    try {
      const created = await api.post<SourceCreated>(`/knowledge/sources/${source.id}/reprocess`)
      setNotice('已重新排队处理。')
      await load()
      void waitForJob(created.job_id)
    } catch (err) {
      setError(err instanceof Error ? err.message : '重新处理失败')
    }
  }

  const remove = async (source: SourceOut) => {
    if (!window.confirm(`确定删除「${source.title}」及其全部分块吗？`)) return
    try {
      await api.del(`/knowledge/sources/${source.id}`)
      setNotice('已删除。')
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : '删除失败')
    }
  }

  const openChunks = async (source: SourceOut) => {
    setChunkSource(source)
    setChunks([])
    setChunksLoading(true)
    try {
      const data = await api.get<ListResponse<ChunkOut>>(`/knowledge/sources/${source.id}/chunks?limit=100`)
      setChunks(data.items)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载分块失败')
    } finally {
      setChunksLoading(false)
    }
  }

  const runSearch = async () => {
    if (!searchQuery.trim()) return
    setSearching(true)
    setError(null)
    try {
      const data = await api.post<SearchResponse>('/knowledge/search', {
        query: searchQuery,
        top_k: 5,
      })
      setSearchResult(data)
    } catch (err) {
      setError(err instanceof Error ? err.message : '检索失败')
    } finally {
      setSearching(false)
    }
  }

  return (
    <>
      <PageHeader
        title="知识库"
        description="所有回答只来自这里的内容；检索不到时会自动转人工"
        actions={
          canEdit && (
            <>
              <input
                ref={fileRef}
                type="file"
                accept="application/pdf,.pdf"
                hidden
                onChange={(event) => {
                  const file = event.target.files?.[0]
                  if (file) void uploadPdf(file)
                }}
              />
              <Button variant="secondary" loading={uploading} onClick={() => fileRef.current?.click()}>
                <Icon name="upload" size={16} /> 上传 PDF
              </Button>
              <Button onClick={() => setCreateOpen(true)}>
                <Icon name="plus" size={16} /> 新增知识
              </Button>
            </>
          )
        }
      />
      <ErrorBanner message={error} />
      <SuccessBanner message={notice} />

      <div className="grid-knowledge">
        <Card title="检索测试" subtitle="与 Agent 使用同一套混合检索（BM25 + 向量 + RRF）">
          <div className="search-row">
            <Input
              value={searchQuery}
              onChange={(event) => setSearchQuery(event.target.value)}
              onKeyDown={(event) => event.key === 'Enter' && void runSearch()}
              placeholder="输入一个客户可能会问的问题…"
            />
            <Button onClick={() => void runSearch()} loading={searching}>
              <Icon name="search" size={16} /> 检索
            </Button>
          </div>
          {searchResult && (
            <div className="search-results">
              <div className="search-meta">
                命中 {searchResult.results.length} 条 · 语料 {searchResult.corpus_size} 块 ·{' '}
                {Object.entries(searchResult.timings_ms)
                  .map(([key, value]) => `${key} ${Math.round(value)}ms`)
                  .join(' · ')}
              </div>
              {searchResult.results.length === 0 && (
                <EmptyState title="没有命中" description="Agent 会因此转人工，请补充知识。" />
              )}
              {searchResult.results.map((hit) => (
                <div className="hit" key={hit.chunk_id}>
                  <div className="hit-head">
                    <Badge tone="info">#{hit.rank}</Badge>
                    <strong>{hit.source_title}</strong>
                    <span className="hit-score">score {hit.score.toFixed(3)}</span>
                  </div>
                  <p>{hit.content}</p>
                  <div className="hit-foot">
                    BM25 {hit.bm25_score.toFixed(3)} · 向量 {hit.vector_score.toFixed(3)}
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>

        <Card title="知识来源" subtitle={`共 ${total} 个来源`} bodyClassName="flush">
          <div className="filters">
            <Input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="按标题搜索…"
            />
            <Select value={status} onChange={(event) => setStatus(event.target.value)}>
              <option value="">全部状态</option>
              <option value="pending">待处理</option>
              <option value="processing">处理中</option>
              <option value="ready">就绪</option>
              <option value="failed">失败</option>
            </Select>
            <Select value={type} onChange={(event) => setType(event.target.value)}>
              <option value="">全部类型</option>
              {Object.entries(TYPE_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </Select>
          </div>
          {loading ? (
            <Spinner label="加载知识来源…" />
          ) : sources.length === 0 ? (
            <EmptyState
              title="暂无知识"
              description="新增一条 FAQ 或上传 PDF，Agent 才能回答问题。"
              action={canEdit ? <Button onClick={() => setCreateOpen(true)}>新增知识</Button> : undefined}
            />
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>标题</th>
                    <th>类型</th>
                    <th>状态</th>
                    <th>分块</th>
                    <th>更新时间</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {sources.map((source) => {
                    const chunkCount = Number(source.meta?.chunk_count ?? 0)
                    return (
                      <tr key={source.id}>
                        <td>
                          <button className="row-link link-btn" onClick={() => void openChunks(source)}>
                            {source.title}
                          </button>
                          {source.error && <div className="cell-sub danger">{source.error}</div>}
                        </td>
                        <td>
                          <Badge tone="neutral">{TYPE_LABELS[source.type] ?? source.type}</Badge>
                        </td>
                        <td>
                          <Badge tone={toneForStatus(source.status)}>
                            {STATUS_LABELS[source.status] ?? source.status}
                          </Badge>
                        </td>
                        <td>{chunkCount ? chunkCount : '—'}</td>
                        <td className="muted">{formatDate(source.updated_at, false)}</td>
                        <td className="row-actions">
                          <button className="icon-btn" title="查看分块" onClick={() => void openChunks(source)}>
                            <Icon name="search" size={16} />
                          </button>
                          {canEdit && (
                            <>
                              <button className="icon-btn" title="重新处理" onClick={() => void reprocess(source)}>
                                <Icon name="refresh" size={16} />
                              </button>
                              <button className="icon-btn danger" title="删除" onClick={() => void remove(source)}>
                                <Icon name="trash" size={16} />
                              </button>
                            </>
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
              {sources.length < total && (
                <div className="list-more">
                  <Button variant="secondary" size="sm" loading={loadingMore} onClick={() => void loadMore()}>
                    加载更多（{sources.length}/{total}）
                  </Button>
                </div>
              )}
            </div>
          )}
        </Card>
      </div>

      <Modal
        open={createOpen}
        title="新增知识"
        onClose={() => setCreateOpen(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setCreateOpen(false)}>
              取消
            </Button>
            <Button
              onClick={() => void createSource()}
              loading={saving}
              disabled={!form.title.trim() || (form.type === 'url' ? !form.uri.trim() : !form.content.trim())}
            >
              提交并处理
            </Button>
          </>
        }
      >
        <div className="form-grid">
          <Field label="类型">
            <Select value={form.type} onChange={(event) => setForm({ ...form, type: event.target.value })}>
              <option value="text">文本段落</option>
              <option value="faq">FAQ</option>
              <option value="url">网页链接</option>
            </Select>
          </Field>
          <Field label="标题">
            <Input
              value={form.title}
              onChange={(event) => setForm({ ...form, title: event.target.value })}
              placeholder="例如：退款政策"
            />
          </Field>
          {form.type === 'url' ? (
            <Field label="网页 URL" hint="仅支持 http(s)，内网地址会被拒绝" className="span-2">
              <Input
                value={form.uri}
                onChange={(event) => setForm({ ...form, uri: event.target.value })}
                placeholder="https://example.com/help/refund"
              />
            </Field>
          ) : (
            <Field label="内容" className="span-2">
              <Textarea
                rows={8}
                value={form.content}
                onChange={(event) => setForm({ ...form, content: event.target.value })}
                placeholder="粘贴准确的客服知识，建议一条只讲一个主题…"
              />
            </Field>
          )}
        </div>
      </Modal>

      <Modal
        open={Boolean(chunkSource)}
        title={chunkSource ? `分块 · ${chunkSource.title}` : '分块'}
        onClose={() => setChunkSource(null)}
        wide
      >
        {chunksLoading ? (
          <Spinner label="加载分块…" />
        ) : chunks.length === 0 ? (
          <EmptyState title="没有分块" description="该来源可能仍在处理或处理失败。" />
        ) : (
          <div className="chunk-list">
            {chunks.map((chunk, index) => (
              <div className="chunk" key={chunk.id}>
                <div className="chunk-head">
                  <Badge tone="neutral">#{index + 1}</Badge>
                  <span>{chunk.token_count} tokens</span>
                </div>
                <p>{chunk.content}</p>
              </div>
            ))}
          </div>
        )}
      </Modal>
    </>
  )
}
