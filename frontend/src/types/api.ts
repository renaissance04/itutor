// Shared API types — mirror backend Pydantic schemas.

export type Role = 'student' | 'admin'

export interface User {
  id: string
  username: string
  email: string
  display_name: string
  avatar_url?: string | null
  role: Role
  is_active: boolean
  current_streak_days: number
  total_learning_seconds: number
  class_name?: string | null
  created_at?: string | null
}

export interface TokenResponse {
  access_token: string
  token_type: string
  expires_in: number
  user: User
}

export interface Question {
  id: string
  prompt: string
  question_type: string
  difficulty: number
  knowledge_point_id: string
  hint_l1?: string | null
  hint_l2?: string | null
  hint_l3?: string | null
  common_misconception?: string | null
}

export interface KnowledgePoint {
  id: string
  chapter_id: string
  title: string
  summary?: string | null
  content?: string | null
  learning_objective?: string | null
  difficulty: number
  estimated_minutes: number
  order_index: number
  key_concepts?: string | null
  questions: Question[]
}

export interface Chapter {
  id: string
  course_id: string
  title: string
  description?: string | null
  order_index: number
  knowledge_points: KnowledgePoint[]
}

export interface Course {
  id: string
  title: string
  slug: string
  description?: string | null
  cover_color: string
  cover_emoji: string
  level: string
  total_minutes: number
  class_name?: string | null
  published: boolean
  owner_teacher_id?: string | null
  created_at?: string | null
}

export interface CourseDetail extends Course {
  chapters: Chapter[]
  progress: number
  last_studied_at?: string | null
  knowledge_point_count: number
  objective?: string | null
}

export interface Session {
  id: string
  user_id: string
  course_id: string
  knowledge_point_id?: string | null
  task_id?: string | null
  status: 'active' | 'completed' | 'abandoned'
  goal?: string | null
  started_at: string
  ended_at?: string | null
  duration_seconds: number
  current_difficulty: number
  questions_asked: number
  questions_answered: number
  correct_count: number
  hint_count: number
  consecutive_errors: number
  hint_level_used: number
  progress_score: number
  current_question_id?: string | null
}

export type ScopeType = 'personal' | 'course' | 'knowledge_point'

export interface Citation {
  chunk_id: string
  document_id: string
  source: string
  heading_path?: string | null
  snippet: string
  score: number
  position?: Record<string, any> | null
  scope_type?: ScopeType | string
  scope_label?: string | null
  course_id?: string | null
  course_title?: string | null
  knowledge_point_title?: string | null
}

export interface RetrievalMeta {
  ok: boolean
  count?: number
  message?: string | null
  error_kind?: string | null
  scopes?: string[]
  scope_counts?: Record<string, number>
}

export interface Message {
  id: string
  session_id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  message_type: string
  question_id?: string | null
  hint_level: number
  difficulty: number
  meta?: Record<string, any> | null
  created_at: string
}

export interface SessionDetail extends Session {
  messages: Message[]
  course_title?: string | null
  knowledge_point_title?: string | null
  knowledge_point_objective?: string | null
}

export interface TeachingDecision {
  next_action: string
  reason: string
  hint_level: number
  next_question_type: string
  target_knowledge_point: string
  difficulty: number
  confidence: number
}

export interface Evaluation {
  id: string
  verdict: 'correct' | 'partial' | 'incorrect' | 'off_topic'
  is_correct: boolean
  error_type?: string | null
  is_independent: boolean
  hint_count: number
  explanation_quality: number
  dimensions_json?: Record<string, number> | null
  misconception?: string | null
  rationale: string
  evaluator: string
  question_prompt: string
  student_answer: string
  created_at: string
}

export interface TickResponse {
  evaluation?: Evaluation | null
  decision: TeachingDecision
  reply?: Message | null
  question?: Message | null
  session: Session
  mastery?: Mastery | null
  report?: Report | null
}

export interface Mastery {
  knowledge_point_id: string
  mastery_score: number
  mastery_level: 'not_started' | 'needs_review' | 'basic' | 'mastered' | string
  concept: number
  principle: number
  code: number
  application: number
  transfer: number
  attempt_count: number
  correct_count: number
  hint_dependency: number
  trend: string
  last_evaluated_at?: string | null
  knowledge_point_title?: string | null
}

export interface MasteryHistory {
  mastery_score: number
  mastery_level: string
  dimensions_json?: Record<string, number> | null
  created_at: string
}

export interface Report {
  id: string
  user_id: string
  session_id?: string | null
  course_id?: string | null
  title: string
  report_type: string
  duration_seconds: number
  questions_asked: number
  questions_answered: number
  correct_count: number
  hint_used: number
  summary?: string | null
  facts_json?: Record<string, any> | null
  rule_inference_json?: Record<string, any> | null
  ai_analysis_json?: Record<string, any> | null
  ai_suggestions_json?: Record<string, any> | null
  generated_at?: string | null
  created_at?: string | null
}

export interface Task {
  id: string
  user_id: string
  course_id: string
  knowledge_point_id?: string | null
  title: string
  description?: string | null
  status: string
  goal?: string | null
  target_mastery: number
  due_at?: string | null
  completed_at?: string | null
  estimated_minutes: number
  source: string
}

export interface Suggestion {
  title: string
  detail: string
  kind: 'review' | 'misconception' | 'transfer' | 'continue'
  knowledge_point_id?: string | null
}

export interface Dashboard {
  total_learning_seconds: number
  completed_tasks: number
  current_streak_days: number
  mastered_points: number
  total_points: number
  mastery_distribution: Record<string, number>
  weekly_trend: { date: string; minutes: number; questions: number }[]
  recent_sessions: any[]
  continue_learning: any[]
  suggestions: Suggestion[]
  recent_reports: any[]
  user: { id: string; display_name: string; role: Role; avatar_url?: string | null }
}

export interface Profile {
  total_learning_seconds: number
  session_count: number
  question_count: number
  correct_rate: number
  completed_tasks: number
  total_tasks: number
  activity: { date: string; minutes: number; sessions: number; questions: number }[]
  mastery: Mastery[]
  mastery_history: { knowledge_point_id: string; mastery_score: number; created_at: string; session_id?: string }[]
  misconceptions: { misconception: string; created_at: string }[]
  reports: { id: string; title: string; summary?: string | null; created_at: string }[]
}

export interface Preferences {
  preferred_difficulty: number
  preferred_style: string
  daily_goal_minutes: number
  hint_allowance: number
  show_explanations: boolean
}


// ---------- RAG documents / retrieval ----------
export interface DocumentItem {
  id: string
  filename: string
  scope_type?: ScopeType | string
  course_id?: string | null
  course_title?: string | null
  knowledge_point_id?: string | null
  knowledge_point_title?: string | null
  file_type: string
  file_size: number
  sha256: string
  status: 'uploaded' | 'parsing' | 'parsed' | 'indexing' | 'ready' | 'failed' | string
  parse_status: string
  embedding_status: string
  chunk_count: number
  embedding_model?: string | null
  embedding_dimensions?: number | null
  error_message?: string | null
  created_at?: string | null
  updated_at?: string | null
}

export interface DocumentChunkItem {
  id: string
  chunk_index: number
  content: string
  heading_path?: string | null
  chunk_type: string
  char_count: number
  paragraph_index: number
  source_position?: Record<string, any> | null
}

export interface DocumentDetail extends DocumentItem {
  chunks: DocumentChunkItem[]
}

export interface RetrievedChunk {
  chunk_id: string
  document_id: string
  source: string
  heading_path: string
  chunk_type: string
  snippet: string
  score: number
  position?: Record<string, any> | null
  scope_type?: ScopeType | string
  scope_label?: string | null
  course_title?: string | null
  knowledge_point_title?: string | null
}

export interface RetrievalSearchResult {
  query: string
  results: RetrievedChunk[]
  top_k: number
  min_score: number
  message?: string | null
  scopes?: string[]
  scope_counts?: Record<string, number>
}

export interface KnowledgeBaseSummary {
  document_count: number
  chunk_count: number
  ready_count: number
  processing_count: number
  failed_count: number
  status_counts: Record<string, number>
  scope_counts: Record<string, number>
  recent: DocumentItem[]
}

export interface EmbeddingServiceStatus {
  configured: boolean
  model: string
  dimensions?: number | null
}
