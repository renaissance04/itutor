import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Clock,
  Cpu,
  FlaskConical,
  Lightbulb,
  ListChecks,
  MessageSquare,
  Sparkles,
  Target,
} from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { DimensionBars } from '@/components/ui'
import { ErrorState, PageLoader, ProgressBar } from '@/components/ui'
import {
  DIMENSION_LABEL,
  ERROR_TYPE_LABEL,
  VERDICT_CLASS,
  VERDICT_LABEL,
  formatDate,
  formatDuration,
} from '@/lib/utils'
import { ApiError, errorMessage } from '@/services/api'
import { learningService, llmConfigService } from '@/services/learning'

function ProvenanceTag({ kind }: { kind: 'fact' | 'rule' | 'ai' }) {
  const map = {
    fact: { label: '客观记录', cls: 'badge-gray', icon: <ListChecks className="h-3 w-3" /> },
    rule: { label: '规则计算', cls: 'badge-brand', icon: <FlaskConical className="h-3 w-3" /> },
    ai: { label: 'AI 分析 · 主观判断', cls: 'badge-amber', icon: <Sparkles className="h-3 w-3" /> },
  }[kind]
  return (
    <span className={`badge ${map.cls}`}>
      {map.icon} {map.label}
    </span>
  )
}

export default function ReportDetail() {
  const { reportId = '' } = useParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [analyzeError, setAnalyzeError] = useState<string | null>(null)
  const { data: report, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['report', reportId],
    queryFn: () => learningService.report(reportId),
    enabled: !!reportId,
  })
  const analyze = useMutation({
    mutationFn: () => learningService.analyzeReport(reportId),
    onSuccess: () => {
      setAnalyzeError(null)
      qc.invalidateQueries({ queryKey: ['report', reportId] })
    },
    onError: (e) => {
      if (e instanceof ApiError && e.code === 'llm_not_configured') {
        navigate('/settings/api')
        return
      }
      setAnalyzeError(errorMessage(e))
    },
  })

  if (isLoading) return <PageLoader />
  if (isError || !report) return <ErrorState message={errorMessage(error)} onRetry={() => refetch()} />

  const facts = report.facts_json || {}
  const rule = report.rule_inference_json || {}
  const ai = report.ai_analysis_json || {}
  const suggestions = report.ai_suggestions_json?.items || []

  return (
    <div className="space-y-5">
      <Link to="/reports" className="btn-ghost btn-sm -ml-2">
        <ArrowLeft className="h-4 w-4" /> 返回报告列表
      </Link>

      <div className="card card-pad">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="h1">{report.title}</h1>
            <p className="muted mt-1 text-[13px]">
              {facts.knowledge_point ? `知识点：${facts.knowledge_point}` : ''}
              {facts.course ? ` · ${facts.course}` : ''}
              {report.generated_at ? ` · ${formatDate(report.generated_at)}` : ''}
            </p>
          </div>
          <div className="flex flex-wrap gap-1.5">
            <ProvenanceTag kind="fact" />
            <ProvenanceTag kind="rule" />
            <ProvenanceTag kind="ai" />
          </div>
        </div>
        <p className="mt-4 rounded-btn bg-slate-50 px-3.5 py-2.5 text-[13px] text-ink">{report.summary}</p>
        <p className="subtle mt-2">
          报告区分了三种信息来源：<b>客观记录</b> 来自系统实际保存的学习行为；<b>规则计算</b> 来自可解释的确定性算法；
          <b>AI 分析</b> 属于模型的主观判断，不等同于客观事实。
        </p>
      </div>

      {/* facts */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-6">
        {[
          { icon: <Clock className="h-4 w-4" />, label: '学习时长', value: formatDuration(report.duration_seconds) },
          { icon: <MessageSquare className="h-4 w-4" />, label: '完成问题', value: `${report.questions_answered} / ${report.questions_asked}` },
          { icon: <CheckCircle2 className="h-4 w-4" />, label: '正确回答', value: `${report.correct_count} 题` },
          { icon: <AlertTriangle className="h-4 w-4" />, label: '部分正确', value: `${facts.partial ?? 0} 题` },
          { icon: <ListChecks className="h-4 w-4" />, label: '错误回答', value: `${facts.incorrect ?? 0} 题` },
          { icon: <Lightbulb className="h-4 w-4" />, label: '使用提示', value: `${report.hint_used} 次` },
        ].map((s) => (
          <div key={s.label} className="card p-3.5">
            <div className="flex items-center gap-1.5 text-ink-muted">
              {s.icon}
              <span className="text-[11.5px]">{s.label}</span>
            </div>
            <p className="mt-1 text-[16px] font-semibold text-ink">{s.value}</p>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        {/* rule inference */}
        <div className="card card-pad">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="h2 flex items-center gap-2">
              <Target className="h-4 w-4 text-brand-500" /> 知识点掌握变化
            </h2>
            <ProvenanceTag kind="rule" />
          </div>

          <div className="flex items-end justify-between gap-4 rounded-card bg-slate-50 px-4 py-3">
            <div className="text-center">
              <p className="subtle">学习前</p>
              <p className="text-[22px] font-semibold text-ink">{Math.round(rule.mastery_before ?? 0)}</p>
            </div>
            <div className="flex-1 pb-2">
              <div className="mb-1 text-center text-[12px] text-ink-muted">
                变化 {rule.mastery_delta >= 0 ? '+' : ''}
                {rule.mastery_delta ?? 0}
              </div>
              <ProgressBar value={rule.mastery_after ?? 0} color={(rule.mastery_after ?? 0) >= 80 ? '#22A06B' : '#5267E8'} />
            </div>
            <div className="text-center">
              <p className="subtle">学习后</p>
              <p className="text-[22px] font-semibold text-brand-600">{Math.round(rule.mastery_after ?? 0)}</p>
            </div>
          </div>

          <div className="mt-4">
            <p className="mb-2 text-[12px] font-medium text-ink-muted">五维能力评价（0-4）</p>
            <DimensionBars mastery={rule.dimensions || {}} />
          </div>

          <div className="mt-4 grid grid-cols-2 gap-2 text-[12px]">
            <div className="rounded-btn bg-slate-50 px-3 py-2">
              <span className="text-ink-muted">正确率</span>
              <span className="float-right font-medium">{Math.round((rule.accuracy ?? 0) * 100)}%</span>
            </div>
            <div className="rounded-btn bg-slate-50 px-3 py-2">
              <span className="text-ink-muted">提示依赖</span>
              <span className="float-right font-medium">{Math.round((rule.hint_dependency ?? 0) * 100)}%</span>
            </div>
          </div>

          {rule.error_type_distribution && Object.keys(rule.error_type_distribution).length > 0 && (
            <div className="mt-3">
              <p className="mb-1.5 text-[12px] font-medium text-ink-muted">错误类型分布</p>
              <div className="flex flex-wrap gap-1.5">
                {Object.entries(rule.error_type_distribution).map(([k, v]) => (
                  <span key={k} className="badge-amber">
                    {ERROR_TYPE_LABEL[k] || k} × {v as number}
                  </span>
                ))}
              </div>
            </div>
          )}

          {rule.note && <p className="subtle mt-3 leading-relaxed">{rule.note}</p>}
        </div>

        {/* AI analysis + suggestions */}
        <div className="space-y-5">
          <div className="card card-pad">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="h2 flex items-center gap-2">
                <Cpu className="h-4 w-4 text-amber-500" /> AI 分析
              </h2>
              <div className="flex items-center gap-2">
                <ProvenanceTag kind="ai" />
                <button
                  className="btn-secondary btn-sm"
                  disabled={analyze.isPending}
                  onClick={() => analyze.mutate()}
                >
                  {analyze.isPending ? '生成中…' : ai.generated ? '重新生成' : '生成 AI 分析'}
                </button>
              </div>
            </div>
            {!ai.generated && !ai.summary_text && !ai.summary && !ai.content ? (
              <div className="rounded-btn border border-amber-200 bg-amber-50/60 px-3 py-2.5 text-[12.5px] text-amber-800">
                {ai.error ? `AI 分析未生成：${ai.error}` : '尚未生成 AI 分析。AI 分析需要使用你自己的 API Key 调用大模型，点击右上角按钮生成。'}
              </div>
            ) : (
              <p className="text-[13px] leading-relaxed text-ink">
                {ai.summary_text || ai.summary || ai.content}
              </p>
            )}
            {analyzeError && (
              <div className="mt-2 rounded-btn border border-red-200 bg-red-50 px-3 py-2 text-[12.5px] text-red-600">
                {analyzeError}
              </div>
            )}
            <div className="mt-3 grid grid-cols-2 gap-3">
              {ai.strengths?.length > 0 && (
                <div>
                  <p className="mb-1 text-[11.5px] font-medium text-emerald-700">相对较强</p>
                  <div className="flex flex-wrap gap-1.5">
                    {ai.strengths.map((s: string) => (
                      <span key={s} className="badge-green">{s}</span>
                    ))}
                  </div>
                </div>
              )}
              {ai.weaknesses?.length > 0 && (
                <div>
                  <p className="mb-1 text-[11.5px] font-medium text-amber-700">需要加强</p>
                  <div className="flex flex-wrap gap-1.5">
                    {ai.weaknesses.map((s: string) => (
                      <span key={s} className="badge-amber">{s}</span>
                    ))}
                  </div>
                </div>
              )}
            </div>
            <p className="subtle mt-3">
              {ai.generated ? `由模型 ${ai.model} 基于本次学习数据生成` : '未生成 AI 分析（仅展示客观数据与规则计算结果）'}
            </p>
          </div>

          <div className="card card-pad">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="h2 flex items-center gap-2">
                <Lightbulb className="h-4 w-4 text-brand-500" /> 下一步建议
              </h2>
              <ProvenanceTag kind="ai" />
            </div>
            {suggestions.length === 0 ? (
              <p className="muted text-[12.5px]">暂无建议</p>
            ) : (
              <ul className="space-y-2">
                {suggestions.map((s: any, i: number) => (
                  <li key={i} className="rounded-btn border border-slate-200 px-3 py-2.5">
                    <p className="text-[13px] font-medium text-ink">{s.title}</p>
                    <p className="muted mt-0.5 text-[12px] leading-relaxed">{s.detail}</p>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>

      {/* answer details (fact) */}
      <div className="card card-pad">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="h2">作答过程记录</h2>
          <ProvenanceTag kind="fact" />
        </div>
        {facts.answer_details && facts.answer_details.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full text-[12.5px]">
              <thead>
                <tr className="border-b border-slate-200 text-left text-ink-muted">
                  <th className="px-2 py-2 font-medium">#</th>
                  <th className="px-2 py-2 font-medium">判定</th>
                  <th className="px-2 py-2 font-medium">错误类型</th>
                  <th className="px-2 py-2 font-medium">提示</th>
                  <th className="px-2 py-2 font-medium">独立作答</th>
                  <th className="px-2 py-2 font-medium">评价依据</th>
                  <th className="px-2 py-2 font-medium">评价者</th>
                </tr>
              </thead>
              <tbody>
                {facts.answer_details.map((d: any, i: number) => (
                  <tr key={i} className="border-b border-slate-50">
                    <td className="px-2 py-2 text-ink-soft">{i + 1}</td>
                    <td className="px-2 py-2">
                      <span className={VERDICT_CLASS[d.verdict] || 'badge-gray'}>
                        {VERDICT_LABEL[d.verdict] || d.verdict}
                      </span>
                    </td>
                    <td className="px-2 py-2 text-ink-muted">{d.error_type ? ERROR_TYPE_LABEL[d.error_type] || d.error_type : '—'}</td>
                    <td className="px-2 py-2 text-ink-muted">{d.hint_count} 次</td>
                    <td className="px-2 py-2 text-ink-muted">{d.is_independent ? '是' : '否'}</td>
                    <td className="max-w-[320px] px-2 py-2 text-ink-muted">{d.rationale}</td>
                    <td className="px-2 py-2 text-ink-soft">{d.evaluator === 'llm' ? 'AI 模型' : '规则引擎'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="muted text-[12.5px]">本次学习没有作答记录</p>
        )}
      </div>
    </div>
  )
}
