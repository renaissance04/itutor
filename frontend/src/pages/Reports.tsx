import { useQuery } from '@tanstack/react-query'
import { ArrowRight, BarChart3, Clock, FileText } from 'lucide-react'
import { Link } from 'react-router-dom'
import { PageHeader } from '@/components/PageHeader'
import { Badge, EmptyState, ErrorState, PageLoader } from '@/components/ui'
import { formatDate, formatDuration } from '@/lib/utils'
import { errorMessage } from '@/services/api'
import { learningService } from '@/services/learning'

export default function Reports() {
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['reports'],
    queryFn: () => learningService.reports(),
  })

  if (isLoading) return <PageLoader />
  if (isError) return <ErrorState message={errorMessage(error)} onRetry={() => refetch()} />

  return (
    <div>
      <PageHeader title="学习报告" desc="每次学习会话结束后生成的总结，包含客观记录、规则计算与 AI 分析" />

      {!data || data.length === 0 ? (
        <div className="card">
          <EmptyState
            icon={<BarChart3 className="h-6 w-6" />}
            title="还没有学习报告"
            desc="完成一次 AI 学习会话后，系统会自动生成学习报告。"
            action={
              <Link to="/tutor" className="btn-primary btn-sm">
                去学习
              </Link>
            }
          />
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {data.map((r) => {
            const ri = r.rule_inference_json || {}
            const delta = ri.mastery_delta ?? 0
            return (
              <Link key={r.id} to={`/reports/${r.id}`} className="card card-pad group hover:shadow-pop">
                <div className="flex items-start justify-between gap-3">
                  <div className="flex min-w-0 items-start gap-3">
                    <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-600">
                      <FileText className="h-4.5 w-4.5" />
                    </div>
                    <div className="min-w-0">
                      <p className="truncate text-[13.5px] font-medium text-ink">{r.title}</p>
                      <p className="subtle mt-0.5">{formatDate(r.generated_at || r.created_at || undefined)}</p>
                    </div>
                  </div>
                  <ArrowRight className="h-4 w-4 shrink-0 text-ink-soft group-hover:text-brand-500" />
                </div>

                <p className="muted mt-3 line-clamp-2 text-[12.5px] leading-relaxed">{r.summary}</p>

                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <Badge tone="gray">
                    <Clock className="h-3 w-3" /> {formatDuration(r.duration_seconds)}
                  </Badge>
                  <Badge tone="brand">{r.questions_answered} 题</Badge>
                  <Badge tone="green">{r.correct_count} 正确</Badge>
                  {r.hint_used > 0 && <Badge tone="amber">{r.hint_used} 次提示</Badge>}
                  <Badge tone={delta >= 0 ? 'green' : 'red'}>
                    掌握度 {delta >= 0 ? '+' : ''}
                    {delta}
                  </Badge>
                </div>
              </Link>
            )
          })}
        </div>
      )}
    </div>
  )
}
