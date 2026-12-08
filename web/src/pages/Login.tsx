import { useEffect, useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../auth'
import { Button, ErrorBanner, Icon } from '../components/Ui'

const DEMO_EMAIL = 'owner@acme-demo.com'
const DEMO_PASSWORD = 'Demo12345!'

export function LoginPage() {
  const { session, login } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (session) navigate('/', { replace: true })
  }, [session, navigate])

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await login(email, password)
      navigate('/', { replace: true })
    } catch (err) {
      setError(err instanceof Error ? err.message : '登录失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="login-page">
      <div className="login-art">
        <div className="brand brand-light">
          <div className="brand-mark">
            <Icon name="spark" size={22} />
          </div>
          <div>
            <strong>TicketPilot</strong>
            <span>AI 售后客服工作台</span>
          </div>
        </div>
        <div className="login-copy">
          <h1>把重复问题交给 AI，把复杂问题交给人。</h1>
          <p>
            多租户知识库、可追溯引用、只读工具即时执行，写操作 100% 人工确认。每一次回答都有据可查。
          </p>
          <ul className="login-points">
            <li>
              <span>01</span> 混合检索（BM25 + 向量 + RRF）
            </li>
            <li>
              <span>02</span> 有界 Agent 状态机与转人工兜底
            </li>
            <li>
              <span>03</span> 租户隔离、审计日志与用量统计
            </li>
          </ul>
        </div>
        <p className="login-foot">TicketPilot · v0.1 · 本地演示环境</p>
      </div>

      <div className="login-form-wrap">
        <form className="login-card" onSubmit={submit}>
          <div className="login-card-head">
            <span className="eyebrow">控制台登录</span>
            <h2>欢迎回来</h2>
            <p>使用租户管理员或客服账号进入工作台。</p>
          </div>
          <ErrorBanner message={error} />
          <label className="field">
            <span className="field-label">邮箱</span>
            <input
              className="input"
              type="email"
              autoComplete="username"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
            />
          </label>
          <label className="field">
            <span className="field-label">密码</span>
            <input
              className="input"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              required
            />
          </label>
          <Button type="submit" loading={busy} className="btn-block">
            进入控制台
          </Button>
          <button
            type="button"
            className="link-btn"
            onClick={() => {
              setEmail(DEMO_EMAIL)
              setPassword(DEMO_PASSWORD)
            }}
          >
            使用演示账号（owner@acme-demo.com）
          </button>
          <div className="login-hint">
            <strong>演示数据</strong>
            <span>3 个租户 · 7 条知识 · 50 段对话 · 待审批动作</span>
          </div>
        </form>
      </div>
    </div>
  )
}

