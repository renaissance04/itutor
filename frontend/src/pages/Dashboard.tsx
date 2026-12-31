import { useQuery } from '@tanstack/react-query'
import {
  ArrowRight,
  Bell,
  BookOpen,
  Calendar,
  Clock,
  Flame,
  Lightbulb,
  ListChecks,
  Search,
  Sparkles,
  Target,
  TrendingUp,
} from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { DistributionChart } from '@/components/charts/DistributionChart'
import { TrendChart } from '@/components/charts/TrendChart'
import {
  Avatar,
  Badge,
  EmptyState,
  ErrorState,
  PageLoader,
  ProgressBar,
  SectionTitle,
  StatCard,
} from '@/components/ui'
import { formatDuration, formatShortDuration, greeting, relativeTime, todayLabel } from '@/lib/utils'
import { errorMessage } from '@/services/api'
import { learningService } from '@/services/learning'
import { useAuthStore } from '@/stores/auth'

const KIND_TONE: Record<string, string> = {
  review: 'badge-amber',
  misconception: 'badge-red',
  transfer: 'badge-brand',
  continue: 'badge-gray',
}

export default function Dashboard() {
  const user = useAuthStore((s) => s.user)
  const navigate = useNavigate()
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['dashboard'],
    queryFn: () => learningService.dashboard(),
  })

  if (isLoading) return <PageLoader />
  if (isError || !data) return <ErrorState message={errorMessage(error)} onRetry={() => refetch()} />

  const totalMinutes = Math.round(data.total_learning_seconds / 60)
  const bellCount = data.recent_reports.length

  return (
    <div className="space-y-6">
      {/* top bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="h1">
            {greeting()}，{data.user.display_name}
          </h1>
          <p className="muted mt-1 flex items-center gap-1.5 text-[12.5px]">
            <Calendar className="h-3.5 w-3.5" /> {todayLabel()}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="relative hidden items-center md:flex">
            <Search className="pointer-events-none absolute left-2.5 h-4 w-4 text-ink-soft" />
            <input
              className="input w-56 pl-8"
              placeholder="搜索课程、知识点…"
              onKeyDown={(e) => {
                if (e.key === 'Enter') navigate('/courses')
              }}
            />
          </div>
          <button className="btn-secondary btn-sm relative" onClick={() => navigate('/reports')} title="学习报告">
            <Bell className="h-4 w-4" />
            {bellCount > 0 && (
              <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-brand-500 px-1 text-[10px] font-medium text-white">
                {bellCount}
              </span>
            )}
          </button>
          <Avatar name={data.user.display_name} url={data.user.avatar_url} size={34} />
        </div>
      </div>

      {/* KPI row */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard
          icon={<Clock className="h-5 w-5" />}
          label="累计学习时间"
          value={formatDuration(data.total_learning_seconds)}
          hint={totalMinutes > 0 ? `约 ${totalMinutes} 分钟` : '还没有学习记录'}
        />
        <StatCard
          icon={<ListChecks className="h-5 w-5" />}
          label="已完成学习任务"
          value={`${data.completed_tasks} 个`}
          hint="来自教师布置与自主任务"
        />
        <StatCard
          icon={<Flame className="h-5 w-5" />}
          label="当前学习连续天数"
          value={`${data.current_streak_days} 天`}
          hint="保持每日学习节奏"
        />
        <StatCard
          icon={<Target className="h-5 w-5" />}
          label="已掌握知识点"
          value={`${data.mastered_points} / ${data.total_points}`}
          hint={`已掌握 ${data.mastered_points} 个，共 ${data.total_points} 个`}
        />
      </div>

      {/* continue + suggestions */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <SectionTitle
            title="继续学习"
            desc="从上次停下的地方继续，或开始新的知识点"
            action={
              <Link to="/tutor" className="btn-secondary btn-sm">
                打开 AI 工作台 <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            }
          />
          {data.continue_learning.length === 0 ? (
            <div className="card">
              <EmptyState
                icon={<BookOpen className="h-6 w-6" />}
                title="还没有进行中的学习"
                desc="去课程中心挑选一个知识点，开始与 AI 教师对话式学习。"
                action={
                  <Link to="/courses" className="btn-primary btn-sm">
                    浏览课程
                  </Link>
                }
              />
            </div>
          ) : (
            <div className="space-y-3">
              {data.continue_learning.map((item: any) => (
                <div key={item.session_id || item.task_id || item.knowledge_point_id} className="card flex items-center gap-4 p-4">
                  <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-600">
                    <BookOpen className="h-5 w-5" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <p className="truncate text-[13.5px] font-medium text-ink">
                        {item.knowledge_point || item.course}
                      </p>
                      <Badge tone="gray">{item.course}</Badge>
                    </div>
                    <p className="muted mt-0.5 truncate text-[12px]">
                      {item.goal || '继续本次学习，完成当前知识点'}
                    </p>
                    <div className="mt-2 flex items-center gap-2">
                      <ProgressBar value={item.progress || 0} className="w-44" />
                      <span className="subtle">{Math.round(item.progress || 0)}%</span>
                    </div>
                  </div>
                  <Link
                    to={
                      item.session_id
                        ? `/tutor?session=${item.session_id}`
                        : `/tutor?course=${item.course_id}&kp=${item.knowledge_point_id || ''}`
                    }
                    className="btn-primary btn-sm shrink-0"
                  >
                    继续学习
                  </Link>
                </div>
              ))}
            </div>
          )}
        </div>

        <div>
          <SectionTitle title="AI 学习建议" desc="根据你的学习过程数据生成" />
          <div className="space-y-3">
            {data.suggestions.length === 0 ? (
              <div className="card">
                <EmptyState icon={<Lightbulb className="h-6 w-6" />} title="暂无建议" desc="完成一次学习后，这里会出现个性化建议。" />
              </div>
            ) : (
              data.suggestions.map((s, i) => (
                <div key={i} className="card p-4">
                  <div className="flex items-start gap-3">
                    <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-amber-50 text-amber-600">
                      <Sparkles className="h-3.5 w-3.5" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <p className="text-[13px] font-medium text-ink">{s.title}</p>
                        <span className={KIND_TONE[s.kind] || 'badge-gray'}>建议</span>
                      </div>
                      <p className="muted mt-1 text-[12px] leading-relaxed">{s.detail}</p>
                      {s.knowledge_point_id && (
                        <Link
                          to={`/tutor?kp=${s.knowledge_point_id}`}
                          className="mt-2 inline-flex items-center gap-1 text-[12px] font-medium text-brand-600 hover:underline"
                        >
                          去学习 <ArrowRight className="h-3 w-3" />
                        </Link>
                      )}
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {/* progress + distribution */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <div className="card card-pad lg:col-span-2">
          <SectionTitle
            title="学习进度"
            desc="最近 7 天的学习时长与答题数量"
            action={
              <span className="muted flex items-center gap-1 text-[12px]">
                <TrendingUp className="h-3.5 w-3.5" /> 近 7 天
              </span>
            }
          />
          <TrendChart data={data.weekly_trend} />
        </div>
        <div className="card card-pad">
          <SectionTitle title="知识掌握情况" desc="按知识点统计" />
          <DistributionChart distribution={data.mastery_distribution} />
          <div className="mt-2 grid grid-cols-2 gap-1.5 text-[12px]">
            {[
              ['mastered', '已掌握', 'text-emerald-600'],
              ['basic', '基本掌握', 'text-brand-600'],
              ['needs_review', '需要巩固', 'text-amber-600'],
              ['not_started', '尚未学习', 'text-slate-500'],
            ].map(([key, label, cls]) => (
              <div key={key} className="flex items-center justify-between rounded-btn bg-slate-50 px-2.5 py-1.5">
                <span className={cls}>{label}</span>
                <span className="font-medium text-ink">{data.mastery_distribution[key] || 0}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* recent sessions */}
      <div>
        <SectionTitle
          title="最近学习记录"
          action={
            <Link to="/reports" className="btn-ghost btn-sm">
              查看全部报告 <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          }
        />
        <div className="card overflow-hidden">
          {data.recent_sessions.length === 0 ? (
            <EmptyState icon={<Clock className="h-6 w-6" />} title="暂无学习记录" desc="完成一次 AI 学习后，这里会显示你的学习轨迹。" />
          ) : (
            <div className="divide-y divide-slate-100">
              {data.recent_sessions.map((s: any) => (
                <div key={s.session_id} className="flex items-center gap-3 px-5 py-3.5">
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-ink-muted">
                    <BookOpen className="h-4 w-4" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-[13px] font-medium text-ink">
                      {s.knowledge_point || s.course || '学习会话'}
                    </p>
                    <p className="subtle mt-0.5">
                      {s.course} · {relativeTime(s.started_at)} · {formatShortDuration(s.duration_seconds)}
                    </p>
                  </div>
                  <div className="hidden items-center gap-2 sm:flex">
                    <Badge tone={s.status === 'completed' ? 'green' : 'brand'}>
                      {s.status === 'completed' ? '已完成' : '进行中'}
                    </Badge>
                    <span className="subtle">{s.questions_answered} 题</span>
                  </div>
                  <Link
                    to={s.status === 'active' ? `/tutor?session=${s.session_id}` : `/tutor?session=${s.session_id}`}
                    className="btn-ghost btn-sm"
                  >
                    {s.status === 'active' ? '继续' : '查看'}
                  </Link>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
