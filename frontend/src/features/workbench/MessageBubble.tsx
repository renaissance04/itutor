import { BookOpen, Check, ChevronDown, ChevronRight, Copy, RefreshCw, ThumbsDown, ThumbsUp } from 'lucide-react'
import { useState } from 'react'
import { Markdown } from '@/components/Markdown'
import { cn, HINT_LEVEL_LABEL } from '@/lib/utils'
import type { ChatItem } from '@/types/ws'

const TYPE_LABEL: Record<string, { label: string; cls: string }> = {
  question: { label: '问题', cls: 'bg-brand-50 text-brand-700' },
  feedback: { label: '反馈', cls: 'bg-slate-100 text-slate-600' },
  explanation: { label: '概念解释', cls: 'bg-amber-50 text-amber-700' },
  hint: { label: '提示', cls: 'bg-emerald-50 text-emerald-700' },
  welcome: { label: '开始', cls: 'bg-slate-100 text-slate-600' },
  retest: { label: '检验理解', cls: 'bg-brand-50 text-brand-700' },
}

const SCOPE_META: Record<string, { label: string; cls: string }> = {
  knowledge_point: { label: '知识点资料', cls: 'bg-amber-50 text-amber-700' },
  course: { label: '课程知识库', cls: 'bg-emerald-50 text-emerald-700' },
  personal: { label: '个人知识库', cls: 'bg-brand-50 text-brand-700' },
}

function scopeBadge(c: any) {
  const scope = c?.scope_type as string | undefined
  const meta = scope ? SCOPE_META[scope] : undefined
  if (!meta) return null
  return (
    <span className={`shrink-0 rounded px-1 py-px text-[10px] font-medium ${meta.cls}`}>
      {meta.label}
    </span>
  )
}

function Citations({ meta }: { meta: Record<string, any> }) {
  const [open, setOpen] = useState(false)
  const citations: any[] = Array.isArray(meta.citations) ? meta.citations : []
  const retrieval = meta.retrieval as { ok?: boolean; message?: string | null; error_kind?: string | null; scopes?: string[] } | undefined
  if (!retrieval && citations.length === 0) return null
  // retrieval failed -> show an explicit notice, never pretend sources were used
  if (retrieval && retrieval.ok === false) {
    return (
      <div className="mt-1.5 rounded-btn border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] text-amber-700">
        本轮未能检索学习资料（{retrieval.error_kind || 'embedding_failed'}），回答未引用资料。
      </div>
    )
  }
  if (citations.length === 0) {
    return (
      <div className="mt-1.5 rounded-btn bg-slate-50 px-2 py-1 text-[11px] text-ink-soft">
        未检索到相关资料（无引用）
      </div>
    )
  }
  return (
    <div className="mt-1.5">
      <button
        className="inline-flex items-center gap-1 rounded-btn bg-slate-50 px-2 py-1 text-[11px] text-ink-muted hover:bg-slate-100"
        onClick={() => setOpen((v) => !v)}
      >
        <BookOpen className="h-3 w-3" />
        引用 {citations.length} 条学习资料
        {open ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
      </button>
      {open && (
        <ol className="mt-1.5 space-y-1">
          {citations.map((c, i) => (
            <li key={c.chunk_id || i} className="rounded-btn border border-slate-200 bg-white px-2 py-1.5 text-[11.5px]">
              <div className="flex items-center gap-1.5 text-ink-muted">
                <span className="font-semibold text-brand-600">[{i + 1}]</span>
                {scopeBadge(c)}
                <span className="truncate font-medium text-ink">{c.source}</span>
                {(c.course_title || c.knowledge_point_title) && (
                  <span className="truncate text-ink-soft">
                    · {[c.course_title, c.knowledge_point_title].filter(Boolean).join(' / ')}
                  </span>
                )}
                {c.heading_path && <span className="truncate text-ink-soft">· {c.heading_path}</span>}
                {typeof c.score === 'number' && (
                  <span className="ml-auto shrink-0 text-[10.5px] text-ink-soft">{c.score.toFixed(2)}</span>
                )}
              </div>
              <p className="mt-1 line-clamp-3 text-[11.5px] leading-relaxed text-ink-muted">{c.snippet}</p>
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}

function AvatarDot({ role }: { role: 'user' | 'assistant' }) {
  if (role === 'user') {
    return (
      <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-slate-200 text-[11px] font-medium text-slate-600">
        我
      </div>
    )
  }
  return (
    <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-brand-500 text-[11px] font-semibold text-white">
      AI
    </div>
  )
}

export function MessageBubble({
  item,
  onRegenerate,
  onFeedback,
  feedbackState,
}: {
  item: ChatItem
  onRegenerate?: () => void
  onFeedback?: (useful: boolean) => void
  feedbackState?: 'up' | 'down' | null
}) {
  const [copied, setCopied] = useState(false)
  const isUser = item.role === 'user'
  const meta = item.meta || {}
  const typeInfo = TYPE_LABEL[item.message_type]
  const hintLevel = Number(meta.hint_level ?? item.meta?.hint_level ?? 0)

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(item.content)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      /* clipboard unavailable */
    }
  }

  if (isUser) {
    return (
      <div className="flex items-start justify-end gap-2.5 animate-fade-up">
        <div className="max-w-[78%] rounded-card rounded-tr-sm bg-brand-500 px-3.5 py-2.5 text-white shadow-sm">
          <Markdown content={item.content} className="text-white [&_code]:bg-white/15 [&_code]:text-white [&_pre]:bg-slate-900" />
        </div>
        <AvatarDot role="user" />
      </div>
    )
  }

  return (
    <div className="flex items-start gap-2.5 animate-fade-up">
      <AvatarDot role="assistant" />
      <div className="min-w-0 max-w-[88%]">
        <div className="mb-1 flex items-center gap-1.5">
          {typeInfo && <span className={cn('badge', typeInfo.cls)}>{typeInfo.label}</span>}
          {hintLevel > 0 && (item.message_type === 'hint' || item.message_type === 'feedback') && (
            <span className="subtle">提示等级 {hintLevel} · {HINT_LEVEL_LABEL[hintLevel]}</span>
          )}
          {item.streaming && (
            <span className="subtle inline-flex items-center gap-1">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-brand-500" /> 正在生成
            </span>
          )}
        </div>
        <div className={cn('rounded-card rounded-tl-sm border border-slate-200 bg-white px-3.5 py-2.5 shadow-card', item.streaming && 'border-brand-200')}>
          {item.content ? <Markdown content={item.content} /> : <span className="muted text-[12px]">…</span>}
        </div>
        {!item.streaming && <Citations meta={meta} />}
        {!item.pending && !item.streaming && item.id && (
          <div className="mt-1 flex items-center gap-1">
            <button className="btn-ghost btn-sm px-1.5 py-0.5 text-[11px]" onClick={copy} title="复制">
              {copied ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />} {copied ? '已复制' : '复制'}
            </button>
            {onRegenerate && item.message_type === 'feedback' && (
              <button className="btn-ghost btn-sm px-1.5 py-0.5 text-[11px]" onClick={onRegenerate} title="重新生成">
                <RefreshCw className="h-3 w-3" /> 重新生成
              </button>
            )}
            {onFeedback && (item.message_type === 'question' || item.message_type === 'feedback' || item.message_type === 'explanation') && (
              <>
                <button
                  className={cn('btn-ghost btn-sm px-1.5 py-0.5', feedbackState === 'up' && 'text-emerald-600')}
                  onClick={() => onFeedback(true)}
                  title="有用"
                >
                  <ThumbsUp className="h-3 w-3" />
                </button>
                <button
                  className={cn('btn-ghost btn-sm px-1.5 py-0.5', feedbackState === 'down' && 'text-rose-500')}
                  onClick={() => onFeedback(false)}
                  title="没用"
                >
                  <ThumbsDown className="h-3 w-3" />
                </button>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
