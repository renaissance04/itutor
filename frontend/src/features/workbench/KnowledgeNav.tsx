import { Check, ChevronDown, ChevronRight, Layers } from 'lucide-react'
import { useState } from 'react'
import { cn, MASTERY_LABEL } from '@/lib/utils'
import type { CourseDetail, Mastery } from '@/types/api'

const DOT_COLOR: Record<string, string> = {
  mastered: 'bg-emerald-500',
  basic: 'bg-brand-500',
  needs_review: 'bg-amber-500',
  not_started: 'bg-slate-300',
}

export function KnowledgeNav({
  course,
  masteryMap,
  currentKpId,
  onSelect,
  disabled,
}: {
  course: CourseDetail | null
  masteryMap: Map<string, Mastery>
  currentKpId: string | null
  onSelect: (kpId: string, kpTitle: string) => void
  disabled?: boolean
}) {
  const [open, setOpen] = useState<Record<string, boolean>>({})
  if (!course) {
    return (
      <aside className="hidden w-[240px] shrink-0 flex-col border-r border-slate-200/70 bg-white lg:flex">
        <div className="px-4 py-3">
          <span className="h3">知识导航</span>
        </div>
        <p className="muted px-4 text-[12px]">请选择一门课程</p>
      </aside>
    )
  }

  return (
    <aside className="hidden w-[240px] shrink-0 flex-col overflow-y-auto border-r border-slate-200/70 bg-white scrollbar-thin lg:flex">
      <div className="border-b border-slate-100 px-4 py-3">
        <p className="subtle">当前课程</p>
        <p className="mt-0.5 truncate text-[13px] font-semibold text-ink">{course.title}</p>
      </div>

      <div className="flex-1 px-2 py-3">
        {course.chapters.map((ch) => {
          const isOpen = open[ch.id] ?? true
          return (
            <div key={ch.id} className="mb-2">
              <button
                className="flex w-full items-center gap-1.5 rounded-btn px-2 py-1.5 text-left hover:bg-slate-50"
                onClick={() => setOpen((s) => ({ ...s, [ch.id]: !isOpen }))}
              >
                {isOpen ? <ChevronDown className="h-3.5 w-3.5 text-ink-soft" /> : <ChevronRight className="h-3.5 w-3.5 text-ink-soft" />}
                <Layers className="h-3.5 w-3.5 text-ink-soft" />
                <span className="truncate text-[12px] font-medium text-ink-muted">{ch.title}</span>
              </button>
              {isOpen && (
                <div className="mt-0.5 space-y-0.5 pl-3">
                  {ch.knowledge_points.map((kp) => {
                    const m = masteryMap.get(kp.id)
                    const level = m?.mastery_level || 'not_started'
                    const active = kp.id === currentKpId
                    return (
                      <button
                        key={kp.id}
                        disabled={disabled}
                        onClick={() => onSelect(kp.id, kp.title)}
                        title={`${kp.title} · ${MASTERY_LABEL[level]}`}
                        className={cn(
                          'flex w-full items-center gap-2 rounded-btn px-2 py-1.5 text-left text-[12.5px] transition-colors',
                          active ? 'bg-brand-50 font-medium text-brand-700' : 'text-ink-muted hover:bg-slate-50 hover:text-ink',
                          disabled && 'opacity-60',
                        )}
                      >
                        <span className={cn('flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-full', DOT_COLOR[level])}>
                          {level === 'mastered' && <Check className="h-2.5 w-2.5 text-white" />}
                        </span>
                        <span className="truncate">{kp.title}</span>
                        {m && m.mastery_score > 0 && (
                          <span className="ml-auto shrink-0 text-[10.5px] text-ink-soft">{Math.round(m.mastery_score)}</span>
                        )}
                      </button>
                    )
                  })}
                </div>
              )}
            </div>
          )
        })}
      </div>

      <div className="border-t border-slate-100 px-4 py-3">
        <p className="subtle mb-1.5">状态图例</p>
        <div className="grid grid-cols-2 gap-1.5 text-[11px] text-ink-muted">
          {([
            ['mastered', '已掌握'],
            ['basic', '正在学习'],
            ['needs_review', '待复习'],
            ['not_started', '未开始'],
          ] as const).map(([k, label]) => (
            <span key={k} className="inline-flex items-center gap-1.5">
              <span className={cn('h-2 w-2 rounded-full', DOT_COLOR[k])} /> {label}
            </span>
          ))}
        </div>
      </div>
    </aside>
  )
}
