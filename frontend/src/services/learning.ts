import type {
  Chapter,
  Citation,
  CourseDetail,
  Dashboard,
  DocumentDetail,
  DocumentItem,
  EmbeddingServiceStatus,
  Evaluation,
  KnowledgeBaseSummary,
  KnowledgePoint,
  Mastery,
  MasteryHistory,
  Message,
  Preferences,
  Profile,
  Question,
  Report,
  Session,
  SessionDetail,
  RetrievalSearchResult,
  Task,
  TickResponse,
  TokenResponse,
  User,
} from '@/types/api'
import { api } from './api'

// ---------- auth ----------
export const authService = {
  login: (identifier: string, password: string) =>
    api.post<TokenResponse>('/auth/login', { identifier, password }),
  register: (payload: {
    username: string
    email: string
    password: string
    display_name: string
    role?: string
  }) => api.post<TokenResponse>('/auth/register', payload),
  me: () => api.get<User>('/auth/me'),
  updateMe: (payload: Partial<User>) => api.patch<User>('/auth/me', payload),
  changePassword: (current_password: string, new_password: string) =>
    api.post('/auth/change-password', { current_password, new_password }),
  forgotPassword: (identifier: string) => api.post('/auth/forgot-password', { identifier }),
  preferences: () => api.get<Preferences>('/auth/preferences'),
  updatePreferences: (payload: Partial<Preferences>) =>
    api.patch<Preferences>('/auth/preferences', payload),
}

// ---------- courses ----------
export const courseService = {
  list: () => api.get<CourseDetail[]>('/courses'),
  detail: (id: string) => api.get<CourseDetail>(`/courses/${id}`),
  create: (payload: Record<string, unknown>) => api.post('/courses', payload),
  update: (id: string, payload: Record<string, unknown>) => api.patch(`/courses/${id}`, payload),
  remove: (id: string) => api.delete(`/courses/${id}`),
  addChapter: (courseId: string, payload: Record<string, unknown>) =>
    api.post<Chapter>(`/courses/${courseId}/chapters`, payload),
  addKnowledgePoint: (payload: Record<string, unknown>) =>
    api.post<KnowledgePoint>('/courses/knowledge-points', payload),
  knowledgePoint: (id: string) => api.get<KnowledgePoint>(`/courses/knowledge-points/${id}`),
  addQuestion: (kpId: string, payload: Record<string, unknown>) =>
    api.post<Question>(`/courses/knowledge-points/${kpId}/questions`, payload),
  updateChapter: (id: string, payload: Record<string, unknown>) =>
    api.patch<Chapter>(`/courses/chapters/${id}`, payload),
  removeChapter: (id: string) => api.delete(`/courses/chapters/${id}`),
  updateKnowledgePoint: (id: string, payload: Record<string, unknown>) =>
    api.patch<KnowledgePoint>(`/courses/knowledge-points/${id}`, payload),
  removeKnowledgePoint: (id: string) => api.delete(`/courses/knowledge-points/${id}`),
  updateQuestion: (id: string, payload: Record<string, unknown>) =>
    api.patch<Question>(`/courses/questions/${id}`, payload),
  removeQuestion: (id: string) => api.delete(`/courses/questions/${id}`),
}

// ---------- sessions / tutoring ----------
export const sessionService = {
  list: () => api.get<Session[]>('/sessions'),
  start: (payload: { course_id: string; knowledge_point_id?: string; goal?: string; task_id?: string }) =>
    api.post<Session>('/sessions', payload),
  detail: (id: string) => api.get<SessionDetail>(`/sessions/${id}`),
  open: (id: string) => api.post<SessionDetail>(`/sessions/${id}/start`),
  answer: (id: string, content: string) =>
    api.post<TickResponse>(`/sessions/${id}/answer`, { content }),
  hint: (id: string, level?: number) => api.post<Message>(`/sessions/${id}/hint`, { level }),
  regenerate: (id: string) => api.post<Message>(`/sessions/${id}/regenerate`, {}),
  finish: (id: string) => api.post<{ session: Session; report: Report }>(`/sessions/${id}/finish`),
  evaluations: (id: string) => api.get<Evaluation[]>(`/sessions/${id}/evaluations`),
  report: (id: string) => api.get<Report>(`/sessions/${id}/report`),
  feedback: (messageId: string, useful: boolean, comment?: string) =>
    api.post(`/sessions/messages/${messageId}/feedback`, { useful, comment }),
}

// ---------- learning data ----------
export const learningService = {
  dashboard: () => api.get<Dashboard>('/dashboard'),
  mastery: () => api.get<Mastery[]>('/mastery'),
  masteryOf: (kpId: string) => api.get<Mastery>(`/mastery/${kpId}`),
  masteryHistory: (kpId: string) => api.get<MasteryHistory[]>(`/mastery/${kpId}/history`),
  reports: () => api.get<Report[]>('/reports'),
  report: (id: string) => api.get<Report>(`/reports/${id}`),
  analyzeReport: (id: string) => api.post<Report>(`/reports/${id}/analyze`),
  sessionReport: (sessionId: string) => api.get<Report>(`/sessions/${sessionId}/report`),
  analyzeSessionReport: (sessionId: string) => api.post<Report>(`/sessions/${sessionId}/report/analyze`),
  profile: (params?: { course_id?: string; days?: number }) => {
    const q = new URLSearchParams()
    if (params?.course_id) q.set('course_id', params.course_id)
    if (params?.days) q.set('days', String(params.days))
    const qs = q.toString()
    return api.get<Profile>(`/profile${qs ? `?${qs}` : ''}`)
  },
  tasks: () => api.get<Task[]>('/tasks'),
  completeTask: (id: string) => api.post<Task>(`/tasks/${id}/complete`),
  evidence: (kpId?: string) =>
    api.get<any[]>(`/evidence${kpId ? `?knowledge_point_id=${kpId}` : ''}`),
}

// ---------- per-account LLM API configuration (mandatory) ----------
export interface LLMConfig {
  configured: boolean
  verified: boolean
  provider?: string | null
  base_url?: string | null
  model?: string | null
  api_key_masked?: string | null
  configured_at?: string | null
  verified_at?: string | null
}

export interface LLMPreset {
  id: string
  label: string
  base_url: string
  model: string
  docs_url?: string
}

export interface LLMTestResult {
  ok: boolean
  detail: string
  model?: string | null
  error?: string
  error_kind?: string
  configured?: boolean
  verified?: boolean
}

export const llmConfigService = {
  get: () => api.get<LLMConfig>('/auth/llm'),
  presets: () => api.get<LLMPreset[]>('/auth/llm/presets'),
  save: (payload: { provider?: string; api_key?: string; base_url?: string; model?: string }) =>
    api.put<LLMConfig>('/auth/llm', payload),
  clear: () => api.delete('/auth/llm'),
  test: () => api.post<LLMTestResult>('/auth/llm/test'),
}


// ---------- personal knowledge base (RAG documents, user_id isolated) ----------
export interface DocumentUploadScope {
  /** personal = 个人通用知识库（默认，不关联课程）; course / knowledge_point 需传 courseId */
  scope?: 'personal' | 'course' | 'knowledge_point'
  courseId?: string
  knowledgePointId?: string
}

export const documentService = {
  list: (courseId?: string, scope?: string) => {
    const q = new URLSearchParams()
    if (courseId) q.set('course_id', courseId)
    if (scope) q.set('scope', scope)
    const qs = q.toString()
    return api.get<DocumentItem[]>(`/documents${qs ? `?${qs}` : ''}`)
  },
  summary: () => api.get<KnowledgeBaseSummary>('/documents/summary'),
  detail: (id: string, includeChunks = false) =>
    api.get<DocumentDetail>(`/documents/${id}${includeChunks ? '?include_chunks=true' : ''}`),
  upload: (file: File, scope: DocumentUploadScope = { scope: 'personal' }) => {
    const form = new FormData()
    form.append('file', file)
    if (scope.scope) form.append('scope_type', scope.scope)
    if (scope.courseId) form.append('course_id', scope.courseId)
    if (scope.knowledgePointId) form.append('knowledge_point_id', scope.knowledgePointId)
    return api.upload<DocumentItem>('/documents/upload', form)
  },
  remove: (id: string) => api.delete<{ ok: boolean; id: string }>(`/documents/${id}`),
  reindex: (id: string, scope: 'all' | 'parse' | 'embedding' = 'all') =>
    api.post<DocumentItem>(`/documents/${id}/reindex?scope=${scope}`, {}),
  reindexAll: () => api.post<{ queued: number; document_ids: string[] }>('/documents/reindex-all', {}),
  embeddingStatus: () => api.get<EmbeddingServiceStatus>('/documents/status'),
}

export const retrievalService = {
  search: (payload: {
    query: string
    course_id?: string
    knowledge_point_id?: string
    chapter_id?: string
    document_id?: string
    top_k?: number
    min_score?: number
    include_personal?: boolean
  }) => api.post<RetrievalSearchResult>('/retrieval/search', payload),
}

export type { Citation }
