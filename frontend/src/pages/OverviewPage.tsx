import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { AlertTriangle, BrainCircuit, CheckCircle2, Flame, Layers } from 'lucide-react'
import { api } from '../api/client'
import type { OverviewAnalytics } from '../types'
import { Card, SeverityBadge, StatusBadge } from '../components/ui/Badges'

const SEVERITY_COLORS: Record<string, string> = {
  critical: '#f43f5e',
  high: '#f59e0b',
  medium: '#38bdf8',
  low: '#94a3b8',
}

export function OverviewPage() {
  const [data, setData] = useState<OverviewAnalytics | null>(null)
  const [error, setError] = useState<string | null>(null)
  const navigate = useNavigate()

  const loadOverview = () => {
    api
      .getOverview()
      .then(setData)
      .catch((err: Error) => setError(err.message))
  }

  useEffect(() => {
    loadOverview()
    const onFocus = () => loadOverview()
    window.addEventListener('focus', onFocus)
    return () => window.removeEventListener('focus', onFocus)
  }, [])

  if (error) {
    return (
      <Card className="p-6 border-rose-500/40 text-rose-300">
        Failed to load overview analytics: {error}
      </Card>
    )
  }

  if (!data) {
    return <div className="text-slate-400 text-sm">Loading enterprise telemetry...</div>
  }

  const kpis = [
    {
      label: 'Total Incidents',
      value: data.total_incidents,
      icon: Layers,
      accent: 'text-indigo-300 bg-indigo-500/15 border-indigo-500/30',
    },
    {
      label: 'Critical Incidents',
      value: data.critical_incidents,
      icon: Flame,
      accent: 'text-rose-300 bg-rose-500/15 border-rose-500/30',
    },
    {
      label: 'Resolved Incidents',
      value: data.resolved_incidents,
      icon: CheckCircle2,
      accent: 'text-emerald-300 bg-emerald-500/15 border-emerald-500/30',
    },
    {
      label: 'Verified Hindsight Learnings',
      value: data.verified_learnings_count,
      icon: BrainCircuit,
      accent: 'text-cyan-300 bg-cyan-500/15 border-cyan-500/30',
    },
  ]

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">Incident Intelligence Overview</h1>
          <p className="text-sm text-slate-400 mt-1">
            Persistent operational learning powered by Hindsight Memory &amp; Band AI multi-agent collaboration
          </p>
        </div>
        <button
          onClick={() => navigate('/incidents')}
          className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-sm font-medium text-white transition-colors"
        >
          + Submit Incident
        </button>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {kpis.map(({ label, value, icon: Icon, accent }) => (
          <Card key={label} className="p-5 flex items-center justify-between">
            <div>
              <div className="text-xs font-medium text-slate-400 uppercase tracking-wider">{label}</div>
              <div className="text-3xl font-bold text-white mt-2">{value}</div>
            </div>
            <div className={`h-11 w-11 rounded-xl border flex items-center justify-center ${accent}`}>
              <Icon className="h-5 w-5" />
            </div>
          </Card>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card className="p-5">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-sm font-semibold text-slate-200">Incidents by Severity</h2>
            <span className="text-xs text-slate-400">Live PostgreSQL / SQLite store</span>
          </div>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.severity_breakdown}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="name" stroke="#94a3b8" fontSize={12} />
                <YAxis stroke="#94a3b8" fontSize={12} allowDecimals={false} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#0d111a',
                    borderColor: '#334155',
                    borderRadius: '8px',
                  }}
                />
                <Bar dataKey="count" radius={[6, 6, 0, 0]}>
                  {data.severity_breakdown.map((entry) => (
                    <Cell key={entry.key} fill={SEVERITY_COLORS[entry.key] || '#6366f1'} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>

        <Card className="p-5">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-sm font-semibold text-slate-200">
              Confidence Comparison: Without vs. With Hindsight (%)
            </h2>
            <span className="text-xs text-slate-400">Actual investigation runs</span>
          </div>
          {data.confidence_comparison.length === 0 ? (
            <div className="h-64 flex flex-col items-center justify-center text-slate-400 text-sm text-center px-6">
              <AlertTriangle className="h-6 w-6 text-amber-400 mb-2" />
              Run a Memory Impact Comparison to view real Mode A vs. Mode B confidence differences.
            </div>
          ) : (
            <div>
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.confidence_comparison}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                    <XAxis dataKey="incident" stroke="#94a3b8" fontSize={12} />
                    <YAxis stroke="#94a3b8" fontSize={12} domain={[0, 100]} />
                    <Tooltip
                      formatter={(value: number | string | Array<number | string> | null | undefined) =>
                        value === null || value === undefined ? 'N/A' : `${value}%`
                      }
                      contentStyle={{
                        backgroundColor: '#0d111a',
                        borderColor: '#334155',
                        borderRadius: '8px',
                      }}
                    />
                    <Legend />
                    <Bar dataKey="without_memory" name="Mode A: No Memory" fill="#64748b" radius={[4, 4, 0, 0]} />
                    <Bar dataKey="with_memory" name="Mode B: Hindsight" fill="#6366f1" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
              {data.confidence_comparison.some(
                (c) => c.without_memory === null || c.with_memory === null,
              ) && (
                <div className="mt-2 flex flex-wrap gap-2 text-[11px] text-slate-400 font-mono">
                  {data.confidence_comparison.map((c) => (
                    <span
                      key={c.incident}
                      className="px-2 py-0.5 rounded bg-surface-950 border border-slate-800"
                    >
                      {c.incident}: Mode A {c.without_memory === null ? 'N/A' : `${c.without_memory}%`} · Mode B{' '}
                      {c.with_memory === null ? 'N/A' : `${c.with_memory}%`}
                    </span>
                  ))}
                </div>
              )}
            </div>
          )}
        </Card>
      </div>

      <Card className="overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-800/80 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-200">Recent Incident History</h2>
          <button
            onClick={() => navigate('/incidents')}
            className="text-xs text-indigo-400 hover:text-indigo-300"
          >
            View all incidents →
          </button>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="bg-surface-950/60 text-xs uppercase text-slate-400">
              <tr>
                <th className="px-5 py-3">Code</th>
                <th className="px-5 py-3">Title</th>
                <th className="px-5 py-3">Service</th>
                <th className="px-5 py-3">Severity</th>
                <th className="px-5 py-3">Status</th>
                <th className="px-5 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {data.recent_incidents.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-5 py-8 text-center text-slate-400">
                    No incidents recorded yet. Submit an incident to begin investigating.
                  </td>
                </tr>
              ) : (
                data.recent_incidents.map((inc) => (
                  <tr key={inc.id} className="hover:bg-surface-850/60 transition-colors">
                    <td className="px-5 py-3 font-mono text-xs text-indigo-300">{inc.incident_code}</td>
                    <td className="px-5 py-3 font-medium text-slate-200">{inc.title}</td>
                    <td className="px-5 py-3 text-slate-300">{inc.service_name}</td>
                    <td className="px-5 py-3">
                      <SeverityBadge severity={inc.severity} />
                    </td>
                    <td className="px-5 py-3">
                      <StatusBadge status={inc.status} />
                    </td>
                    <td className="px-5 py-3 text-right">
                      <button
                        onClick={() => navigate(`/workspace?incidentId=${inc.id}`)}
                        className="text-xs px-3 py-1.5 rounded-md bg-surface-800 hover:bg-indigo-600 text-slate-200 transition-colors"
                      >
                        Investigate
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  )
}
