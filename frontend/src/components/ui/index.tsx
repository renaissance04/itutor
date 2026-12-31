import { AlertCircle, CheckCircle2, Loader2, RefreshCw } from 'lucide-react'
import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'
import type { Mastery } from '@/types/api'

export function Card({
  children,
  className,
  pad = true,
}: {
  children: ReactNode
  className?: string
  pad?: boolean
}) {
  return <div className={cn('card', pad && 'card-pad', className)}>{children}</div>
}

export function SectionTitle({
  title,
  desc,
  action,
}: {
  title: string
  desc?: string
  action?: ReactNode
}) {
  return (
    <div className="mb-4 flex items-end justify-between gap-4">
      <div>
        <h2 className="h2">{title}</h2>
        {desc && <p className="muted mt-0.5 text-[12.5px]">{desc}</p>}
      </div>
      {action}
    </div>
  )
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn('h-4 w-4 animate-spin', className)} />
}

export function PageLoader({ label = '加载中…' }: { label?: string }) {
  return (
    <div className="flex h-64 flex-col items-center justify-center gap-3 text-ink-muted">
      <Loader2 className="h-6 w-6 animate-spin text-brand-500" />
      <span className="text-[12.5px]">{label}</span>
    </div>
  )
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn('skeleton', className)} />
}

export function EmptyState({
  icon,
  title,
  desc,
  action,
}: {
  icon?: ReactNode
  title: string
  desc?: string
  action?: ReactNode
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 py-12 text-center">
      {icon && <div className="text-ink-soft">{icon}</div>}
      <p className="h3">{title}</p>
      {desc && <p className="muted max-w-sm text-[12.5px]">{desc}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  )
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 py-12 text-center">
      <AlertCircle className="h-6 w-6 text-danger" />
      <p className="text-[13px] text-ink">{message}</p>
      {onRetry && (
        <button className="btn-secondary btn-sm" onClick={onRetry}>
          <RefreshCw className="h-3.5 w-3.5" /> 重试
        </button>
      )}
    </div>
  )
}

export function Badge({
  children,
  tone = 'gray',
  className,
}: {
  children: ReactNode
  tone?: 'brand' | 'green' | 'amber' | 'red' | 'gray'
  className?: string
}) {
  return <span className={cn(`badge-${tone}`, className)}>{children}</span>
}

export function ProgressBar({
  value,
  className,
  color = '#5267E8',
  height = 6,
}: {
  value: number
  className?: string
  color?: string
  height?: number
}) {
  const v = Math.max(0, Math.min(100, value || 0))
  return (
    <div className={cn('w-full overflow-hidden rounded-full bg-slate-100', className)} style={{ height }}>
      <div
        className="h-full rounded-full transition-all duration-500"
        style={{ width: `${v}%`, backgroundColor: color }}
      />
    </div>
  )
}

export function Avatar({
  name,
  url,
  size = 32,
  className,
}: {
  name: string
  url?: string | null
  size?: number
  className?: string
}) {
  const initial = (name || '?').trim().slice(0, 1).toUpperCase()
  if (url) {
    return (
      <img
        src={url}
        alt={name}
        className={cn('rounded-full object-cover', className)}
        style={{ width: size, height: size }}
      />
    )
  }
  return (
    <div
      className={cn(
        'flex shrink-0 items-center justify-center rounded-full bg-brand-100 font-semibold text-brand-700',
        className,
      )}
      style={{ width: size, height: size, fontSize: size * 0.42 }}
    >
      {initial}
    </div>
  )
}

export function Modal({
  open,
  title,
  onClose,
  children,
  footer,
  width = 520,
}: {
  open: boolean
  title: string
  onClose: () => void
  children: ReactNode
  footer?: ReactNode
  width?: number
}) {
  if (!open) return null
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/30 p-4 animate-fade-in">
      <div
        className="w-full max-h-[88vh] overflow-y-auto rounded-card border border-slate-200 bg-white shadow-pop"
        style={{ maxWidth: width }}
      >
        <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
          <h3 className="h3">{title}</h3>
          <button className="btn-ghost btn-sm" onClick={onClose} aria-label="关闭">
            ✕
          </button>
        </div>
        <div className="px-5 py-4">{children}</div>
        {footer && (
          <div className="flex justify-end gap-2 border-t border-slate-100 px-5 py-3">{footer}</div>
        )}
      </div>
    </div>
  )
}

export function Toast({ message, tone = 'success' }: { message: string; tone?: 'success' | 'error' }) {
  return (
    <div
      className={cn(
        'fixed bottom-6 left-1/2 z-[60] flex -translate-x-1/2 items-center gap-2 rounded-btn px-4 py-2.5 text-[13px] text-white shadow-pop animate-fade-up',
        tone === 'success' ? 'bg-slate-900' : 'bg-danger',
      )}
    >
      {tone === 'success' ? (
        <CheckCircle2 className="h-4 w-4 text-emerald-400" />
      ) : (
        <AlertCircle className="h-4 w-4" />
      )}
      {message}
    </div>
  )
}

const LEVEL_TONE: Record<string, string> = {
  mastered: 'text-emerald-600',
  basic: 'text-brand-600',
  needs_review: 'text-amber-600',
  not_started: 'text-slate-400',
}

export function MasteryRing({ score, size = 84 }: { score: number; size?: number }) {
  const v = Math.max(0, Math.min(100, score || 0))
  const stroke = 7
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  const color = v >= 80 ? '#22A06B' : v >= 45 ? '#5267E8' : v > 0 ? '#D99A2B' : '#CBD5E1'
  return (
    <div className="relative inline-flex items-center justify-center" style={{ width: size, height: size }}>
      <svg width={size} height={size} className="-rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r} stroke="#EEF2F7" strokeWidth={stroke} fill="none" />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          stroke={color}
          strokeWidth={stroke}
          strokeLinecap="round"
          fill="none"
          strokeDasharray={c}
          strokeDashoffset={c - (v / 100) * c}
          style={{ transition: 'stroke-dashoffset 600ms ease' }}
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <span className="text-[18px] font-semibold leading-none text-ink">{Math.round(v)}</span>
        <span className="text-[10px] text-ink-soft">/100</span>
      </div>
    </div>
  )
}

export function DimensionBars({ mastery, compact }: { mastery?: Partial<Mastery> | null; compact?: boolean }) {
  const dims: { key: keyof Mastery; label: string }[] = [
    { key: 'concept', label: '概念理解' },
    { key: 'principle', label: '原理理解' },
    { key: 'code', label: '代码理解' },
    { key: 'application', label: '应用能力' },
    { key: 'transfer', label: '知识迁移' },
  ]
  return (
    <div className={cn('space-y-2.5', compact && 'space-y-2')}>
      {dims.map((d) => {
        const val = Number(mastery?.[d.key] ?? 0)
        return (
          <div key={d.key}>
            <div className="mb-1 flex items-center justify-between text-[12px]">
              <span className="text-ink-muted">{d.label}</span>
              <span className="font-medium text-ink">{val.toFixed(1)}<span className="text-ink-soft"> / 4</span></span>
            </div>
            <ProgressBar value={(val / 4) * 100} color={val >= 3 ? '#22A06B' : val >= 2 ? '#5267E8' : '#D99A2B'} />
          </div>
        )
      })}
    </div>
  )
}

export function StatCard({
  icon,
  label,
  value,
  hint,
}: {
  icon: ReactNode
  label: string
  value: string
  hint?: string
}) {
  return (
    <div className="card flex items-center gap-3 p-4">
      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-600">
        {icon}
      </div>
      <div className="min-w-0">
        <p className="text-[12px] text-ink-muted">{label}</p>
        <p className="truncate text-[19px] font-semibold leading-tight text-ink">{value}</p>
        {hint && <p className="subtle truncate">{hint}</p>}
      </div>
    </div>
  )
}

export { LEVEL_TONE }
