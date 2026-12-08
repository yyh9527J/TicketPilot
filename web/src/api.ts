import type {
  AuthResponse,
  InvitationInfo,
  InviteResponse,
  Me,
  MemberOut,
  Role,
  TenantSummary,
  TokenPair,
} from './types'

const API = '/api/v1'

/** The access token lives in memory only. Page reloads recover it from the
 * httpOnly refresh cookie via `bootstrap()`, so XSS cannot steal a long-lived
 * token from localStorage and logout/rotation revokes the cookie server-side. */
let accessToken: string | null = null

export interface Session {
  tenant: TenantSummary
  user: { id: string; email: string; name: string }
}

export class ApiError extends Error {
  status: number
  code: string
  details?: unknown

  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

export function sessionFromMe(me: Me): Session {
  const tenant = me.memberships.find((m) => m.id === me.tenant_id) ?? {
    id: me.tenant_id,
    name: me.tenant_name,
    slug: '',
    plan: 'free',
    role: me.role,
  }
  return { tenant, user: me.user }
}

async function parseError(response: Response): Promise<ApiError> {
  let body: any = null
  try {
    body = await response.json()
  } catch {
    /* ignore non JSON error bodies */
  }
  const error = body?.error ?? body
  const message =
    error?.message ??
    (typeof body?.detail === 'string' ? body.detail : null) ??
    `请求失败 (${response.status})`
  const code = error?.code ?? `http_${response.status}`
  return new ApiError(response.status, code, message, error?.details)
}

let refreshPromise: Promise<string> | null = null

async function refreshAccess(): Promise<string> {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      const response = await fetch(`${API}/auth/refresh`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      })
      if (!response.ok) {
        accessToken = null
        throw new ApiError(401, 'session_expired', '登录已过期，请重新登录')
      }
      const tokens = (await response.json()) as TokenPair
      accessToken = tokens.access_token
      return accessToken
    })().finally(() => {
      refreshPromise = null
    })
  }
  return refreshPromise
}

interface RequestOptions {
  method?: string
  body?: unknown
  retryAuth?: boolean
  auth?: boolean
  signal?: AbortSignal
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, retryAuth = true, auth = true, signal } = options
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (auth && accessToken) headers.Authorization = `Bearer ${accessToken}`

  const response = await fetch(`${API}${path}`, {
    method,
    headers,
    credentials: 'include',
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  })

  if (auth && response.status === 401 && retryAuth) {
    try {
      await refreshAccess()
    } catch {
      /* fall through to the error below */
    }
    return request<T>(path, { ...options, retryAuth: false })
  }

  if (!response.ok) throw await parseError(response)
  if (response.status === 204) return undefined as T
  const text = await response.text()
  return (text ? JSON.parse(text) : undefined) as T
}

async function upload<T>(path: string, form: FormData): Promise<T> {
  const send = () =>
    fetch(`${API}${path}`, {
      method: 'POST',
      headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
      credentials: 'include',
      body: form,
    })
  let response = await send()
  if (response.status === 401) {
    await refreshAccess()
    response = await send()
  }
  if (!response.ok) throw await parseError(response)
  return (await response.json()) as T
}

export const api = {
  async bootstrap(): Promise<Session> {
    await refreshAccess()
    return sessionFromMe(await request<Me>('/auth/me'))
  },

  async login(email: string, password: string): Promise<AuthResponse> {
    const auth = await request<AuthResponse>('/auth/login', {
      method: 'POST',
      body: { email, password },
      auth: false,
    })
    accessToken = auth.tokens.access_token
    return auth
  },

  async register(payload: {
    tenant_name?: string
    name?: string
    email: string
    password: string
    invite_token?: string
  }): Promise<AuthResponse> {
    const auth = await request<AuthResponse>('/auth/register', {
      method: 'POST',
      body: payload,
      auth: false,
    })
    accessToken = auth.tokens.access_token
    return auth
  },

  async me(): Promise<Me> {
    return request<Me>('/auth/me')
  },

  async switchTenant(tenantId: string): Promise<TokenPair> {
    const tokens = await request<TokenPair>('/auth/switch-tenant', {
      method: 'POST',
      body: { tenant_id: tenantId },
    })
    accessToken = tokens.access_token
    return tokens
  },

  async logout(): Promise<void> {
    try {
      await request<void>('/auth/logout', {
        method: 'POST',
        body: {},
        retryAuth: false,
      })
    } finally {
      accessToken = null
    }
  },

  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) => request<T>(path, { method: 'POST', body }),
  patch: <T>(path: string, body?: unknown) => request<T>(path, { method: 'PATCH', body }),
  del: <T>(path: string) => request<T>(path, { method: 'DELETE' }),
  upload,
}

export const authApi = {
  members: () => request<MemberOut[]>('/auth/members'),
  invite: (email: string, role: Role) =>
    request<InviteResponse>('/auth/invite', { method: 'POST', body: { email, role } }),
  inviteInfo: (token: string) =>
    request<InvitationInfo>(`/auth/invitations/${encodeURIComponent(token)}`, { auth: false }),
  acceptInvite: (token: string) =>
    request<MemberOut>(`/auth/invitations/${encodeURIComponent(token)}/accept`, {
      method: 'POST',
    }),
  updateMember: (userId: string, role: Role) =>
    request<MemberOut>(`/auth/members/${userId}`, { method: 'PATCH', body: { role } }),
}

export type { Role }
