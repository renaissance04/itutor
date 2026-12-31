import { AlertTriangle, ChevronLeft, ChevronRight, Lightbulb, Target } from 'lucide-react'
import { Badge, DimensionBars, MasteryRing, ProgressBar } from '@/components/ui'
import { MASTERY_LABEL } from '@/lib/utils'
import type { Mastery } from '@/types/api'

export function StatusPanel({
  mastery,
  kpTitle,
  objective,
  misconceptions,
  suggestions,
  collapsed,
  onToggle,
}: {
  mastery: Mastery | null
  kpTitle?: string | null
  objective?: string | null
  misconceptions: string[]
  suggestions: string[]
  collapsed: boolean
  onToggle: () => void
}) {
  if (collapsed) {
    return (
      <div className="flex w-11 shrink-0 flex-col items-center border-l border-slate-200/70 bg-white py-3">
        <button className="btn-ghost btn-sm px-1.5" onClick={onToggle} title="展开学习状态面板">
          <ChevronLeft className="h-4 w-4" />
        </button>
        <div className="mt-3 [writing-mode:vertical-rl] text-[11px] tracking-widest text-ink-soft">
          学习状态
        </div>
      </div>
    )
  }

  const score = mastery?.mastery_score || 0
  const level = mastery?.mastery_level || 'not_started'

  return (
    <aside className="flex w-[280px] shrink-0 flex-col overflow-y-auto border-l border-slate-200/70 bg-white scrollbar-thin">
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <span className="h3">学习状态</span>
        <button className="btn-ghost btn-sm px-1.5" onClick={onToggle} title="折叠面板">
          <ChevronRight className="h-4 w-4" />
        </button>
      </div>

      <div className="space-y-5 px-4 py-4">
        {/* goal */}
        <section>
          <p className="mb-1.5 flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wide text-ink-soft">
            <Target className="h-3.5 w-3.5" /> 当前学习目标
          </p>
          <p className="text-[13px] font-medium leading-snug text-ink">{kpTitle || '未选择知识点'}</p>
          <p className="muted mt-1 text-[12px] leading-relaxed">{objective || '理解并能够应用当前知识点'}</p>
        </section>

        {/* mastery */}
        <section>
          <p className="mb-2 text-[11px] font-medium uppercase tracking-wide text-ink-soft">当前掌握度</p>
          <div className="flex items-center gap-3">
            <MasteryRing score={score} size={84} />
            <div className="min-w-0">
              <Badge
                tone={
                  level === 'mastered' ? 'green' : level === 'basic' ? 'brand' : level === 'needs_review' ? 'amber' : 'gray'
                }
              >
                {MASTERY_LABEL[level] || level}
              </Badge>
              <p className="muted mt-1.5 text-[11.5px] leading-snug">
                基于 {mastery?.attempt_count || 0} 次作答、{mastery?.correct_count || 0} 次正确
              </p>
              <p className="subtle mt-0.5">
                提示依赖 {Math.round((mastery?.hint_dependency || 0) * 100)}%
              </p>
            </div>
          </div>
          <div className="mt-3">
            <div className="mb-1 flex justify-between text-[11.5px] text-ink-muted">
              <span>掌握度</span>
              <span>{Math.round(score)} / 100</span>
            </div>
            <ProgressBar value={score} color={score >= 80 ? '#22A06B' : score >= 45 ? '#5267E8' : '#D99A2B'} />
          </div>
        </section>

        {/* five dimensions */}
        <section>
          <p className="mb-2 text-[11px] font-medium uppercase tracking-wide text-ink-soft">五维能力评价</p>
          <DimensionBars mastery={mastery} compact />
          <p className="subtle mt-2">0=没有理解 · 1=识别关键词 · 2=提示下解释 · 3=独立解释应用 · 4=能迁移</p>
        </section>

        {/* misconceptions */}
        <section>
          <p className="mb-1.5 flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wide text-ink-soft">
            <AlertTriangle className="h-3.5 w-3.5" /> 常见错误认知
          </p>
          {misconceptions.length === 0 ? (
            <p className="muted text-[12px]">暂未发现明显错误认知</p>
          ) : (
            <ul className="space-y-1.5">
              {misconceptions.map((m, i) => (
                <li key={i} className="rounded-btn border border-amber-200 bg-amber-50/60 px-2.5 py-2 text-[12px] leading-relaxed text-amber-800">
                  {m}
                </li>
              ))}
            </ul>
          )}
        </section>

        {/* suggestions */}
        <section>
          <p className="mb-1.5 flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wide text-ink-soft">
            <Lightbulb className="h-3.5 w-3.5" /> 学习建议
          </p>
          {suggestions.length === 0 ? (
            <p className="muted text-[12px]">开始作答后，这里会出现针对性的学习建议。</p>
          ) : (
            <ul className="space-y-1.5">
              {suggestions.map((s, i) => (
                <li key={i} className="rounded-btn bg-slate-50 px-2.5 py-2 text-[12px] leading-relaxed text-ink">
                  {s}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </aside>
  )
}
