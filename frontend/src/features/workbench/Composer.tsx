import { Eraser, Send, Square } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

export function Composer({
  disabled,
  generating,
  onSend,
  onStop,
  onHint,
  hintDisabled,
  hintLevel,
}: {
  disabled: boolean
  generating: boolean
  onSend: (text: string) => void
  onStop: () => void
  onHint: () => void
  hintDisabled?: boolean
  hintLevel?: number
}) {
  const [value, setValue] = useState('')
  const ref = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    const el = ref.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(180, el.scrollHeight)}px`
  }, [value])

  const submit = () => {
    const text = value.trim()
    if (!text || disabled || generating) return
    onSend(text)
    setValue('')
  }

  return (
    <div className="border-t border-slate-200/70 bg-white px-4 py-3">
      <div className="rounded-card border border-slate-200 bg-white focus-within:border-brand-300 focus-within:ring-2 focus-within:ring-brand-100">
        <textarea
          ref={ref}
          value={value}
          disabled={disabled}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              submit()
            }
          }}
          rows={2}
          placeholder={disabled ? '会话已结束，请开始新的学习' : '输入你的回答或想法…（Enter 发送，Shift+Enter 换行）'}
          className="block max-h-[180px] w-full resize-none rounded-t-card bg-transparent px-3.5 pt-2.5 pb-1 text-[13.5px] text-ink placeholder:text-ink-soft focus:outline-none disabled:opacity-60"
        />
        <div className="flex items-center justify-between gap-2 px-3 pb-2">
          <div className="flex items-center gap-1">
            <button
              className="btn-ghost btn-sm px-2"
              disabled={disabled || generating || hintDisabled}
              onClick={onHint}
              title="请求提示（会记录提示次数）"
            >
              提示 {hintLevel ? `L${hintLevel}` : ''}
            </button>
            <button
              className="btn-ghost btn-sm px-2"
              onClick={() => setValue('')}
              disabled={generating}
              title="清空输入"
            >
              <Eraser className="h-3.5 w-3.5" />
            </button>
          </div>
          <div className="flex items-center gap-1.5">
            {generating ? (
              <button className="btn-secondary btn-sm" onClick={onStop}>
                <Square className="h-3 w-3" /> 停止生成
              </button>
            ) : (
              <button className="btn-primary btn-sm" onClick={submit} disabled={disabled || !value.trim()}>
                <Send className="h-3.5 w-3.5" /> 发送
              </button>
            )}
          </div>
        </div>
      </div>
      <p className="mt-1.5 text-[11px] text-ink-soft">
        教学式提问会引导你自己得出结论；连续答错时系统会逐步给出提示并解释概念。
      </p>
    </div>
  )
}
