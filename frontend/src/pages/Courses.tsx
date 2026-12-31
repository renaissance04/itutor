import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, BookOpen, Clock, Layers, Plus, Search, X } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { PageHeader } from '@/components/PageHeader'
import { Badge, EmptyState, ErrorState, PageLoader, ProgressBar } from '@/components/ui'
import { formatDay } from '@/lib/utils'
import { errorMessage } from '@/services/api'
import { courseService } from '@/services/learning'

const LEVEL_LABEL: Record<string, string> = {
  beginner: '入门',
  intermediate: '进阶',
  advanced: '高级',
}

export default function Courses() {
  const [q, setQ] = useState('')
  const [creating, setCreating] = useState(false)
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [level, setLevel] = useState('beginner')
  const [err, setErr] = useState<string | null>(null)
  const navigate = useNavigate()
  const qc = useQueryClient()

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['courses'],
    queryFn: () => courseService.list(),
  })

  const createMut = useMutation({
    mutationFn: (payload: Record<string, unknown>) => courseService.create(payload),
    onSuccess: (created: any) => {
      qc.invalidateQueries({ queryKey: ['courses'] })
      setCreating(false)
      if (created?.id) navigate(`/courses/${created.id}`)
    },
    onError: (e) => setErr(errorMessage(e)),
  })

  const filtered = useMemo(() => {
    if (!data) return []
    const kw = q.trim().toLowerCase()
    if (!kw) return data
    return data.filter(
      (c) =>
        c.title.toLowerCase().includes(kw) ||
        (c.description || '').toLowerCase().includes(kw) ||
        c.chapters.some((ch) =>
          ch.knowledge_points.some((kp) => kp.title.toLowerCase().includes(kw)),
        ),
    )
  }, [data, q])

  if (isLoading) return <PageLoader />
  if (isError) return <ErrorState message={errorMessage(error)} onRetry={() => refetch()} />

  const submitCreate = () => {
    setErr(null)
    if (title.trim().length < 2) {
      setErr('课程名称至少 2 个字符')
      return
    }
    createMut.mutate({ title: title.trim(), description: description.trim(), level })
  }

  return (
    <div>
      <PageHeader
        title="课程中心"
        desc="选择一门课程，进入知识点开始与 AI 教师对话学习；也可以创建自己的学习课程"
        action={
          <div className="flex items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-soft" />
              <input
                className="input w-56 pl-8"
                placeholder="搜索课程或知识点"
                value={q}
                onChange={(e) => setQ(e.target.value)}
              />
            </div>
            <button className="btn-primary" onClick={() => setCreating(true)}>
              <Plus className="h-4 w-4" /> 新建课程
            </button>
          </div>
        }
      />

      {creating && (
        <div className="card card-pad mb-5">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="h3">新建课程</h2>
            <button className="btn-ghost btn-sm" onClick={() => setCreating(false)}>
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <div>
              <label className="label">课程名称</label>
              <input
                className="input"
                placeholder="例如：Python 进阶笔记"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </div>
            <div>
              <label className="label">难度</label>
              <select className="input" value={level} onChange={(e) => setLevel(e.target.value)}>
                <option value="beginner">入门</option>
                <option value="intermediate">进阶</option>
                <option value="advanced">高级</option>
              </select>
            </div>
            <div className="md:col-span-2">
              <label className="label">课程简介</label>
              <input
                className="input"
                placeholder="用一句话说明这门课要学什么"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </div>
          </div>
          {err && <p className="mt-2 text-[12px] text-danger">{err}</p>}
          <div className="mt-3 flex gap-2">
            <button className="btn-primary" onClick={submitCreate} disabled={createMut.isPending}>
              {createMut.isPending ? '创建中…' : '创建'}
            </button>
            <button className="btn-secondary" onClick={() => setCreating(false)}>
              取消
            </button>
          </div>
        </div>
      )}

      {filtered.length === 0 ? (
        <div className="card">
          <EmptyState
            icon={<BookOpen className="h-6 w-6" />}
            title="没有找到课程"
            desc="尝试更换搜索关键词，或点击右上角「新建课程」创建自己的课程。"
          />
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-5 md:grid-cols-2 xl:grid-cols-3">
          {filtered.map((c) => {
            const kpCount = c.chapters.reduce((n, ch) => n + ch.knowledge_points.length, 0)
            return (
              <Link key={c.id} to={`/courses/${c.id}`} className="card group flex flex-col overflow-hidden transition-shadow hover:shadow-pop">
                <div
                  className="relative flex h-28 items-center justify-center overflow-hidden"
                  style={{ backgroundColor: c.cover_color }}
                >
                  <span className="text-[44px] drop-shadow-sm">{c.cover_emoji}</span>
                  <div className="absolute inset-0 bg-gradient-to-t from-black/15 to-transparent" />
                  <div className="absolute left-3 top-3 flex gap-1.5">
                    <span className="rounded-full bg-white/90 px-2 py-0.5 text-[11px] font-medium text-ink">
                      {LEVEL_LABEL[c.level] || c.level}
                    </span>
                    {!c.published && <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] text-amber-700">未发布</span>}
                  </div>
                </div>
                <div className="flex flex-1 flex-col p-4">
                  <div className="flex items-start justify-between gap-2">
                    <h3 className="h3 line-clamp-1">{c.title}</h3>
                    <ArrowRight className="h-4 w-4 shrink-0 text-ink-soft transition-transform group-hover:translate-x-0.5 group-hover:text-brand-500" />
                  </div>
                  <p className="muted mt-1.5 line-clamp-2 text-[12.5px] leading-relaxed">{c.description}</p>
                  <div className="mt-3 flex items-center gap-3 text-[11.5px] text-ink-soft">
                    <span className="inline-flex items-center gap-1">
                      <Layers className="h-3.5 w-3.5" /> {c.chapters.length} 章
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <BookOpen className="h-3.5 w-3.5" /> {kpCount} 个知识点
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <Clock className="h-3.5 w-3.5" /> {c.total_minutes} 分钟
                    </span>
                  </div>
                  <div className="mt-auto pt-4">
                    <div className="mb-1.5 flex items-center justify-between text-[12px]">
                      <span className="muted">学习进度</span>
                      <span className="font-medium text-ink">{Math.round(c.progress)}%</span>
                    </div>
                    <ProgressBar value={c.progress} />
                    <div className="mt-2 flex items-center justify-between">
                      <span className="subtle">
                        {c.last_studied_at ? `最近学习：${formatDay(c.last_studied_at)}` : '尚未开始'}
                      </span>
                      {c.class_name && <Badge tone="gray">{c.class_name}</Badge>}
                    </div>
                  </div>
                </div>
              </Link>
            )
          })}
        </div>
      )}
    </div>
  )
}
