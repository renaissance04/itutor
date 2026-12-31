// Types local to the AI tutor workbench
export interface ChatItem {
  key: string
  role: 'user' | 'assistant'
  content: string
  message_type: string
  id?: string
  created_at?: string
  question_id?: string | null
  meta?: Record<string, any> | null
  pending?: boolean
  streaming?: boolean
}

export interface WorkbenchState {
  sessionId: string | null
  courseId: string | null
  kpId: string | null
  taskId: string | null
}
