import {
  BarChart3,
  BookOpen,
  GraduationCap,
  KeyRound,
  LayoutDashboard,
  Library,
  LogOut,
  Menu,
  MessageSquareText,
  Settings,
  Sparkles,
  X,
} from 'lucide-react'
import { useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { Avatar } from '@/components/ui'
import { cn } from '@/lib/utils'
import { useAuthStore } from '@/stores/auth'

interface NavItem {
  to: string
  label: string
  icon: React.ReactNode
}

function navFor(_role: string): { section: string; items: NavItem[] }[] {
  return [
    {
      section: '学习',
      items: [
        { to: '/', label: '学习概览', icon: <LayoutDashboard className="h-4 w-4" /> },
        { to: '/courses', label: '课程中心', icon: <BookOpen className="h-4 w-4" /> },
        { to: '/tutor', label: 'AI 学习工作台', icon: <Sparkles className="h-4 w-4" /> },
        { to: '/knowledge-base', label: '我的知识库', icon: <Library className="h-4 w-4" /> },
      ],
    },
    {
      section: '成长',
      items: [
        { to: '/reports', label: '学习报告', icon: <BarChart3 className="h-4 w-4" /> },
        { to: '/profile', label: '学习档案', icon: <GraduationCap className="h-4 w-4" /> },
        { to: '/settings/api', label: '我的 API 配置', icon: <KeyRound className="h-4 w-4" /> },
      ],
    },
  ]
}

export function AppLayout() {
  const { user, logout } = useAuthStore()
  const navigate = useNavigate()
  const [mobileOpen, setMobileOpen] = useState(false)
  if (!user) return null
  const role = user.role
  const nav = navFor(role)
  const roleLabel = role === 'admin' ? '管理员' : '个人学习者'

  const sidebar = (
    <div className="flex h-full w-[240px] flex-col border-r border-slate-200/70 bg-white">
      <div className="flex h-16 items-center gap-2 px-5">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-500 text-white">
          <Sparkles className="h-4 w-4" />
        </div>
        <div className="leading-tight">
          <p className="text-[15px] font-semibold tracking-tight text-ink">ITutor</p>
          <p className="text-[10px] text-ink-soft">AI Learning Companion</p>
        </div>
      </div>

      <nav className="flex-1 overflow-y-auto px-3 py-2 scrollbar-thin">
        {nav.map((group) => (
          <div key={group.section} className="mb-5">
            <p className="px-2 pb-1.5 text-[11px] font-medium uppercase tracking-wider text-ink-soft">
              {group.section}
            </p>
            <div className="space-y-0.5">
              {group.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  onClick={() => setMobileOpen(false)}
                  className={({ isActive }) =>
                    cn(
                      'flex items-center gap-2.5 rounded-btn px-2.5 py-2 text-[13px] font-medium transition-colors duration-150',
                      isActive
                        ? 'bg-brand-50 text-brand-700'
                        : 'text-ink-muted hover:bg-slate-50 hover:text-ink',
                    )
                  }
                >
                  {item.icon}
                  {item.label}
                </NavLink>
              ))}
            </div>
          </div>
        ))}
      </nav>

      <div className="border-t border-slate-100 p-3">
        <div className="flex items-center gap-2.5 rounded-btn px-2 py-2">
          <Avatar name={user.display_name} url={user.avatar_url} size={32} />
          <div className="min-w-0 flex-1">
            <p className="truncate text-[13px] font-medium text-ink">{user.display_name}</p>
            <p className="truncate text-[11px] text-ink-soft">
              {roleLabel}
              {user.class_name ? ` · ${user.class_name}` : ''}
            </p>
          </div>
          <button
            className="btn-ghost btn-sm px-1.5"
            title="退出登录"
            onClick={() => {
              logout()
              navigate('/login')
            }}
          >
            <LogOut className="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>
  )

  return (
    <div className="flex h-screen overflow-hidden">
      <aside className="hidden shrink-0 md:block">{sidebar}</aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex md:hidden">
          <div className="absolute inset-0 bg-slate-900/30" onClick={() => setMobileOpen(false)} />
          <div className="relative h-full">{sidebar}</div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center justify-between border-b border-slate-200/70 bg-white/80 px-4 backdrop-blur md:hidden">
          <button className="btn-ghost btn-sm" onClick={() => setMobileOpen(true)}>
            <Menu className="h-5 w-5" />
          </button>
          <span className="font-semibold text-ink">ITutor</span>
          <button className="btn-ghost btn-sm" onClick={() => navigate('/profile')}>
            <Settings className="h-4 w-4" />
          </button>
        </header>

        <main className="flex-1 overflow-y-auto">
          <div className="mx-auto w-full max-w-[1440px] px-4 py-6 md:px-8">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  )
}

export function TopBar({
  title,
  right,
}: {
  title: string
  right?: React.ReactNode
}) {
  const { user } = useAuthStore()
  return (
    <div className="mb-5 flex items-center justify-between gap-3">
      <h1 className="h1">{title}</h1>
      <div className="flex items-center gap-3">
        {right}
        {user && <Avatar name={user.display_name} url={user.avatar_url} size={32} />}
      </div>
    </div>
  )
}
