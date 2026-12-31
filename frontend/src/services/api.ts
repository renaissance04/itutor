import { useAuthStore } from '@/stores/auth'

const API_BASE = '/api'

export class ApiError extends Error {
  status: number
  code?: string
  errors?: unknown
  constructor(message: string, status: number, code?: string, errors?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.errors = errors
  }
}

async function parse(res: Response) {
  const text = await res.text()
  if (!text) return null
  try {
    return JSON.parse(text)
  } catch {
    return text
  }
}

export async function request<T>(
  path: string,
  options: RequestInit & { auth?: boolean } = {},
): Promise<T> {
  const { auth = true, headers, ...rest } = options
  const token = useAuthStore.getState().token
  const isFormData = typeof FormData !== 'undefined' && rest.body instanceof FormData
  const finalHeaders: Record<string, string> = {
    ...(isFormData ? {} : { 'Content-Type': 'application/json' }),
    ...(headers as Record<string, string>),
  }
  if (auth && token) finalHeaders.Authorization = `Bearer ${token}`

  let res: Response
  try {
    res = await fetch(`${API_BASE}${path}`, { ...rest, headers: finalHeaders })
  } catch (e) {
    throw new ApiError('无法连接到服务器，请确认后端服务已启动', 0, 'network_error')
  }

  if (res.status === 401 && auth) {
    useAuthStore.getState().logout()
    if (!location.pathname.startsWith('/login')) {
      location.href = '/login'
    }
  }

  const data = await parse(res)
  if (!res.ok) {
    const message =
      (data && typeof data === 'object' && (data.detail || data.message)) ||
      `请求失败（${res.status}）`
    throw new ApiError(message, res.status, data?.code, data?.errors)
  }
  return data as T
}

export const api = {
  get: <T>(path: string) => request<T>(path, { method: 'GET' }),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) }),
  patch: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: 'PATCH', body: body === undefined ? undefined : JSON.stringify(body) }),
  put: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: 'PUT', body: body === undefined ? undefined : JSON.stringify(body) }),
  delete: <T>(path: string) => request<T>(path, { method: 'DELETE' }),
  upload: <T>(path: string, form: FormData) => request<T>(path, { method: 'POST', body: form }),
}

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) return e.message
  if (e instanceof Error) return e.message
  return '发生未知错误'
}
