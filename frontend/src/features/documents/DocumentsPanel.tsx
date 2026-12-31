import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Eye,
  FileText,
  Loader2,
  RefreshCw,
  Trash2,
  Upload,
} from 'lucide-react'
import { useRef, useState } from 'react'
import { Badge, EmptyState, Modal } from '@/components/ui'
import { formatDate } from '@/lib/utils'
import { errorMessage } from '@/services/api'
import { courseService, documentService, type DocumentUploadScope } from '@/services/learning'
import type { DocumentDetail, DocumentItem } from '@/types/api'

export const ACCEPT = '.txt,.md,.markdown,.docx'
export const MAX_MB = 20

export const STATUS_INFO: Record<string, { label: string; tone: 'green' | 'amber' | 'red' | 'gray' | 'brand' }> = {
  uploaded: { label: '已上传', tone: 'gray' },
  parsing: { label: '正在解析', tone: 'amber' },
  parsed: { label: '已解析', tone: 'gray' },
  indexing: { label: '正在生成向量', tone: 'amber' },
  ready: { label: '索引完成', tone: 'green' },
  failed: { label: '处理失败', tone: 'red' },
}

export const SCOPE_LABEL: Record<string, string> = {
  personal: '个人通用知识库',
  course: '课程知识库',
  knowledge_point: '知识点资料',
}

export const SCOPE_TONE: Record<string, 'brand' | 'green' | 'amber'> = {
  personal: 'brand',
  course: 'green',
  knowledge_point: 'amber',
}

const CHUNK_TYPE_LABEL: Record<string, string> = {
  paragraph: '段落',
  heading: '标题',
  list: '列表',
  code: '代码',
  table: '表格',
}

export function formatSize(bytes: number) {
  if (!bytes) return '0 B'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

export function validateFile(file: File): string | null {
  if (!/\.(txt|md|markdown|docx)$/i.test(file.name)) {
    return `「${file.name}」格式不支持：仅支持 TXT / Markdown / DOCX`
  }
  if (file.size === 0) {
    return `「${file.name}」是空文件，无法上传`
  }
  if (file.size > MAX_MB * 1024 * 1024) {
    return `「${file.name}」超过 ${MAX_MB}MB 上限`
  }
  return null
}

export function scopeText(doc: Pick<DocumentItem, 'scope_type' | 'course_title' | 'knowledge_point_title'>) {
  if (doc.scope_type === 'personal') return SCOPE_LABEL.personal
  if (doc.scope_type === 'knowledge_point') {
    const kp = doc.knowledge_point_title || '知识点'
    const course = doc.course_title ? `${doc.course_title} · ` : ''
    return `${SCOPE_LABEL.knowledge_point} · ${course}${kp}`
  }
  return doc.course_title ? `${SCOPE_LABEL.course} · ${doc.course_title}` : SCOPE_LABEL.course
}

export function ScopeBadge({
  doc,
}: {
  doc: Pick<DocumentItem, 'scope_type' | 'course_title' | 'knowledge_point_title'>
}) {
  const scope = doc.scope_type || 'course'
  return <Badge tone={SCOPE_TONE[scope] || 'gray'}>{scopeText(doc)}</Badge>
}

export function StatusBadge({ status }: { status: string }) {
  const st = STATUS_INFO[status] || { label: status, tone: 'gray' as const }
  return <Badge tone={st.tone}>{st.label}</Badge>
}

// ------------------------------------------------------------------ detail modal
export function DocumentDetailModal({
  docId,
  onClose,
}: {
  docId: string | null
  onClose: () => void
}) {
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['document-detail', docId],
    queryFn: () => documentService.detail(docId as string, true),
    enabled: !!docId,
  })
  const detail = data as DocumentDetail | undefined
  return (
    <Modal open={!!docId} title={detail ? `解析结果 · ${detail.filename}` : '解析结果'} onClose={onClose} width={760}>
      {isLoading ? (
        <div className="flex items-center gap-2 py-6 text-[12.5px] text-ink-muted">
          <Loader2 className="h-4 w-4 animate-spin" /> 加载中…
        </div>
      ) : isError ? (
        <div className="flex items-center justify-between gap-2 rounded-btn bg-red-50 px-2.5 py-2 text-[12px] text-red-600">
          <span>{errorMessage(error)}</span>
          <button className="btn-ghost btn-sm" onClick={() => refetch()}>
            <RefreshCw className="h-3.5 w-3.5" /> 重试
          </button>
        </div>
      ) : detail ? (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-[12.5px]">
            <p className="text-ink-muted">
              归属范围：<span className="text-ink">{scopeText(detail)}</span>
            </p>
            <p className="text-ink-muted">
              格式 / 大小：<span className="text-ink">{detail.file_type.toUpperCase()} · {formatSize(detail.file_size)}</span>
            </p>
            <p className="text-ink-muted">
              解析状态：<span className="text-ink">{detail.parse_status}</span>
            </p>
            <p className="text-ink-muted">
              索引状态：<span className="text-ink">{STATUS_INFO[detail.status]?.label || detail.status}</span>
            </p>
            <p className="text-ink-muted">
              分块数量：<span className="text-ink">{detail.chunk_count}</span>
            </p>
            <p className="text-ink-muted">
              向量模型：<span className="text-ink">{detail.embedding_model || '—'}{detail.embedding_dimensions ? ` · ${detail.embedding_dimensions} 维` : ''}</span>
            </p>
            <p className="text-ink-muted col-span-2">
              上传时间：<span className="text-ink">{detail.created_at ? formatDate(detail.created_at) : '—'}</span>
            </p>
          </div>
          {detail.error_message && (
            <p className="rounded-btn border border-red-200 bg-red-50 px-2.5 py-2 text-[12px] text-red-600">{detail.error_message}</p>
          )}
          <div>
            <p className="mb-2 text-[12.5px] font-semibold text-ink">分块内容（{detail.chunks.length}）</p>
            {detail.chunks.length === 0 ? (
              <p className="rounded-btn bg-slate-50 px-2.5 py-3 text-[12px] text-ink-soft">
                暂无分块（文档可能处理失败或尚未完成索引）。
              </p>
            ) : (
              <ul className="space-y-2">
                {detail.chunks.map((c) => {
                  const open = !!expanded[c.id]
                  return (
                    <li key={c.id} className="rounded-btn border border-slate-200 px-3 py-2">
                      <button
                        className="flex w-full items-center gap-1.5 text-left"
                        onClick={() => setExpanded((v) => ({ ...v, [c.id]: !open }))}
                      >
                        {open ? <ChevronDown className="h-3.5 w-3.5 text-ink-soft" /> : <ChevronRight className="h-3.5 w-3.5 text-ink-soft" />}
                        <span className="text-[12px] font-semibold text-brand-600">#{c.chunk_index}</span>
                        <Badge tone="gray">{CHUNK_TYPE_LABEL[c.chunk_type] || c.chunk_type}</Badge>
                        <span className="truncate text-[12px] text-ink-muted">{c.heading_path || '无标题路径'}</span>
                        <span className="ml-auto shrink-0 text-[11px] text-ink-soft">{c.char_count} 字</span>
                      </button>
                      {open && (
                        <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap rounded-btn bg-slate-50 px-2.5 py-2 text-[12px] leading-relaxed text-ink">
                          {c.content}
                        </pre>
                      )}
                    </li>
                  )
                })}
              </ul>
            )}
          </div>
        </div>
      ) : null}
    </Modal>
  )
}

// ------------------------------------------------------------------ course panel
export function DocumentsPanel({ courseId }: { courseId: string }) {
  const qc = useQueryClient()
  const inputRef = useRef<HTMLInputElement>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [viewId, setViewId] = useState<string | null>(null)
  const [scope, setScope] = useState<'course' | 'knowledge_point'>('course')
  const [kpId, setKpId] = useState<string>('')

  const { data: embeddingStatus } = useQuery({
    queryKey: ['embedding-status'],
    queryFn: () => documentService.embeddingStatus(),
    staleTime: 60_000,
  })

  const { data: docs, isLoading, isError, error: loadError, refetch } = useQuery({
    queryKey: ['documents', courseId],
    queryFn: () => documentService.list(courseId),
    enabled: !!courseId,
  })

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['documents', courseId] })
    qc.invalidateQueries({ queryKey: ['kb-summary'] })
  }

  const uploadMut = useMutation({
    mutationFn: async (files: File[]) => {
      const problems = files.map(validateFile).filter(Boolean) as string[]
      if (problems.length) throw new Error(problems[0])
      if (scope === 'knowledge_point' && !kpId) throw new Error('请先选择要关联的知识点')
      const uploadScope: DocumentUploadScope =
        scope === 'knowledge_point'
          ? { scope: 'knowledge_point', courseId, knowledgePointId: kpId }
          : { scope: 'course', courseId }
      const results: DocumentItem[] = []
      for (const file of files) {
        results.push(await documentService.upload(file, uploadScope))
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
          failed
            .map((d) => `「${d.filename}」处理失败：${d.error_message || '未知错误'}`)
            .join('；'),
        )
      }
      const ok = results.filter((d) => d.status !== 'failed')
      if (ok.length) {
        setNotice(`已上传 ${ok.length} 份资料：${ok.map((d) => `「${d.filename}」${d.chunk_count} 个分块`).join('、')}。`)
      }
      refresh()
    },
    onError: (e) => setError(errorMessage(e)),
    onSettled: () => {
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
      refresh()
    },
    onError: (e) => setError(errorMessage(e)),
    onSettled: () => setBusyId(null),
  })

  const pickFile = () => inputRef.current?.click()

  return (
    <div className="card card-pad space-y-3">
      <div className="flex items-start justify-between gap-2">
        <div>
          <h3 className="h3">课程资料（RAG）</h3>
          <p className="muted mt-1 text-[12px] leading-relaxed">
            上传你个人的课程资料（TXT / Markdown / DOCX），AI 教师会在回答时检索并引用相关内容。
            资料仅对你自己可见，课程公开不代表资料公开。
          </p>
        </div>
        <button className="btn-primary btn-sm shrink-0" disabled={uploadMut.isPending} onClick={pickFile}>
          {uploadMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
          {uploadMut.isPending ? '处理中…' : '上传资料'}
        </button>
        <input
          ref={inputRef}
          type="file"
          accept={ACCEPT}
          multiple
          className="hidden"
          onChange={(e) => {
            const files = Array.from(e.target.files || [])
            if (files.length) uploadMut.mutate(files)
          }}
        />
      </div>

      <div className="flex flex-wrap items-center gap-2 rounded-btn bg-slate-50 px-2.5 py-2 text-[12px]">
        <span className="text-ink-muted">归属范围</span>
        <select
          className="input h-7 w-auto py-0 text-[12px]"
          value={scope}
          onChange={(e) => setScope(e.target.value as 'course' | 'knowledge_point')}
        >
          <option value="course">课程知识库（本课程内检索）</option>
          <option value="knowledge_point">知识点资料（优先服务指定知识点）</option>
        </select>
        {scope === 'knowledge_point' && (
          <KnowledgePointSelect courseId={courseId} value={kpId} onChange={setKpId} />
        )}
      </div>

      {embeddingStatus && !embeddingStatus.configured && (
        <div className="flex items-start gap-1.5 rounded-btn border border-amber-200 bg-amber-50 px-2.5 py-2 text-[12px] text-amber-700">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>平台尚未配置向量化服务（Embedding），暂时无法上传或检索资料。请管理员在服务端配置 EMBEDDING_API_KEY / EMBEDDING_BASE_URL。</span>
        </div>
      )}
      {error && (
        <div className="rounded-btn border border-red-200 bg-red-50 px-2.5 py-2 text-[12px] text-red-600">{error}</div>
      )}
      {notice && (
        <div className="flex items-start gap-1.5 rounded-btn border border-emerald-200 bg-emerald-50 px-2.5 py-2 text-[12px] text-emerald-700">
          <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {isLoading ? (
        <div className="flex items-center gap-2 py-4 text-[12.5px] text-ink-muted">
          <Loader2 className="h-4 w-4 animate-spin" /> 加载中…
        </div>
      ) : isError ? (
        <div className="flex items-center justify-between gap-2 rounded-btn bg-red-50 px-2.5 py-2 text-[12px] text-red-600">
          <span>{errorMessage(loadError)}</span>
          <button className="btn-ghost btn-sm" onClick={() => refetch()}>
            <RefreshCw className="h-3 w-3" /> 重试
          </button>
        </div>
      ) : !docs || docs.length === 0 ? (
        <EmptyState
          icon={<FileText className="h-5 w-5" />}
          title="还没有上传学习资料"
          desc="支持 TXT / Markdown / DOCX；上传后自动解析、分块并生成向量，状态变为「索引完成」后 AI 教学即可引用。"
        />
      ) : (
        <ul className="space-y-2">
          {docs.map((doc) => (
            <DocumentRow
              key={doc.id}
              doc={doc}
              busy={busyId === doc.id}
              onView={() => setViewId(doc.id)}
              onReindex={() => reindexMut.mutate(doc)}
              onDelete={() => {
                if (window.confirm(`确定删除资料「${doc.filename}」吗？删除后无法再被检索。`)) {
                  deleteMut.mutate(doc)
                }
              }}
            />
          ))}
        </ul>
      )}
      <DocumentDetailModal docId={viewId} onClose={() => setViewId(null)} />
    </div>
  )
}

// ------------------------------------------------------------------ shared row
export function DocumentRow({
  doc,
  busy,
  onView,
  onReindex,
  onDelete,
  showScope = true,
}: {
  doc: DocumentItem
  busy?: boolean
  onView: () => void
  onReindex: () => void
  onDelete: () => void
  showScope?: boolean
}) {
  return (
    <li className="rounded-btn border border-slate-200 px-3 py-2">
      <div className="flex items-center gap-2">
        <FileText className="h-4 w-4 shrink-0 text-ink-soft" />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="truncate text-[13px] font-medium text-ink">{doc.filename}</span>
            <StatusBadge status={doc.status} />
            {showScope && <ScopeBadge doc={doc} />}
          </div>
          <p className="subtle mt-0.5 text-[11.5px]">
            {doc.file_type?.toUpperCase()} · {formatSize(doc.file_size)}
            {doc.created_at ? ` · ${formatDate(doc.created_at)}` : ''}
            {doc.status === 'ready' && ` · ${doc.chunk_count} 个分块`}
            {doc.embedding_model && ` · ${doc.embedding_model}`}
            {doc.embedding_dimensions ? ` · ${doc.embedding_dimensions} 维` : ''}
          </p>
        </div>
        {busy ? (
          <Loader2 className="h-4 w-4 animate-spin text-ink-soft" />
        ) : (
          <>
            <button className="btn-ghost btn-sm px-1.5" title="查看解析结果与分块" onClick={onView}>
              <Eye className="h-3.5 w-3.5" />
            </button>
            <button className="btn-ghost btn-sm px-1.5" title="重新建立索引" onClick={onReindex}>
              <RefreshCw className="h-3.5 w-3.5" />
            </button>
            <button className="btn-ghost btn-sm px-1.5 text-danger" title="删除资料" onClick={onDelete}>
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          </>
        )}
      </div>
      {doc.status === 'failed' && doc.error_message && (
        <p className="mt-1.5 rounded-btn bg-red-50 px-2 py-1 text-[11.5px] text-red-600">
          {doc.error_message}（可点击重新建立索引重试）
        </p>
      )}
    </li>
  )
}

// ------------------------------------------------------------------ kp picker
export function KnowledgePointSelect({
  courseId,
  value,
  onChange,
}: {
  courseId: string
  value: string
  onChange: (id: string) => void
}) {
  const { data: courses } = useQuery({
    queryKey: ['courses'],
    queryFn: () => courseService.list(),
    staleTime: 60_000,
  })
  const course = (courses || []).find((c) => c.id === courseId)
  const options: { id: string; label: string }[] = []
  for (const ch of course?.chapters || []) {
    for (const kp of ch.knowledge_points || []) {
      options.push({ id: kp.id, label: `${ch.title} / ${kp.title}` })
    }
  }
  return (
    <select
      className="input h-7 w-auto max-w-[240px] py-0 text-[12px]"
      value={value}
      onChange={(e) => onChange(e.target.value)}
    >
      <option value="">选择知识点…</option>
      {options.map((o) => (
        <option key={o.id} value={o.id}>
          {o.label}
        </option>
      ))}
    </select>
  )
}
