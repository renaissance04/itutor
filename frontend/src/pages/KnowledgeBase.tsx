import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Database,
  FileText,
  Layers,
  Loader2,
  RefreshCw,
  Trash2,
  Upload,
  XCircle,
} from 'lucide-react'
import { useMemo, useRef, useState } from 'react'
import { PageHeader } from '@/components/PageHeader'
import { Badge, EmptyState, StatCard } from '@/components/ui'
import {
  ACCEPT,
  DocumentDetailModal,
  DocumentRow,
  KnowledgePointSelect,
  MAX_MB,
  SCOPE_LABEL,
  ScopeBadge,
  StatusBadge,
  formatSize,
  validateFile,
} from '@/features/documents/DocumentsPanel'
import { errorMessage } from '@/services/api'
import { courseService, documentService, type DocumentUploadScope } from '@/services/learning'
import type { DocumentItem } from '@/types/api'

type ScopeChoice = 'personal' | 'course' | 'knowledge_point'

const FILTERS: { key: string; label: string }[] = [
  { key: 'all', label: '全部' },
  { key: 'personal', label: '个人通用' },
  { key: 'course', label: '课程' },
  { key: 'knowledge_point', label: '知识点' },
]

export default function KnowledgeBase() {
  const qc = useQueryClient()
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragOver, setDragOver] = useState(false)
  const [scope, setScope] = useState<ScopeChoice>('personal')
  const [courseId, setCourseId] = useState('')
  const [kpId, setKpId] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [viewId, setViewId] = useState<string | null>(null)
  const [filter, setFilter] = useState('all')
  const [uploadingLabel, setUploadingLabel] = useState<string | null>(null)

  const { data: summary } = useQuery({
    queryKey: ['kb-summary'],
    queryFn: () => documentService.summary(),
  })
  const { data: embeddingStatus } = useQuery({
    queryKey: ['embedding-status'],
    queryFn: () => documentService.embeddingStatus(),
    staleTime: 60_000,
  })
  const { data: docs, isLoading, isError, error: loadError, refetch } = useQuery({
    queryKey: ['documents', 'all'],
    queryFn: () => documentService.list(),
  })
  const { data: courses } = useQuery({
    queryKey: ['courses'],
    queryFn: () => courseService.list(),
    staleTime: 60_000,
  })

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['documents'] })
    qc.invalidateQueries({ queryKey: ['kb-summary'] })
  }

  const filtered = useMemo(() => {
    const list = docs || []
    if (filter === 'all') return list
    return list.filter((d) => (d.scope_type || 'course') === filter)
  }, [docs, filter])

  const uploadMut = useMutation({
    mutationFn: async (files: File[]) => {
      const problems = files.map(validateFile).filter(Boolean) as string[]
      if (problems.length) throw new Error(problems[0])
      if (scope !== 'personal' && !courseId) throw new Error('请先选择要关联的课程')
      if (scope === 'knowledge_point' && !kpId) throw new Error('请先选择要关联的知识点')
      const uploadScope: DocumentUploadScope =
        scope === 'personal'
          ? { scope: 'personal' }
          : scope === 'course'
            ? { scope: 'course', courseId }
            : { scope: 'knowledge_point', courseId, knowledgePointId: kpId }
      const results: DocumentItem[] = []
      for (let i = 0; i < files.length; i++) {
        setUploadingLabel(`正在处理 ${i + 1}/${files.length}：${files[i].name}`)
        results.push(await documentService.upload(files[i], uploadScope))
      }
      return results
    },
    onMutate: () => {
      setError(null)
      setNotice(null)
    },
    onSuccess: (results) => {
      const failed = results.filter((d) => d.status === 'failed')
      if (failed.length) {
        setError(
          failed.map((d) => `「${d.filename}」处理失败：${d.error_message || '未知错误'}`).join('；'),
        )
      }
      const ok = results.filter((d) => d.status !== 'failed')
      if (ok.length) {
        setNotice(
          `已上传并完成索引 ${ok.length} 份资料：${ok.map((d) => `「${d.filename}」${d.chunk_count} 个分块`).join('、')}。`,
        )
      }
      refresh()
    },
    onError: (e) => setError(errorMessage(e)),
    onSettled: () => {
      setUploadingLabel(null)
      if (inputRef.current) inputRef.current.value = ''
    },
  })

  const reindexMut = useMutation({
    mutationFn: (doc: DocumentItem) => {
      setBusyId(doc.id)
      return documentService.reindex(doc.id)
    },
    onSuccess: (doc) => {
      if (doc.status === 'failed') {
        setError(`「${doc.filename}」重建失败：${doc.error_message || '未知错误'}`)
      } else {
        setNotice(`「${doc.filename}」已重建索引（${doc.chunk_count} 个分块）。`)
      }
      refresh()
    },
    onError: (e) => setError(errorMessage(e)),
    onSettled: () => setBusyId(null),
  })

  const deleteMut = useMutation({
    mutationFn: (doc: DocumentItem) => {
      setBusyId(doc.id)
      return documentService.remove(doc.id)
    },
    onSuccess: () => {
      setError(null)
      setNotice('资料已删除，关联分块与向量同步清除。')
      refresh()
    },
    onError: (e) => setError(errorMessage(e)),
    onSettled: () => setBusyId(null),
  })

  const handleFiles = (files: File[]) => {
    if (files.length) uploadMut.mutate(files)
  }

  const pending = uploadMut.isPending
  const recent = summary?.recent || []
  const s = summary

  return (
    <div className="space-y-5">
      <PageHeader
        title="我的知识库"
        desc="上传学习资料，平台自动完成解析、清洗、分块、向量化与索引；AI 教师会在学习时检索并引用你的资料。"
        action={
          <button className="btn-primary btn-sm" onClick={() => refetch()} title="刷新">
            <RefreshCw className="h-3.5 w-3.5" /> 刷新
          </button>
        }
      />

      {/* summary stats */}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <StatCard icon={<FileText className="h-4 w-4" />} label="文档总数" value={String(s?.document_count ?? '—')} />
        <StatCard icon={<Layers className="h-4 w-4" />} label="Chunk 总数" value={String(s?.chunk_count ?? '—')} />
        <StatCard icon={<CheckCircle2 className="h-4 w-4" />} label="已完成索引" value={String(s?.ready_count ?? '—')} />
        <StatCard icon={<Clock className="h-4 w-4" />} label="处理中" value={String(s?.processing_count ?? '—')} />
        <StatCard icon={<XCircle className="h-4 w-4" />} label="失败" value={String(s?.failed_count ?? '—')} />
      </div>

      {embeddingStatus && !embeddingStatus.configured && (
        <div className="flex items-start gap-1.5 rounded-btn border border-amber-200 bg-amber-50 px-3 py-2 text-[12px] text-amber-700">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>平台尚未配置向量化服务（Embedding），暂时无法上传或检索资料。</span>
        </div>
      )}
      {error && (
        <div className="rounded-btn border border-red-200 bg-red-50 px-3 py-2 text-[12px] text-red-600">{error}</div>
      )}
      {notice && (
        <div className="flex items-start gap-1.5 rounded-btn border border-emerald-200 bg-emerald-50 px-3 py-2 text-[12px] text-emerald-700">
          <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-3">
        {/* upload */}
        <div className="card card-pad space-y-3 lg:col-span-2">
          <div>
            <h3 className="h3">上传资料</h3>
            <p className="muted mt-1 text-[12px]">
              支持 TXT / Markdown / DOCX，单文件不超过 {MAX_MB}MB；可多选或直接拖拽文件到下方区域。
              默认进入「个人通用知识库」，可跨课程检索。
            </p>
          </div>
          <div
            className={`flex flex-col items-center justify-center gap-2 rounded-card border-2 border-dashed px-4 py-7 text-center transition-colors ${
              dragOver ? 'border-brand-400 bg-brand-50/60' : 'border-slate-200 bg-slate-50/60'
            }`}
            onDragOver={(e) => {
              e.preventDefault()
              setDragOver(true)
            }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(e) => {
              e.preventDefault()
              setDragOver(false)
              handleFiles(Array.from(e.dataTransfer.files || []))
            }}
          >
            <Upload className="h-6 w-6 text-brand-500" />
            <p className="text-[13px] text-ink">拖拽文件到此处，或</p>
            <button className="btn-primary btn-sm" disabled={pending} onClick={() => inputRef.current?.click()}>
              {pending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
              {pending ? '上传处理中…' : '选择文件（可多选）'}
            </button>
            <input
              ref={inputRef}
              type="file"
              accept={ACCEPT}
              multiple
              className="hidden"
              onChange={(e) => handleFiles(Array.from(e.target.files || []))}
            />
            {uploadingLabel && <p className="text-[12px] text-ink-muted">{uploadingLabel}</p>}
          </div>

          <div className="space-y-2 rounded-btn bg-slate-50 px-3 py-2.5">
            <p className="text-[12px] font-medium text-ink">资料作用域</p>
            <div className="flex flex-wrap items-center gap-2 text-[12px]">
              <select
                className="input h-8 w-auto py-0 text-[12px]"
                value={scope}
                onChange={(e) => setScope(e.target.value as ScopeChoice)}
                disabled={pending}
              >
                <option value="personal">个人通用知识库（默认，不关联课程）</option>
                <option value="course">课程知识库（关联到指定课程）</option>
                <option value="knowledge_point">知识点资料（关联到具体知识点）</option>
              </select>
              {scope !== 'personal' && (
                <select
                  className="input h-8 w-auto max-w-[220px] py-0 text-[12px]"
                  value={courseId}
                  onChange={(e) => {
                    setCourseId(e.target.value)
                    setKpId('')
                  }}
                  disabled={pending}
                >
                  <option value="">选择课程…</option>
                  {(courses || []).map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.title}
                    </option>
                  ))}
                </select>
              )}
              {scope === 'knowledge_point' && courseId && (
                <KnowledgePointSelect courseId={courseId} value={kpId} onChange={setKpId} />
              )}
            </div>
            <p className="text-[11.5px] leading-relaxed text-ink-soft">
              {scope === 'personal' && '归你个人所有，可在你学习的任意课程中被 AI 教师检索，不依赖任何课程。'}
              {scope === 'course' && '仅在所选课程范围内参与检索；课程公开不代表资料公开。'}
              {scope === 'knowledge_point' && '优先服务所选知识点的学习，并遵循知识点继承规则参与章节/课程级检索。'}
            </p>
          </div>
        </div>

        {/* recent */}
        <div className="card card-pad space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="h3">最近上传</h3>
            <Database className="h-4 w-4 text-ink-soft" />
          </div>
          {recent.length === 0 ? (
            <p className="rounded-btn bg-slate-50 px-2.5 py-3 text-[12px] text-ink-soft">还没有上传任何资料。</p>
          ) : (
            <ul className="space-y-2">
              {recent.map((d) => (
                <li key={d.id} className="rounded-btn border border-slate-200 px-2.5 py-2">
                  <div className="flex items-center gap-1.5">
                    <span className="truncate text-[12.5px] font-medium text-ink">{d.filename}</span>
                    <StatusBadge status={d.status} />
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-1.5">
                    <ScopeBadge doc={d} />
                    <span className="text-[11px] text-ink-soft">
                      {formatSize(d.file_size)}
                      {d.status === 'ready' && ` · ${d.chunk_count} 个分块`}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {/* documents */}
      <div className="card card-pad space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="h3">文档管理</h3>
            <p className="muted mt-1 text-[12px]">
              每份资料都展示归属范围、分块数量与索引状态；可查看解析结果和分块内容、重新建立索引或删除。
            </p>
          </div>
          <div className="flex items-center gap-1 rounded-btn bg-slate-100 p-0.5">
            {FILTERS.map((f) => (
              <button
                key={f.key}
                className={`rounded-btn px-2.5 py-1 text-[12px] font-medium transition-colors ${
                  filter === f.key ? 'bg-white text-brand-700 shadow-sm' : 'text-ink-muted hover:text-ink'
                }`}
                onClick={() => setFilter(f.key)}
              >
                {f.label}
              </button>
            ))}
          </div>
        </div>

        {isLoading ? (
          <div className="flex items-center gap-2 py-6 text-[12.5px] text-ink-muted">
            <Loader2 className="h-4 w-4 animate-spin" /> 加载中…
          </div>
        ) : isError ? (
          <div className="flex items-center justify-between gap-2 rounded-btn bg-red-50 px-2.5 py-2 text-[12px] text-red-600">
            <span>{errorMessage(loadError)}</span>
            <button className="btn-ghost btn-sm" onClick={() => refetch()}>
              <RefreshCw className="h-3 w-3" /> 重试
            </button>
          </div>
        ) : filtered.length === 0 ? (
          <EmptyState
            icon={<FileText className="h-5 w-5" />}
            title={filter === 'all' ? '知识库还是空的' : '该作用域下暂无资料'}
            desc="上传 TXT / Markdown / DOCX 文件，系统会自动完成解析、分块、向量化并建立索引。"
          />
        ) : (
          <ul className="space-y-2">
            {filtered.map((doc) => (
              <DocumentRow
                key={doc.id}
                doc={doc}
                busy={busyId === doc.id}
                onView={() => setViewId(doc.id)}
                onReindex={() => reindexMut.mutate(doc)}
                onDelete={() => {
                  if (window.confirm(`确定删除资料「${doc.filename}」吗？删除后分块与向量会同步清除，无法再被检索。`)) {
                    deleteMut.mutate(doc)
                  }
                }}
              />
            ))}
          </ul>
        )}
      </div>

      <DocumentDetailModal docId={viewId} onClose={() => setViewId(null)} />
    </div>
  )
}
