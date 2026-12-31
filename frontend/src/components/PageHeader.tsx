import type { ReactNode } from 'react'

export function PageHeader({
  title,
  desc,
  action,
}: {
  title: string
  desc?: string
  action?: ReactNode
}) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="h1">{title}</h1>
        {desc && <p className="muted mt-1 text-[13px]">{desc}</p>}
      </div>
      {action}
    </div>
  )
}
