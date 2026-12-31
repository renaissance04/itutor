import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export function formatDuration(seconds: number): string {
  if (!seconds || seconds < 0) return '0 分钟'
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = Math.floor(seconds % 60)
  if (h > 0) return `${h} 小时 ${m} 分钟`
  if (m > 0) return `${m} 分钟`
  return `${s} 秒`
}

export function formatShortDuration(seconds: number): string {
  const m = Math.round((seconds || 0) / 60)
  if (m >= 60) return `${(m / 60).toFixed(1)}h`
  return `${m}m`
}

export function formatDate(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '—'
  return `${d.getMonth() + 1}月${d.getDate()}日 ${String(d.getHours()).padStart(2, '0')}:${String(
    d.getMinutes(),
  ).padStart(2, '0')}`
}

export function formatDay(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return '—'
  return `${d.getMonth() + 1}月${d.getDate()}日`
}

export function relativeTime(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso).getTime()
  if (Number.isNaN(d)) return '—'
  const diff = Date.now() - d
  const min = Math.floor(diff / 60000)
  if (min < 1) return '刚刚'
  if (min < 60) return `${min} 分钟前`
  const h = Math.floor(min / 60)
  if (h < 24) return `${h} 小时前`
  const days = Math.floor(h / 24)
  if (days < 30) return `${days} 天前`
  return formatDay(iso)
}

export function todayLabel(): string {
  const d = new Date()
  const weekdays = ['星期日', '星期一', '星期二', '星期三', '星期四', '星期五', '星期六']
  return `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日 ${weekdays[d.getDay()]}`
}

export function greeting(): string {
  const h = new Date().getHours()
  if (h < 6) return '夜深了'
  if (h < 12) return '上午好'
  if (h < 14) return '中午好'
  if (h < 18) return '下午好'
  return '晚上好'
}

export const MASTERY_LABEL: Record<string, string> = {
  mastered: '已掌握',
  basic: '基本掌握',
  needs_review: '需要巩固',
  not_started: '尚未学习',
}

export const MASTERY_COLOR: Record<string, string> = {
  mastered: '#22A06B',
  basic: '#5267E8',
  needs_review: '#D99A2B',
  not_started: '#CBD5E1',
}

export const VERDICT_LABEL: Record<string, string> = {
  correct: '正确',
  partial: '部分正确',
  incorrect: '错误',
  off_topic: '偏离题意',
}

export const VERDICT_CLASS: Record<string, string> = {
  correct: 'badge-green',
  partial: 'badge-amber',
  incorrect: 'badge-red',
  off_topic: 'badge-gray',
}

export const ERROR_TYPE_LABEL: Record<string, string> = {
  concept: '概念错误',
  principle: '原理错误',
  logic: '逻辑错误',
  code: '代码错误',
  application: '应用错误',
  comprehension: '题意理解错误',
}

export const ACTION_LABEL: Record<string, string> = {
  ASK_FOLLOWUP: '追问',
  GIVE_HINT: '给出提示',
  EXPLAIN_CONCEPT: '概念解释',
  LOWER_DIFFICULTY: '降低难度',
  RAISE_DIFFICULTY: '提高难度',
  KNOWLEDGE_TRANSFER: '知识迁移',
  RETEST: '重新检验',
  FINISH_SESSION: '结束学习',
}

export const HINT_LEVEL_LABEL: Record<number, string> = {
  1: '方向提示',
  2: '关键概念提示',
  3: '部分解题步骤',
  4: '完整解释',
}

export const DIMENSION_LABEL: Record<string, string> = {
  concept: '概念理解',
  principle: '原理理解',
  code: '代码理解',
  application: '应用能力',
  transfer: '知识迁移',
}

export const DIMENSIONS = ['concept', 'principle', 'code', 'application', 'transfer'] as const

export function clip(text: string, max: number): string {
  if (!text) return ''
  return text.length > max ? `${text.slice(0, max)}…` : text
}
