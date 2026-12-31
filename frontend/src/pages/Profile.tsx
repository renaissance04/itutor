import { useQuery } from '@tanstack/react-query'
import { Activity, Clock, GraduationCap, Target, TrendingUp } from 'lucide-react'
import { useMemo, useState } from 'react'
import { PageHeader } from '@/components/PageHeader'
import { Badge, ErrorState, PageLoader, ProgressBar, SectionTitle, StatCard } from '@/components/ui'
import {
  DIMENSION_LABEL,
  DIMENSIONS,
  MASTERY_LABEL,
  formatDate,
  formatDuration,
} from '@/lib/utils'
import { errorMessage } from '@/services/api'
import { courseService, learningService } from '@/services/learning'

export default function Profile() {
  const [courseId, setCourseId] = useState<string>('')
  const [days, setDays] = useState<number>(90)

  const { data: courses } = useQuery({ queryKey: ['courses'], queryFn: () => courseService.list() })
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['profile', courseId, days],
    queryFn: () => learningService.profile({ course_id: courseId || undefined, days }),
  })

  // activity heatmap: fill every day in range
  const heat = useMemo(() => {
    const map = new Map<string, number>()
    data?.activity.forEach((a) => map.set(a.date, a.minutes))
    const out: { date: string; minutes: number }[] = []
    const end = new Date()
    end.setHours(0, 0, 0, 0)
    for (let i = days - 1; i >= 0; i--) {
      const d = new Date(end)
      d.setDate(end.getDate() - i)
      const iso = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
      out.push({ date: iso, minutes: map.get(iso) || 0 })
    }
    return out
  }, [data, days])

  if (isLoading) return <PageLoader />
  if (isError || !data) return <ErrorState message={errorMessage(error)} onRetry={() => refetch()} />

  const kpTitleMap = new Map<string, string>()
  courses?.forEach((c) => c.chapters.forEach((ch) => ch.knowledge_points.forEach((kp) => kpTitleMap.set(kp.id, kp.title))))

  const avgMastery = data.mastery.length
    ? Math.round(data.mastery.reduce((s, m) => s + m.mastery_score, 0) / data.mastery.length)
    : 0
  const taskRate = data.total_tasks ? Math.round((data.completed_tasks / data.total_tasks) * 100) : 0

  return (
    <div className="space-y-6">
      <PageHeader
        title="个人学习档案"
        desc="长期学习数据、知识点掌握趋势与错误认知变化"
        action={
          <div className="flex items-center gap-2">
            <select className="input w-48 py-1.5 text-[12.5px]" value={courseId} onChange={(e) => setCourseId(e.target.value)}>
              <option value="">全部课程</option>
              {courses?.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.title}
                </option>
              ))}
            </select>
            <select className="input w-28 py-1.5 text-[12.5px]" value={days} onChange={(e) => setDays(Number(e.target.value))}>
              <option value={7}>近 7 天</option>
              <option value={30}>近 30 天</option>
              <option value={90}>近 90 天</option>
              <option value={365}>近一年</option>
            </select>
          </div>
        }
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard icon={<Clock className="h-5 w-5" />} label="学习总时长" value={formatDuration(data.total_learning_seconds)} hint={`${data.session_count} 次学习`} />
        <StatCard icon={<GraduationCap className="h-5 w-5" />} label="累计答题" value={`${data.question_count} 题`} hint={`正确率 ${Math.round(data.correct_rate * 100)}%`} />
        <StatCard icon={<Target className="h-5 w-5" />} label="平均掌握度" value={`${avgMastery} / 100`} hint={`${data.mastery.length} 个已评估知识点`} />
        <StatCard icon={<TrendingUp className="h-5 w-5" />} label="学习目标完成" value={`${data.completed_tasks} / ${data.total_tasks}`} hint={`完成率 ${taskRate}%`} />
      </div>

      {/* activity */}
      <div className="card card-pad">
        <SectionTitle
          title="学习活跃度"
          desc={`近 ${days} 天每日学习分钟数，颜色越深表示学习时间越长`}
          action={
            <span className="muted flex items-center gap-1 text-[12px]">
              <Activity className="h-3.5 w-3.5" /> 活跃度
            </span>
          }
        />
        <div className="flex flex-wrap gap-[5px]">
          {heat.map((h) => {
            const level = h.minutes === 0 ? 0 : h.minutes < 10 ? 1 : h.minutes < 25 ? 2 : h.minutes < 50 ? 3 : 4
            const colors = ['bg-slate-100', 'bg-brand-100', 'bg-brand-200', 'bg-brand-400', 'bg-brand-600']
            return (
              <div
                key={h.date}
                className={`h-[14px] w-[14px] rounded-[3px] ${colors[level]}`}
                title={`${h.date} · ${h.minutes} 分钟`}
              />
            )
          })}
        </div>
        <div className="mt-3 flex items-center gap-1.5 text-[11px] text-ink-soft">
          少
          {['bg-slate-100', 'bg-brand-100', 'bg-brand-200', 'bg-brand-400', 'bg-brand-600'].map((c) => (
            <span key={c} className={`h-[10px] w-[10px] rounded-[2px] ${c}`} />
          ))}
          多
        </div>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        {/* mastery list */}
        <div className="card card-pad">
          <SectionTitle title="知识点掌握情况" desc="每个知识点的当前掌握度与五维评级" />
          {data.mastery.length === 0 ? (
            <p className="muted text-[12.5px]">还没有学习过的知识点</p>
          ) : (
            <div className="space-y-3">
              {data.mastery.map((m) => (
                <div key={m.knowledge_point_id} className="rounded-card border border-slate-100 px-3.5 py-3">
                  <div className="flex items-center justify-between gap-2">
                    <p className="truncate text-[13px] font-medium text-ink">
                      {kpTitleMap.get(m.knowledge_point_id) || m.knowledge_point_title || '知识点'}
                    </p>
                    <Badge
                      tone={
                        m.mastery_level === 'mastered'
                          ? 'green'
                          : m.mastery_level === 'basic'
                            ? 'brand'
                            : m.mastery_level === 'needs_review'
                              ? 'amber'
                              : 'gray'
                      }
                    >
                      {MASTERY_LABEL[m.mastery_level] || m.mastery_level}
                    </Badge>
                  </div>
                  <div className="mt-2 flex items-center gap-2">
                    <ProgressBar
                      value={m.mastery_score}
                      className="flex-1"
                      color={m.mastery_score >= 80 ? '#22A06B' : m.mastery_score >= 45 ? '#5267E8' : '#D99A2B'}
                    />
                    <span className="w-10 text-right text-[12px] font-medium">{Math.round(m.mastery_score)}</span>
                  </div>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {DIMENSIONS.map((d) => (
                      <span key={d} className="rounded-full bg-slate-50 px-2 py-0.5 text-[11px] text-ink-muted">
                        {DIMENSION_LABEL[d]} {(m as any)[d]?.toFixed(1) ?? '0.0'}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* misconceptions + reports */}
        <div className="space-y-5">
          <div className="card card-pad">
            <SectionTitle title="错误认知变化" desc="学习过程中系统识别出的错误认知" />
            {data.misconceptions.length === 0 ? (
              <p className="muted text-[12.5px]">暂未识别到错误认知</p>
            ) : (
              <ul className="space-y-2">
                {data.misconceptions.map((m, i) => (
                  <li key={i} className="flex items-start gap-2 rounded-btn border border-amber-200 bg-amber-50/50 px-3 py-2">
                    <span className="mt-0.5 h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500" />
                    <div className="min-w-0">
                      <p className="text-[12.5px] leading-relaxed text-amber-800">{m.misconception}</p>
                      <p className="subtle mt-0.5">{formatDate(m.created_at)}</p>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="card card-pad">
            <SectionTitle title="学习目标完成情况" desc={`已完成 ${data.completed_tasks} / ${data.total_tasks} 个学习任务`} />
            <ProgressBar value={taskRate} height={8} />
            <p className="subtle mt-2">
              学习目标完成率 {taskRate}%，学习任务由教师布置或你在学习过程中自主创建。
            </p>
          </div>
        </div>
      </div>
    </div>
  )
}
