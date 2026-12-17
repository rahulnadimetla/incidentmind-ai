import React from 'react'
import { NavLink } from 'react-router-dom'
import {
  Activity,
  Brain,
  FileText,
  GitCompare,
  LayoutDashboard,
  Network,
  RefreshCw,
  SearchCheck,
  ShieldAlert,
} from 'lucide-react'
import type { HealthStatus } from '../../types'

const NAV_ITEMS = [
  { to: '/', label: 'Overview', icon: LayoutDashboard },
  { to: '/incidents', label: 'Incident Management', icon: ShieldAlert },
  { to: '/workspace', label: 'Investigation Workspace', icon: SearchCheck },
  { to: '/memory', label: 'Hindsight Memory', icon: Brain },
  { to: '/agents', label: 'Agent Collaboration', icon: Network },
  { to: '/comparison', label: 'Memory Comparison', icon: GitCompare },
  { to: '/reports', label: 'Resolution Reports', icon: FileText },
]

function StatusDot({
  ok,
  configured = true,
  label,
  detail,
}: {
  ok: boolean
  configured?: boolean
  label: string
  detail?: string | null
}) {
  const stateLabel = ok ? 'Online' : configured ? 'Offline' : 'Setup Req'
  const dotColor = ok ? 'bg-emerald-400' : configured ? 'bg-rose-400' : 'bg-amber-400'
  const textColor = ok ? 'text-emerald-300' : configured ? 'text-rose-300' : 'text-amber-300'

  return (
    <div className="py-1" title={detail || undefined}>
      <div className="flex items-center justify-between text-xs">
        <span className="text-slate-400">{label}</span>
        <span className="inline-flex items-center gap-1.5 font-mono">
          <span className={`h-2 w-2 rounded-full ${dotColor}`} />
          <span className={textColor}>{stateLabel}</span>
        </span>
      </div>
      {!ok && detail && (
        <div className="mt-0.5 text-[10px] leading-tight text-slate-500 truncate">
          {detail}
        </div>
      )}
    </div>
  )
}

export function AppShell({
  health,
  onRefreshHealth,
  refreshingHealth = false,
  children,
}: {
  health: HealthStatus | null
  onRefreshHealth?: () => void
  refreshingHealth?: boolean
  children: React.ReactNode
}) {
  return (
    <div className="min-h-screen flex bg-surface-950 text-slate-100">
      <aside className="w-64 shrink-0 border-r border-slate-800/80 bg-surface-900 flex flex-col justify-between">
        <div>
          <div className="px-5 py-5 border-b border-slate-800/80 flex items-center gap-3">
            <div className="h-9 w-9 rounded-lg bg-indigo-500/20 border border-indigo-500/40 flex items-center justify-center text-indigo-300">
              <Activity className="h-5 w-5" />
            </div>
            <div>
              <div className="text-sm font-bold tracking-wide text-white">INCIDENTMIND</div>
              <div className="text-[11px] text-slate-400">Hindsight + Band AI</div>
            </div>
          </div>

          <nav className="p-3 space-y-1">
            {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
              <NavLink
                key={to}
                to={to}
                end={to === '/'}
                className={({ isActive }) =>
                  `flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors ${
                    isActive
                      ? 'bg-indigo-500/15 text-indigo-200 border border-indigo-500/30'
                      : 'text-slate-400 hover:text-slate-200 hover:bg-surface-800/60 border border-transparent'
                  }`
                }
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span>{label}</span>
              </NavLink>
            ))}
          </nav>
        </div>

        <div className="p-4 m-3 rounded-lg bg-surface-950/70 border border-slate-800/80">
          <div className="flex items-center justify-between mb-2">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              System Integrations
            </div>
            {onRefreshHealth && (
              <button
                type="button"
                onClick={onRefreshHealth}
                disabled={refreshingHealth}
                title="Refresh integration health"
                className="text-slate-400 hover:text-slate-200 disabled:opacity-50 transition-colors"
              >
                <RefreshCw className={`h-3 w-3 ${refreshingHealth ? 'animate-spin' : ''}`} />
              </button>
            )}
          </div>
          <StatusDot
            ok={Boolean(health?.database_connected)}
            configured={health !== null}
            label="Database"
          />
          <StatusDot
            ok={Boolean(health?.groq_configured)}
            configured={Boolean(health?.groq_configured)}
            label="Groq LLM"
          />
          <StatusDot
            ok={Boolean(health?.hindsight_reachable)}
            configured={Boolean(health?.hindsight_url)}
            label="Hindsight Memory"
            detail={
              health && !health.hindsight_reachable
                ? health.hindsight_error || `Server unreachable at ${health.hindsight_url}`
                : null
            }
          />
          <StatusDot
            ok={Boolean(health?.band_configured)}
            configured={Boolean(health?.band_configured)}
            label="Band AI (5 Agents)"
          />
        </div>
      </aside>

      <main className="flex-1 min-w-0 overflow-y-auto">
        <div className="max-w-7xl mx-auto px-6 py-6">{children}</div>
      </main>
    </div>
  )
}
