import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  Clock,
  Play,
  Plus,
  Target,
  Trash2,
} from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { PageLoader, ErrorState, ProgressBar, Badge, MasteryRing } from '@/components/ui'
import { DocumentsPanel } from '@/features/documents/DocumentsPanel'
import { errorMessage } from '@/services/api'
import { useAuthStore } from '@/stores/auth'
import { courseService, learningService } from '@/services/learning'
import { MASTERY_LABEL, formatDay } from '@/lib/utils'
import type { Mastery } from '@/types/api'

export default function CourseDetail() {
  const { courseId = '' } = useParams()
  const navigate = useNavigate()
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})

  const { data: course, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['course', courseId],
    queryFn: () => courseService.detail(courseId),
    enabled: !!courseId,
  })
  const { data: mastery } = useQuery({
    queryKey: ['mastery'],
    queryFn: () => learningService.mastery(),
  })
  const masteryMap = new Map<string, Mastery>((mastery || []).map((m) => [m.knowledge_point_id, m]))

  const qc = useQueryClient()
  const { user } = useAuthStore()
  const isOwner = !!user && !!course?.owner_teacher_id && course.owner_teacher_id === user.id

  const [formErr, setFormErr] = useState<string | null>(null)

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['course', courseId] })
    qc.invalidateQueries({ queryKey: ['courses'] })
  }

  // chapter form
  const [chapterForm, setChapterForm] = useState<{ open: boolean; title: string }>({ open: false, title: '' })
  const addChapter = useMutation({
    mutationFn: (title: string) => courseService.addChapter(courseId, { title, order_index: (course?.chapters.length || 0) + 1 }),
    onSuccess: () => {
      setChapterForm({ open: false, title: '' })
      setFormErr(null)
      refresh()
    },
    onError: (e) => setFormErr(errorMessage(e)),
  })

  // knowledge point form
  const [kpForm, setKpForm] = useState<{ chapterId: string; title: string; summary: string } | null>(null)
  const addKp = useMutation({
    mutationFn: (f: { chapterId: string; title: string; summary: string }) =>
      courseService.addKnowledgePoint({ chapter_id: f.chapterId, title: f.title, summary: f.summary || undefined }),
    onSuccess: () => {
      setKpForm(null)
      setFormErr(null)
      refresh()
    },
    onError: (e) => setFormErr(errorMessage(e)),
  })

  // question form
  const [qForm, setQForm] = useState<{ kpId: string; prompt: string; reference: string } | null>(null)
  const addQuestion = useMutation({
    mutationFn: (f: { kpId: string; prompt: string; reference: string }) =>
      courseService.addQuestion(f.kpId, {
        prompt: f.prompt,
        question_type: 'concept',
        difficulty: 2,
        reference_answer: f.reference || undefined,
      }),
    onSuccess: () => {
      setQForm(null)
      setFormErr(null)
      refresh()
    },
    onError: (e) => setFormErr(errorMessage(e)),
  })

  const delChapter = useMutation({
    mutationFn: (id: string) => courseService.removeChapter(id),
    onSuccess: refresh,
    onError: (e) => setFormErr(errorMessage(e)),
  })
  const delKp = useMutation({
    mutationFn: (id: string) => courseService.removeKnowledgePoint(id),
    onSuccess: refresh,
    onError: (e) => setFormErr(errorMessage(e)),
  })
  const delQuestion = useMutation({
    mutationFn: (id: string) => courseService.removeQuestion(id),
    onSuccess: refresh,
    onError: (e) => setFormErr(errorMessage(e)),
  })
  const delCourse = useMutation({
    mutationFn: () => courseService.remove(courseId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['courses'] })
      navigate('/courses')
    },
    onError: (e) => setFormErr(errorMessage(e)),
  })

  if (isLoading) return <PageLoader />
  if (isError || !course) return <ErrorState message={errorMessage(error)} onRetry={() => refetch()} />

  const firstChapter = course.chapters[0]
  const firstKp = firstChapter?.knowledge_points[0]

  return (
    <div className="space-y-5">
      <Link to="/courses" className="btn-ghost btn-sm -ml-2">
        <ArrowLeft className="h-4 w-4" /> 返回课程中心
      </Link>

      <div className="card overflow-hidden">
        <div className="flex flex-col gap-4 p-6 md:flex-row md:items-center" style={{ background: `linear-gradient(90deg, ${course.cover_color}14, transparent)` }}>
          <div
            className="flex h-16 w-16 shrink-0 items-center justify-center rounded-card text-[32px]"
            style={{ backgroundColor: `${course.cover_color}22` }}
          >
            {course.cover_emoji}
          </div>
          <div className="min-w-0 flex-1">
            <h1 className="h1">{course.title}</h1>
            <p className="muted mt-1 max-w-2xl text-[13px] leading-relaxed">{course.description}</p>
            <div className="mt-3 flex flex-wrap items-center gap-2 text-[12px]">
              <Badge tone="gray">{course.class_name || '公开课程'}</Badge>
              <span className="inline-flex items-center gap-1 text-ink-soft">
                <BookOpen className="h-3.5 w-3.5" /> {course.knowledge_point_count} 个知识点
              </span>
              <span className="inline-flex items-center gap-1 text-ink-soft">
                <Clock className="h-3.5 w-3.5" /> 约 {course.total_minutes} 分钟
              </span>
              {course.last_studied_at && (
                <span className="text-ink-soft">最近学习：{formatDay(course.last_studied_at)}</span>
              )}
            </div>
          </div>
          <div className="flex flex-col items-start gap-2 md:items-end">
            <div className="flex items-center gap-2">
              <MasteryRing score={course.progress} size={64} />
              <div>
                <p className="text-[12px] text-ink-muted">课程进度</p>
                <p className="text-[15px] font-semibold">{Math.round(course.progress)}%</p>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <button
                className="btn-primary"
                onClick={() =>
                  navigate(firstKp ? `/tutor?course=${course.id}&kp=${firstKp.id}` : `/tutor?course=${course.id}`)
                }
              >
                <Play className="h-4 w-4" /> 开始学习
              </button>
              {isOwner && (
                <button
                  className="btn-ghost btn-sm text-danger"
                  title="删除课程"
                  disabled={delCourse.isPending}
                  onClick={() => {
                    if (window.confirm(`确定删除课程「${course.title}」吗？该操作不可恢复。`)) delCourse.mutate()
                  }}
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              )}
            </div>
          </div>
        </div>
      </div>

      {formErr && (
        <div className="rounded-btn border border-red-200 bg-red-50 px-3 py-2 text-[12.5px] text-red-600">
          {formErr}
        </div>
      )}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        {/* left: chapters */}
        <div className="lg:col-span-2 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="h2">章节目录</h2>
            <div className="flex items-center gap-2">
              <span className="subtle">{course.chapters.length} 章</span>
              {isOwner && (
                <button className="btn-secondary btn-sm" onClick={() => setChapterForm({ open: true, title: '' })}>
                  <Plus className="h-3.5 w-3.5" /> 添加章节
                </button>
              )}
            </div>
          </div>

          {isOwner && chapterForm.open && (
            <div className="card card-pad">
              <div className="flex items-center gap-2">
                <input
                  className="input"
                  placeholder="章节名称"
                  value={chapterForm.title}
                  onChange={(e) => setChapterForm((s) => ({ ...s, title: e.target.value }))}
                />
                <button
                  className="btn-primary btn-sm"
                  disabled={addChapter.isPending}
                  onClick={() => {
                    if (chapterForm.title.trim().length < 2) {
                      setFormErr('章节名称至少 2 个字符')
                      return
                    }
                    addChapter.mutate(chapterForm.title.trim())
                  }}
                >
                  保存
                </button>
                <button className="btn-ghost btn-sm" onClick={() => setChapterForm({ open: false, title: '' })}>
                  取消
                </button>
              </div>
            </div>
          )}
          {course.chapters.map((ch) => {
            const open = expanded[ch.id] ?? true
            return (
              <div key={ch.id} className="card overflow-hidden">
                <div
                  className="flex w-full cursor-pointer items-center gap-2 px-4 py-3 hover:bg-slate-50/70"
                  onClick={() => setExpanded((s) => ({ ...s, [ch.id]: !open }))}
                >
                  {open ? <ChevronDown className="h-4 w-4 text-ink-soft" /> : <ChevronRight className="h-4 w-4 text-ink-soft" />}
                  <div className="min-w-0 flex-1">
                    <p className="text-[13.5px] font-medium text-ink">{ch.title}</p>
                    {ch.description && <p className="muted mt-0.5 text-[12px]">{ch.description}</p>}
                  </div>
                  <span className="subtle">{ch.knowledge_points.length} 个知识点</span>
                  {isOwner && (
                    <button
                      className="btn-ghost btn-sm px-1.5 text-danger"
                      title="删除章节"
                      onClick={(e) => {
                        e.stopPropagation()
                        if (window.confirm(`确定删除章节「${ch.title}」及其下知识点吗？`)) delChapter.mutate(ch.id)
                      }}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
                {open && (
                  <div className="border-t border-slate-100">
                    {ch.knowledge_points.map((kp) => {
                      const m = masteryMap.get(kp.id)
                      const level = m?.mastery_level || 'not_started'
                      return (
                        <div key={kp.id} className="flex items-center gap-2 border-b border-slate-50 px-4 py-3 last:border-b-0 hover:bg-slate-50">
                        <Link
                          to={`/tutor?course=${course.id}&kp=${kp.id}`}
                          className="flex min-w-0 flex-1 items-center gap-3"
                        >
                          <div
                            className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-[11px] font-medium ${
                              level === 'mastered'
                                ? 'bg-emerald-50 text-emerald-600'
                                : level === 'basic'
                                  ? 'bg-brand-50 text-brand-600'
                                  : level === 'needs_review'
                                    ? 'bg-amber-50 text-amber-600'
                                    : 'bg-slate-100 text-slate-400'
                            }`}
                          >
                            {level === 'mastered' ? <Check className="h-3.5 w-3.5" /> : kp.order_index}
                          </div>
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-[13px] font-medium text-ink">{kp.title}</p>
                            <p className="muted mt-0.5 line-clamp-1 text-[12px]">{kp.summary}</p>
                          </div>
                          <div className="hidden w-24 shrink-0 sm:block">
                            <ProgressBar value={m?.mastery_score || 0} />
                            <p className="subtle mt-1 text-right">{MASTERY_LABEL[level]}</p>
                          </div>
                          <ArrowRight className="h-4 w-4 shrink-0 text-ink-soft" />
                        </Link>
                        {isOwner && (
                          <button
                            className="btn-ghost btn-sm px-1.5 text-danger"
                            title="删除知识点"
                            onClick={() => {
                              if (window.confirm(`确定删除知识点「${kp.title}」及其题目吗？`)) delKp.mutate(kp.id)
                            }}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        )}
                        </div>
                      )
                    })}
                    {isOwner && (
                      <div className="px-4 py-2.5">
                        {kpForm?.chapterId === ch.id ? (
                          <div className="space-y-2 rounded-btn border border-slate-200 p-3">
                            <input
                              className="input"
                              placeholder="知识点名称"
                              value={kpForm.title}
                              onChange={(e) => setKpForm((f) => (f ? { ...f, title: e.target.value } : f))}
                            />
                            <input
                              className="input"
                              placeholder="一句话简介（可选）"
                              value={kpForm.summary}
                              onChange={(e) => setKpForm((f) => (f ? { ...f, summary: e.target.value } : f))}
                            />
                            <div className="flex gap-2">
                              <button
                                className="btn-primary btn-sm"
                                disabled={addKp.isPending}
                                onClick={() => {
                                  if (kpForm.title.trim().length < 2) {
                                    setFormErr('知识点名称至少 2 个字符')
                                    return
                                  }
                                  addKp.mutate({ ...kpForm, title: kpForm.title.trim(), summary: kpForm.summary.trim() })
                                }}
                              >
                                保存
                              </button>
                              <button className="btn-ghost btn-sm" onClick={() => setKpForm(null)}>
                                取消
                              </button>
                            </div>
                          </div>
                        ) : (
                          <button
                            className="btn-ghost btn-sm text-brand-600"
                            onClick={() => setKpForm({ chapterId: ch.id, title: '', summary: '' })}
                          >
                            <Plus className="h-3.5 w-3.5" /> 添加知识点
                          </button>
                        )}
                      </div>
                    )}
                    {ch.knowledge_points.length === 0 && !isOwner && (
                      <p className="px-4 py-3 text-[12.5px] text-ink-soft">本章节暂无知识点</p>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </div>

        {/* right: info */}
        <div className="space-y-4">
          <DocumentsPanel courseId={course.id} />

          <div className="card card-pad">
            <h3 className="h3 flex items-center gap-1.5">
              <Target className="h-4 w-4 text-brand-500" /> 学习目标
            </h3>
            <p className="muted mt-2 text-[12.5px] leading-relaxed">
              {course.objective || '通过对话式学习，理解并能够应用本课程的核心知识点，形成可迁移的能力。'}
            </p>
          </div>

          <div className="card card-pad">
            <h3 className="h3">课程知识点</h3>
            <div className="mt-3 space-y-1.5">
              {course.chapters.flatMap((ch) => ch.knowledge_points).map((kp) => (
                <div key={kp.id} className="space-y-1.5">
                  <div className="flex items-center justify-between gap-2 rounded-btn px-2.5 py-2 text-[12.5px] hover:bg-slate-50">
                    <Link to={`/tutor?course=${course.id}&kp=${kp.id}`} className="min-w-0 flex-1 truncate text-ink">
                      {kp.title}
                    </Link>
                    <Badge tone={kp.difficulty >= 4 ? 'amber' : 'gray'}>
                      难度 {kp.difficulty}
                    </Badge>
                    {isOwner && (
                      <button
                        className="btn-ghost btn-sm px-1.5 text-brand-600"
                        title="添加题目"
                        onClick={() =>
                          setQForm(
                            qForm?.kpId === kp.id ? null : { kpId: kp.id, prompt: '', reference: '' },
                          )
                        }
                      >
                        <Plus className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                  {isOwner && (
                    <div className="space-y-1 pl-5">
                      {kp.questions.map((qq) => (
                        <div key={qq.id} className="flex items-start gap-1.5 rounded-btn bg-slate-50 px-2 py-1.5 text-[11.5px] text-ink-muted">
                          <span className="min-w-0 flex-1 line-clamp-2">{qq.prompt}</span>
                          <button
                            className="shrink-0 text-danger"
                            title="删除题目"
                            onClick={() => {
                              if (window.confirm('确定删除该题目吗？')) delQuestion.mutate(qq.id)
                            }}
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </div>
                      ))}
                      {qForm?.kpId === kp.id && (
                        <div className="space-y-1.5 rounded-btn border border-slate-200 p-2">
                          <textarea
                            className="input min-h-[60px]"
                            placeholder="题目内容"
                            value={qForm.prompt}
                            onChange={(e) => setQForm((f) => (f ? { ...f, prompt: e.target.value } : f))}
                          />
                          <input
                            className="input"
                            placeholder="参考答案（可选）"
                            value={qForm.reference}
                            onChange={(e) => setQForm((f) => (f ? { ...f, reference: e.target.value } : f))}
                          />
                          <div className="flex gap-1.5">
                            <button
                              className="btn-primary btn-sm"
                              disabled={addQuestion.isPending}
                              onClick={() => {
                                if (qForm.prompt.trim().length < 3) {
                                  setFormErr('题目内容至少 3 个字符')
                                  return
                                }
                                addQuestion.mutate({
                                  kpId: qForm.kpId,
                                  prompt: qForm.prompt.trim(),
                                  reference: qForm.reference.trim(),
                                })
                              }}
                            >
                              保存
                            </button>
                            <button className="btn-ghost btn-sm" onClick={() => setQForm(null)}>
                              取消
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>

          <div className="card card-pad">
            <h3 className="h3">学习建议</h3>
            <ul className="mt-2 space-y-1.5 text-[12.5px] text-ink-muted">
              <li>· 回答问题时尽量说明「为什么」，AI 会更准确地判断你的理解程度。</li>
              <li>· 卡住时可以使用提示，但提示次数会计入评价。</li>
              <li>· 完成一个知识点后，可进入迁移题检验是否真正掌握。</li>
            </ul>
          </div>
        </div>
      </div>
    </div>
  )
}
