import { ArrowRight, BookOpen, Lightbulb, Sparkles, Target } from 'lucide-react'
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { Link, useNavigate } from 'react-router-dom'
import { z } from 'zod'
import { zodResolver } from '@hookform/resolvers/zod'
import { errorMessage } from '@/services/api'
import { authService } from '@/services/learning'
import { useAuthStore } from '@/stores/auth'

const loginSchema = z.object({
  identifier: z.string().min(3, '请输入用户名或邮箱'),
  password: z.string().min(1, '请输入密码'),
})
type LoginForm = z.infer<typeof loginSchema>

const registerSchema = z
  .object({
    username: z.string().min(3, '用户名至少 3 个字符').max(32),
    email: z.string().email('邮箱格式不正确'),
    password: z.string().min(6, '密码至少 6 位'),
    confirm: z.string(),
    display_name: z.string().min(1, '请输入昵称'),
  })
  .refine((v) => v.password === v.confirm, { message: '两次密码不一致', path: ['confirm'] })
type RegisterForm = z.infer<typeof registerSchema>

export default function Login() {
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const navigate = useNavigate()
  const setAuth = useAuthStore((s) => s.setAuth)

  const loginForm = useForm<LoginForm>({ resolver: zodResolver(loginSchema) })
  const registerForm = useForm<RegisterForm>({
    resolver: zodResolver(registerSchema),
    defaultValues: {},
  })

  const afterAuth = (token: string, user: any) => {
    setAuth(token, user)
    navigate('/', { replace: true })
  }

  const onLogin = loginForm.handleSubmit(async (values) => {
    setSubmitting(true)
    setError(null)
    try {
      const res = await authService.login(values.identifier, values.password)
      afterAuth(res.access_token, res.user)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setSubmitting(false)
    }
  })

  const onRegister = registerForm.handleSubmit(async (values) => {
    setSubmitting(true)
    setError(null)
    try {
      const res = await authService.register({
        username: values.username,
        email: values.email,
        password: values.password,
        display_name: values.display_name,
      })
      afterAuth(res.access_token, res.user)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setSubmitting(false)
    }
  })

  const forgot = async () => {
    const identifier = loginForm.getValues('identifier')
    if (!identifier) {
      setError('请先填写用户名或邮箱')
      return
    }
    try {
      const res = await authService.forgotPassword(identifier)
      setNotice((res as any)?.detail || '重置说明已发送')
      setError(null)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  return (
    <div className="flex min-h-screen bg-surface">
      {/* left brand panel */}
      <div className="relative hidden w-[46%] flex-col justify-between overflow-hidden bg-[#172033] p-12 text-white lg:flex">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-brand-500">
            <Sparkles className="h-4.5 w-4.5" />
          </div>
          <span className="text-[18px] font-semibold tracking-tight">ITutor</span>
        </div>

        <div className="relative z-10">
          <h1 className="text-[38px] font-semibold leading-[1.18] tracking-tight">
            不是给你答案，
            <br />
            而是陪你想明白。
          </h1>
          <p className="mt-5 max-w-md text-[14.5px] leading-relaxed text-slate-300">
            基于苏格拉底式教学法的 AI 学习伙伴，通过多轮对话理解你的思路、诊断错误认知，
            并根据你的真实学习过程持续评价与调整教学策略。
          </p>
          <div className="mt-10 grid max-w-md grid-cols-3 gap-4">
            {[
              { icon: Lightbulb, label: '启发式提问' },
              { icon: Target, label: '五维能力评价' },
              { icon: BookOpen, label: '学习过程档案' },
            ].map(({ icon: Icon, label }) => (
              <div key={label} className="rounded-card border border-white/10 bg-white/5 p-3.5">
                <Icon className="mb-2 h-4.5 w-4.5 text-brand-300" />
                <p className="text-[12.5px] text-slate-200">{label}</p>
              </div>
            ))}
          </div>
        </div>

        <p className="text-[12px] text-slate-500">AI-Powered Learning Companion · ITutor 2.0</p>

        <div className="pointer-events-none absolute -right-24 -top-24 h-80 w-80 rounded-full bg-brand-500/20 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-32 -left-20 h-80 w-80 rounded-full bg-brand-400/10 blur-3xl" />
      </div>

      {/* right form */}
      <div className="flex flex-1 items-center justify-center px-5 py-10">
        <div className="w-full max-w-[400px]">
          <div className="mb-8 lg:hidden">
            <div className="mb-2 flex items-center gap-2">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-500 text-white">
                <Sparkles className="h-4 w-4" />
              </div>
              <span className="text-[16px] font-semibold">ITutor</span>
            </div>
          </div>

          <h2 className="text-[22px] font-semibold tracking-tight">
            {mode === 'login' ? '欢迎回来' : '创建账号'}
          </h2>
          <p className="muted mt-1 text-[13px]">
            {mode === 'login' ? '登录后继续你的学习旅程' : '注册后即可开始 AI 互动学习'}
          </p>

          {error && (
            <div className="mt-4 rounded-btn border border-red-200 bg-red-50 px-3 py-2 text-[12.5px] text-red-600">
              {error}
            </div>
          )}
          {notice && (
            <div className="mt-4 rounded-btn border border-emerald-200 bg-emerald-50 px-3 py-2 text-[12.5px] text-emerald-700">
              {notice}
            </div>
          )}

          {mode === 'login' ? (
            <form onSubmit={onLogin} className="mt-6 space-y-4">
              <div>
                <label className="label">用户名或邮箱</label>
                <input
                  className="input"
                  placeholder="例如 student1"
                  autoComplete="username"
                  {...loginForm.register('identifier')}
                />
                {loginForm.formState.errors.identifier && (
                  <p className="mt-1 text-[11.5px] text-danger">{loginForm.formState.errors.identifier.message}</p>
                )}
              </div>
              <div>
                <label className="label">密码</label>
                <input
                  className="input"
                  type="password"
                  placeholder="请输入密码"
                  autoComplete="current-password"
                  {...loginForm.register('password')}
                />
                {loginForm.formState.errors.password && (
                  <p className="mt-1 text-[11.5px] text-danger">{loginForm.formState.errors.password.message}</p>
                )}
              </div>
              <div className="flex justify-end">
                <button type="button" className="text-[12px] text-brand-600 hover:underline" onClick={forgot}>
                  忘记密码？
                </button>
              </div>
              <button type="submit" className="btn-primary w-full py-2.5" disabled={submitting}>
                {submitting ? '登录中…' : '登录'}
                {!submitting && <ArrowRight className="h-4 w-4" />}
              </button>
            </form>
          ) : (
            <form onSubmit={onRegister} className="mt-6 space-y-3.5">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="label">用户名</label>
                  <input className="input" placeholder="用于登录" {...registerForm.register('username')} />
                  {registerForm.formState.errors.username && (
                    <p className="mt-1 text-[11.5px] text-danger">{registerForm.formState.errors.username.message}</p>
                  )}
                </div>
                <div>
                  <label className="label">昵称</label>
                  <input className="input" placeholder="显示名称" {...registerForm.register('display_name')} />
                  {registerForm.formState.errors.display_name && (
                    <p className="mt-1 text-[11.5px] text-danger">{registerForm.formState.errors.display_name.message}</p>
                  )}
                </div>
              </div>
              <div>
                <label className="label">邮箱</label>
                <input className="input" placeholder="name@example.com" {...registerForm.register('email')} />
                {registerForm.formState.errors.email && (
                  <p className="mt-1 text-[11.5px] text-danger">{registerForm.formState.errors.email.message}</p>
                )}
              </div>
              <div>
                <label className="label">密码</label>
                <input className="input" type="password" {...registerForm.register('password')} />
                {registerForm.formState.errors.password && (
                  <p className="mt-1 text-[11.5px] text-danger">{registerForm.formState.errors.password.message}</p>
                )}
              </div>
              <div>
                <label className="label">确认密码</label>
                <input className="input" type="password" {...registerForm.register('confirm')} />
                {registerForm.formState.errors.confirm && (
                  <p className="mt-1 text-[11.5px] text-danger">{registerForm.formState.errors.confirm.message}</p>
                )}
              </div>
              <button type="submit" className="btn-primary w-full py-2.5" disabled={submitting}>
                {submitting ? '注册中…' : '注册并开始学习'}
              </button>
            </form>
          )}

          <div className="mt-5 text-center text-[12.5px] text-ink-muted">
            {mode === 'login' ? (
              <>
                还没有账号？{' '}
                <button
                  className="font-medium text-brand-600 hover:underline"
                  onClick={() => {
                    setMode('register')
                    setError(null)
                  }}
                >
                  立即注册
                </button>
              </>
            ) : (
              <>
                已有账号？{' '}
                <button
                  className="font-medium text-brand-600 hover:underline"
                  onClick={() => {
                    setMode('login')
                    setError(null)
                  }}
                >
                  返回登录
                </button>
              </>
            )}
          </div>

          {mode === 'login' && (
            <div className="mt-8 rounded-card border border-slate-200 bg-white/60 p-3.5">
              <p className="text-[11.5px] font-medium text-ink-muted">演示账号（密码为用户名 + 123）</p>
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {['student1', 'admin'].map((u) => (
                  <button
                    key={u}
                    className="badge-brand cursor-pointer hover:bg-brand-100"
                    onClick={() => {
                      loginForm.setValue('identifier', u)
                      loginForm.setValue('password', `${u}123`)
                    }}
                  >
                    {u}
                  </button>
                ))}
              </div>
            </div>
          )}

          <p className="mt-8 text-center text-[11px] text-ink-soft">
            登录即表示你同意 ITutor 的学习数据使用说明
          </p>
          <Link to="/" className="mt-2 block text-center text-[11.5px] text-brand-600 hover:underline">
            进入学习门户
          </Link>
        </div>
      </div>
    </div>
  )
}
