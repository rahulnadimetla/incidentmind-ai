import React from 'react'

export function SeverityBadge({ severity }: { severity: string }) {
  const styles: Record<string, string> = {
    critical: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
    high: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
    medium: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
    low: 'bg-slate-500/15 text-slate-300 border-slate-500/30',
  }
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-md text-xs font-medium border uppercase tracking-wider ${
        styles[severity] || styles.low
      }`}
    >
      {severity}
    </span>
  )
}

export function StatusBadge({ status }: { status: string }) {
  const styles: Record<string, string> = {
    open: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
    investigating: 'bg-indigo-500/15 text-indigo-300 border-indigo-500/30',
    awaiting_approval: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
    resolved: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
    closed: 'bg-slate-600/20 text-slate-300 border-slate-600/30',
  }
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-md text-xs font-medium border capitalize ${
        styles[status] || styles.open
      }`}
    >
      {status.replace('_', ' ')}
    </span>
  )
}

export function Card({
  children,
  className = '',
}: {
  children: React.ReactNode
  className?: string
}) {
  return (
    <div
      className={`bg-surface-900/90 border border-slate-800/80 rounded-xl shadow-sm ${className}`}
    >
      {children}
    </div>
  )
}
