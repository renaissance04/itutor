import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  BookOpen,
  CheckCircle2,
  ChevronDown,
  CircleDot,
  FileText,
  Loader2,
  Play,
  Sparkles,
  Square,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Composer } from '@/features/workbench/Composer'
import { KnowledgeNav } from '@/features/workbench/KnowledgeNav'
import { MessageBubble } from '@/features/workbench/MessageBubble'
import { StatusPanel } from '@/features/workbench/StatusPanel'
import { Badge, ErrorState, PageLoader } from '@/components/ui'
import { ACTION_LABEL, cn } from '@/lib/utils'
import { ApiError, errorMessage } from '@/services/api'
import { courseService, learningService, llmConfigService, sessionService } from '@/services/learning'
import type { CourseDetail, Mastery, Message, Report, SessionDetail } from '@/types/api'
import type { ChatItem } from '@/types/ws'

const ACTION_TEXT: Record<string, string> = {
  ASK_FOLLOWUP: '正在分析回答',
  GIVE_HINT: '正在调整教学策略',
  EXPLAIN_CONCEPT: '正在整理概念解释',
  LOWER_DIFFICULTY: '正在降低难度',
  RAISE_DIFFICULTY: '正在提高难度',
  KNOWLEDGE_TRANSFER: '正在准备迁移问题',
  RETEST: '正在准备检验问题',
  FINISH_SESSION: '正在总结本次学习',
}

function toChatItem(m: Message): ChatItem {
  return {
    key: m.id,
    role: m.role === 'user' ? 'user' : 'assistant',
    content: m.content,
    message_type: m.message_type,
    id: m.id,
    created_at: m.created_at,
    question_id: m.question_id,
    meta: m.meta || {},
  }
}

export default function Workbench() {
  const [searchParams, setSearchParams] = useSearchParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const [courseId, setCourseId] = useState<string | null>(searchParams.get('course'))
  const [kpId, setKpId] = useState<string | null>(searchParams.get('kp'))
  const [sessionId, setSessionId] = useState<string | null>(searchParams.get('session'))
  const [messages, setMessages] = useState<ChatItem[]>([])
  const [mastery, setMastery] = useState<Mastery | null>(null)
  const [error, setError] = useState<string | null>(null)

  const [status, setStatus] = useState<'idle' | 'thinking' | 'analyzing' | 'adjusting' | 'replying'>('idle')
  const [action, setAction] = useState<string | null>(null)
  const [generating, setGenerating] = useState(false)
  const [finished, setFinished] = useState(false)
  const [report, setReport] = useState<Report | null>(null)
  const [showTransition, setShowTransition] = useState(false)
  const [panelCollapsed, setPanelCollapsed] = useState(false)
  const [feedback, setFeedback] = useState<Record<string, 'up' | 'down'>>({})

  const bottomRef = useRef<HTMLDivElement>(null)
  const abortRef = useRef<AbortController | null>(null)
  const streamingKeyRef = useRef<string | null>(null)
  const streamingFallbackRef = useRef<string>('')
  const deltaCountRef = useRef<number>(0)
  const prevKpRef = useRef<string | null>(kpId)

  const { data: courses } = useQuery({ queryKey: ['courses'], queryFn: () => courseService.list() })
  const { data: llmStatus } = useQuery({ queryKey: ['llm-config'], queryFn: () => llmConfigService.get() })
  const llmReady = !!llmStatus?.configured && !!llmStatus?.verified
  const { data: masteryList } = useQuery({ queryKey: ['mastery'], queryFn: () => learningService.mastery() })
  const masteryMap = useMemo(
    () => new Map<string, Mastery>((masteryList || []).map((m) => [m.knowledge_point_id, m])),
    [masteryList],
  )
  const course: CourseDetail | null = useMemo(
    () => (courses || []).find((c) => c.id === courseId) || null,
    [courses, courseId],
  )
  const kp = useMemo(() => {
    if (!course || !kpId) return null
    for (const ch of course.chapters) {
      const found = ch.knowledge_points.find((k) => k.id === kpId)
      if (found) return found
    }
    return null
  }, [course, kpId])

  // default select first kp when course has none selected
  useEffect(() => {
    if (course && !kpId) {
      const first = course.chapters[0]?.knowledge_points[0]
      if (first) {
        setKpId(first.id)
        setSearchParams({ course: course.id, kp: first.id }, { replace: true })
      }
    }
  }, [course, kpId, setSearchParams])

  const syncMastery = useCallback(() => {
    if (!kpId) return
    queryClient.invalidateQueries({ queryKey: ['mastery'] })
    queryClient.invalidateQueries({ queryKey: ['dashboard'] })
    learningService.masteryOf(kpId).then(setMastery).catch(() => {})
  }, [kpId, queryClient])

  // ---------------- load session ----------------
  const loadSession = useCallback(async (sid: string) => {
    setError(null)
    try {
      let detail = await sessionService.detail(sid)
      if (detail.status === 'active' && !(detail.messages || []).some((m) => m.message_type === 'welcome')) {
        detail = await sessionService.open(sid)
      }
      setMessages((detail.messages || []).map(toChatItem))
      setSessionId(detail.id)
      setCourseId(detail.course_id)
      setKpId(detail.knowledge_point_id || null)
      setFinished(detail.status !== 'active')
      setReport(null)
    } catch (e) {
      setError(errorMessage(e))
    }
  }, [])

  const startSession = useCallback(
    async (cId: string, kId: string | null) => {
      setError(null)
      setMessages([])
      setFinished(false)
      setReport(null)
      try {
        const s = await sessionService.start({ course_id: cId, knowledge_point_id: kId || undefined })
        setSessionId(s.id)
        setSearchParams({ session: s.id }, { replace: true })
        const detail = await sessionService.open(s.id)
        setMessages((detail.messages || []).map(toChatItem))
      } catch (e) {
        setError(errorMessage(e))
      }
    },
    [setSearchParams],
  )

  // on mount: load session from URL or start with course/kp
  useEffect(() => {
    const sid = searchParams.get('session')
    if (sid) {
      loadSession(sid)
      return
    }
    const c = searchParams.get('course')
    if (c) {
      const k = searchParams.get('kp')
      startSession(c, k)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // load mastery for current kp
  useEffect(() => {
    if (!kpId) {
      setMastery(null)
      return
    }
    learningService.masteryOf(kpId).then(setMastery).catch(() => setMastery(null))
  }, [kpId, masteryList])

  // scroll to bottom
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages, status, generating])

  // ---------------- send / stream ----------------
  const send = async (text: string) => {
    if (!sessionId) {
      setError('请先选择课程和知识点')
      return
    }
    setError(null)
    const userKey = `user-${Date.now()}`
    setMessages((prev) => [
      ...prev,
      { key: userKey, role: 'user', content: text, message_type: 'chat', pending: true },
    ])
    setStatus('thinking')
    setAction(null)
    setGenerating(true)
    abortRef.current = new AbortController()
    const controller = abortRef.current
    let metaApplied = false

    try {
      const token = JSON.parse(localStorage.getItem('itutor-auth') || '{}')?.state?.token
      const res = await fetch(`/api/sessions/${sessionId}/chat/stream`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ content: text }),
        signal: controller.signal,
      })
      if (!res.ok || !res.body) {
        let detail = `请求失败（${res.status}）`
        try {
          const j = await res.json()
          detail = j.detail || detail
        } catch { /* ignore */ }
        throw new Error(detail)
      }

      const reader = res.body.getReader()
      const decoder = new TextDecoder('utf-8')
      let buffer = ''
      let eventName = 'message'
      let dataLines: string[] = []

      const handleEvent = (event: string, data: string) => {
        if (!data) return
        let payload: any
        try {
          payload = JSON.parse(data)
        } catch {
          return
        }
        if (event === 'meta') {
          const d = payload.decision || {}
          setAction(d.next_action || null)
          setStatus(d.next_action === 'GIVE_HINT' ? 'adjusting' : 'analyzing')
          // append structured messages (feedback / explanation / hint / question)
          const newItems: ChatItem[] = []
          if (payload.reply) {
            // start empty: the complete text arrives via `delta` events; fallback on `done`
            const replyItem = { ...toChatItem(payload.reply), content: '', streaming: true }
            newItems.push(replyItem)
            streamingKeyRef.current = replyItem.key
            streamingFallbackRef.current = payload.reply.content || ''
            deltaCountRef.current = 0
          }
          if (payload.question) {
            newItems.push({ ...toChatItem(payload.question), streaming: false })
          }
          setMessages((prev) => {
            const cleaned = prev.map((m) => (m.key === userKey ? { ...m, pending: false } : m))
            return [...cleaned, ...newItems]
          })
          if (payload.mastery) setMastery(payload.mastery)
          if (payload.report) setReport(payload.report)
          if (d.next_action === 'FINISH_SESSION' || payload.report) setFinished(true)
          metaApplied = true
        } else if (event === 'delta') {
          const key = streamingKeyRef.current
          if (!key) return
          deltaCountRef.current += 1
          setMessages((prev) =>
            prev.map((m) => (m.key === key ? { ...m, content: m.content + (payload.content || ''), streaming: true } : m)),
          )
        } else if (event === 'error') {
          setError(payload.error || '生成回复时出现错误')
        } else if (event === 'done') {
          const key = streamingKeyRef.current
          setMessages((prev) =>
            prev.map((m) =>
              m.key === key
                ? { ...m, streaming: false, content: m.content || streamingFallbackRef.current }
                : m,
            ),
          )
          streamingKeyRef.current = null
          streamingFallbackRef.current = ''
        }
      }

      // parse SSE
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''
        for (const raw of lines) {
          const line = raw.replace(/\r$/, '')
          if (line === '') {
            if (dataLines.length) handleEvent(eventName, dataLines.join('\n'))
            eventName = 'message'
            dataLines = []
          } else if (line.startsWith('event:')) {
            eventName = line.slice(6).trim()
          } else if (line.startsWith('data:')) {
            dataLines.push(line.slice(5).trim())
          }
        }
      }
      if (dataLines.length) handleEvent(eventName, dataLines.join('\n'))
      syncMastery()
      queryClient.invalidateQueries({ queryKey: ['reports'] })
    } catch (e: any) {
      if (e?.name === 'AbortError') {
        setMessages((prev) => prev.map((m) => ({ ...m, streaming: false })))
      } else {
        setError(e?.message || '发送失败')
        // fallback: non-streaming answer
        try {
          const tick = await sessionService.answer(sessionId, text)
          setMessages((prev) => {
            const cleaned = prev.map((m) => (m.key === userKey ? { ...m, pending: false } : m))
            const extra: ChatItem[] = []
            if (tick.reply) extra.push(toChatItem(tick.reply))
            if (tick.question) extra.push(toChatItem(tick.question))
            return [...cleaned, ...extra]
          })
          if (tick.mastery) setMastery(tick.mastery)
          if (tick.report) {
            setReport(tick.report)
            setFinished(true)
          }
          syncMastery()
        } catch (e2) {
          setError(errorMessage(e2))
        }
      }
    } finally {
      setGenerating(false)
      setStatus('idle')
      setAction(null)
      abortRef.current = null
      void metaApplied
    }
  }

  const stop = () => {
    abortRef.current?.abort()
    setGenerating(false)
    setStatus('idle')
  }

  const regenerate = async () => {
    if (!sessionId || generating) return
    try {
      const msg = await sessionService.regenerate(sessionId)
      setMessages((prev) => [...prev, toChatItem(msg)])
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const requestHint = async () => {
    if (!sessionId || generating || finished) return
    try {
      const msg = await sessionService.hint(sessionId)
      setMessages((prev) => [...prev, toChatItem(msg)])
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const feedbackOn = async (messageId: string, useful: boolean) => {
    setFeedback((f) => ({ ...f, [messageId]: useful ? 'up' : 'down' }))
    try {
      await sessionService.feedback(messageId, useful)
    } catch { /* non-blocking */ }
  }

  const endSession = async () => {
    if (!sessionId) return
    try {
      const res = await sessionService.finish(sessionId)
      setReport(res.report)
      setFinished(true)
      queryClient.invalidateQueries({ queryKey: ['reports'] })
      syncMastery()
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  const selectKp = (newKpId: string) => {
    if (newKpId === prevKpRef.current) return
    prevKpRef.current = newKpId
    // session state is persisted server-side; starting a new session resumes its active state
    setKpId(newKpId)
    setShowTransition(true)
    if (course) {
      startSession(course.id, newKpId).finally(() => {
        setTimeout(() => setShowTransition(false), 150)
      })
    }
  }

  const misconceptions = useMemo(() => {
    const set = new Set<string>()
    for (const m of messages) {
      const mis = (m.meta as any)?.misconception
      if (mis) set.add(mis)
    }
    return Array.from(set)
  }, [messages])

  const suggestions = useMemo(() => {
    const out: string[] = []
    const score = mastery?.mastery_score || 0
    if (score < 45 && (mastery?.attempt_count || 0) > 0) {
      out.push('先巩固核心概念，可以用自己的话复述一遍定义。')
    } else if (score >= 45 && score < 80) {
      out.push('继续完成中等难度的题目，补齐相对薄弱的维度。')
    } else if (score >= 80) {
      out.push('掌握良好，可以尝试知识迁移题检验灵活应用。')
    }
    if ((mastery?.hint_dependency || 0) > 0.5) {
      out.push('提示使用较多，建议下次先独立思考再寻求提示。')
    }
    if (!out.length) out.push('认真阅读题目，作答时说明你的理由，AI 会更准确判断理解程度。')
    return out
  }, [mastery])

  // ---------------- render states ----------------
  if (!courses) return <PageLoader label="加载课程…" />
  if (llmStatus && !llmReady) {
    return (
      <div className="mx-auto max-w-xl py-10">
        <div className="card card-pad text-center">
          <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-full bg-amber-50 text-amber-600">
            <Sparkles className="h-6 w-6" />
          </div>
          <h2 className="h2">需要先配置你的 API Key</h2>
          <p className="muted mt-2 text-[13px] leading-relaxed">
            AI 教学服务与你的账号 API 凭证严格绑定：每个账号都必须填写并验证自己的大模型 API Key 后才能使用。
            {llmStatus.configured ? '你已填写 Key，但尚未通过连接验证。' : '当前账号尚未配置 API Key。'}
          </p>
          <div className="mt-5 flex justify-center gap-2">
            <button className="btn-primary" onClick={() => navigate('/settings/api')}>
              前往配置 API Key
            </button>
            <button className="btn-secondary" onClick={() => navigate('/courses')}>
              返回课程中心
            </button>
          </div>
        </div>
      </div>
    )
  }
  if (error && !messages.length && !sessionId) {
    return <ErrorState message={error} onRetry={() => location.reload()} />
  }

  const statusLabel =
    status === 'thinking'
      ? '正在思考…'
      : status === 'analyzing'
        ? '正在分析回答…'
        : status === 'adjusting'
          ? '正在调整教学策略…'
          : status === 'replying'
            ? '正在生成下一道问题…'
            : ''

  return (
    <div className="-mx-4 -my-6 flex h-[calc(100vh-56px)] overflow-hidden md:mx-0 md:my-0 md:h-[calc(100vh-48px)]">
      <KnowledgeNav
        course={course}
        masteryMap={masteryMap}
        currentKpId={kpId}
        onSelect={(id) => selectKp(id)}
        disabled={generating}
      />

      {/* main chat column */}
      <div className="flex min-w-0 flex-1 flex-col bg-surface">
        {/* header */}
        <div className="flex items-center justify-between gap-3 border-b border-slate-200/70 bg-white px-4 py-2.5">
          <div className="flex min-w-0 items-center gap-2.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-600">
              <Sparkles className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <p className="truncate text-[13.5px] font-semibold text-ink">
                  {kp?.title || 'AI 学习工作台'}
                </p>
                {finished && <Badge tone="green">已完成</Badge>}
                {generating && <Badge tone="brand">生成中</Badge>}
              </div>
              <p className="muted truncate text-[11.5px]">
                {course?.title || '请选择课程'} · {kp?.learning_objective || '选择知识点开始学习'}
              </p>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <select
              className="input hidden w-44 py-1.5 text-[12px] md:block"
              value={courseId || ''}
              onChange={(e) => {
                const c = e.target.value
                setCourseId(c || null)
                setKpId(null)
                setSearchParams(c ? { course: c } : {}, { replace: true })
              }}
              disabled={generating}
            >
              <option value="">切换课程…</option>
              {(courses || []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.cover_emoji} {c.title}
                </option>
              ))}
            </select>
            {!finished && (
              <button className="btn-secondary btn-sm" onClick={endSession} title="结束本次学习并生成报告">
                <CircleDot className="h-3.5 w-3.5" /> 结束学习
              </button>
            )}
          </div>
        </div>

        {/* messages */}
        <div className="flex-1 overflow-y-auto px-4 py-5 scrollbar-thin">
          <div className="mx-auto w-full max-w-[860px] space-y-4">
            {!kpId && !sessionId && (
              <div className="flex h-full flex-col items-center justify-center gap-3 py-20 text-center">
                <div className="flex h-14 w-14 items-center justify-center rounded-card bg-brand-50 text-brand-500">
                  <BookOpen className="h-7 w-7" />
                </div>
                <p className="h2">选择要学习的知识点</p>
                <p className="muted max-w-md text-[12.5px]">
                  从左侧章节中选择一个知识点，或回到课程中心挑选课程。AI 教师会根据你的回答动态调整教学策略。
                </p>
                <div className="mt-1 grid w-full max-w-md grid-cols-2 gap-2">
                  {(courses || []).slice(0, 4).map((c) => (
                    <button
                      key={c.id}
                      className="card flex items-center gap-2 p-3 text-left hover:border-brand-300"
                      onClick={() => {
                        setCourseId(c.id)
                        setKpId(null)
                        const first = c.chapters[0]?.knowledge_points[0]
                        if (first) {
                          setKpId(first.id)
                          startSession(c.id, first.id)
                        } else {
                          setSearchParams({ course: c.id }, { replace: true })
                        }
                      }}
                    >
                      <span className="text-[18px]">{c.cover_emoji}</span>
                      <span className="truncate text-[12.5px] font-medium">{c.title}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {messages.map((item) => (
              <MessageBubble
                key={item.key}
                item={item}
                onRegenerate={regenerate}
                onFeedback={item.id ? (useful) => feedbackOn(item.id!, useful) : undefined}
                feedbackState={item.id ? feedback[item.id] || null : null}
              />
            ))}

            {/* thinking / analyzing indicator */}
            {status !== 'idle' && (
              <div className="flex items-center gap-2.5 animate-fade-in">
                <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-brand-500 text-[11px] font-semibold text-white">
                  AI
                </div>
                <div className="flex flex-wrap items-center gap-2 rounded-card border border-slate-200 bg-white px-3.5 py-2 text-[12.5px] text-ink-muted shadow-card">
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-brand-500" />
                  <span>{statusLabel}</span>
                  {action && (
                    <span className="badge-brand">
                      {ACTION_LABEL[action] || action} · {ACTION_TEXT[action] || ''}
                    </span>
                  )}
                </div>
              </div>
            )}

            {/* report card */}
            {report && (
              <div className="card border-emerald-200 bg-emerald-50/40 p-4 animate-fade-up">
                <div className="flex items-center gap-2">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  <p className="h3">本次学习报告已生成</p>
                  <Badge tone="green">AI 建议</Badge>
                </div>
                <p className="muted mt-1.5 text-[12.5px]">{report.summary}</p>
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <button
                    className="btn-primary btn-sm"
                    onClick={() => navigate(`/reports/${report.id}`)}
                  >
                    <FileText className="h-3.5 w-3.5" /> 查看完整报告
                  </button>
                  <button className="btn-secondary btn-sm" onClick={() => startSession(courseId!, kpId)}>
                    <Play className="h-3.5 w-3.5" /> 再学一次
                  </button>
                </div>
              </div>
            )}

            {error && (
              <div className="rounded-btn border border-red-200 bg-red-50 px-3 py-2 text-[12.5px] text-red-600">
                {error}
              </div>
            )}

            <div ref={bottomRef} />
          </div>
        </div>

        <Composer
          disabled={finished || !sessionId}
          generating={generating}
          onSend={send}
          onStop={stop}
          onHint={requestHint}
          hintDisabled={!kpId}
          hintLevel={mastery ? undefined : undefined}
        />
      </div>

      {/* status panel */}
      <div className="hidden lg:flex">
        <StatusPanel
          mastery={mastery}
          kpTitle={kp?.title}
          objective={kp?.learning_objective}
          misconceptions={misconceptions}
          suggestions={suggestions}
          collapsed={panelCollapsed}
          onToggle={() => setPanelCollapsed((v) => !v)}
        />
      </div>

      {showTransition && (
        <div className="fixed bottom-6 left-1/2 z-50 -translate-x-1/2 rounded-btn bg-slate-900 px-4 py-2 text-[12.5px] text-white shadow-pop">
          正在保存当前会话并切换知识点…
        </div>
      )}
    </div>
  )
}
