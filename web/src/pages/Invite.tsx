import { useEffect, useState, type FormEvent } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api, authApi, ApiError } from '../api'
import { useAuth } from '../auth'
import { Button, ErrorBanner, Icon } from '../components/Ui'
import type { InvitationInfo } from '../types'

export function InvitePage() {
  const { token = '' } = useParams()
  const { session, login, refreshMe } = useAuth()
  const navigate = useNavigate()
  const [info, setInfo] = useState<InvitationInfo | null>(null)
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [mode, setMode] = useState<'register' | 'login'>('register')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    authApi
      .inviteInfo(token)
      .then(setInfo)
      .catch((err) =>
        setError(err instanceof ApiError ? err.message : '邀请链接无效或已过期'),
      )
  }, [token])

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (!info) return
    setBusy(true)
    setError(null)
    try {
      if (session) {
        await authApi.acceptInvite(token)
        await refreshMe()
      } else if (mode === 'register') {
        await api.register({
          email: info.email,
          password,
          name: name.trim() || undefined,
          invite_token: token,
        })
      } else {
        await login(info.email, password)
        await authApi.acceptInvite(token)
        await refreshMe()
      }
      navigate('/', { replace: true })
    } catch (err) {
      setError(err instanceof Error ? err.message : '加入工作区失败')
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
        <h1>加入团队工作区</h1>
        <p>邀请确认后才能访问该工作区的知识库、会话与工单。</p>
      </div>
      <div className="login-panel">
        <form className="login-form" onSubmit={(event) => void submit(event)}>
          <h2>接受邀请</h2>
          {info ? (
            <>
              <p className="muted">
                {info.tenant_name} 邀请 {info.email} 以 {info.role} 角色加入。
              </p>
              {info.expired ? <ErrorBanner message="邀请已过期，请管理员重新发送。" /> : null}
              {session ? (
                <p className="muted">你已登录，确认后将加入该工作区。</p>
              ) : (
                <>
                  <div className="segmented">
                    <button
                      type="button"
                      className={mode === 'register' ? 'active' : ''}
                      onClick={() => setMode('register')}
                    >
                      新用户注册
                    </button>
                    <button
                      type="button"
                      className={mode === 'login' ? 'active' : ''}
                      onClick={() => setMode('login')}
                    >
                      已有账号
                    </button>
                  </div>
                  {mode === 'register' ? (
                    <label className="field">
                      <span>姓名</span>
                      <input
                        className="input"
                        value={name}
                        onChange={(event) => setName(event.target.value)}
                        maxLength={120}
                        placeholder="可选"
                      />
                    </label>
                  ) : null}
                  <label className="field">
                    <span>密码</span>
                    <input
                      className="input"
                      type="password"
                      value={password}
                      onChange={(event) => setPassword(event.target.value)}
                      minLength={8}
                      maxLength={128}
                      required
                    />
                  </label>
                </>
              )}
              {error ? <ErrorBanner message={error} /> : null}
              <Button type="submit" disabled={busy || info.expired}>
                {busy ? '处理中…' : '确认加入'}
              </Button>
            </>
          ) : (
            <>
              {error ? <ErrorBanner message={error} /> : <p className="muted">正在校验邀请…</p>}
              <Button type="button" onClick={() => navigate('/login')}>
                返回登录
              </Button>
            </>
          )}
        </form>
      </div>
    </div>
  )
}
