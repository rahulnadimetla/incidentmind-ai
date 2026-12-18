import React, { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { FileUp, PlusCircle, Search, Sparkles } from 'lucide-react'
import { api } from '../api/client'
import type { Incident, Severity } from '../types'
import { Card, SeverityBadge, StatusBadge } from '../components/ui/Badges'

const DEMO_SCENARIOS = [
  {
    label: 'Load Scenario 1: Pool Exhaustion',
    title: 'Database Connection Pool Exhaustion',
    service_name: 'Payment Service',
    environment: 'production',
    category: 'database',
    severity: 'critical' as Severity,
    description:
      'Payment checkout requests failing with 504 timeouts due to connection pool starvation.',
    raw_logs: `2026-12-15T14:22:01Z ERROR [payment-service] HikariPool-1 - Connection is not available, request timed out after 30000ms.
2026-12-15T14:22:01Z WARN  [payment-service] Active connections: 50/50, Idle: 0, Waiting threads: 142
2026-12-15T14:22:02Z ERROR [payment-service] Database connection pool exhausted. Connection timeout occurred.
2026-12-15T14:22:04Z WARN  [payment-service] Slow query detected (>28s) holding transaction lock on table settlement_batches`,
  },
  {
    label: 'Load Scenario 2: Connection Timeout',
    title: 'Database Connection Timeout',
    service_name: 'Payment Service',
    environment: 'production',
    category: 'database',
    severity: 'critical' as Severity,
    description:
      'Database connection timeout during payment processing affecting merchant webhooks.',
    raw_logs: `2026-12-16T21:10:14Z ERROR [payment-service] Database connection timeout during payment processing (waited 30002ms).
2026-12-16T21:10:14Z ERROR [payment-service] Failed to acquire DB connection from pool during POST /v2/payments/authorize
2026-12-16T21:10:15Z WARN  [payment-service] Thread pool payment-exec-pool blocked on JDBC acquire; pending queue=96
2026-12-16T21:10:16Z WARN  [db-proxy] Connection churn spike on primary-pg-01; long-running uncommitted transactions detected on settlement_batches`,
  },
]

export function IncidentsPage() {
  const [incidents, setIncidents] = useState<Incident[]>([])
  const [search, setSearch] = useState('')
  const [severityFilter, setSeverityFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [loading, setLoading] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [logFile, setLogFile] = useState<File | null>(null)

  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [serviceName, setServiceName] = useState('Payment Service')
  const [environment, setEnvironment] = useState('production')
  const [category, setCategory] = useState('database')
  const [severity, setSeverity] = useState<Severity>('critical')
  const [rawLogs, setRawLogs] = useState('')

  const navigate = useNavigate()

  const loadIncidents = async () => {
    setLoading(true)
    try {
      const list = await api.listIncidents({
        search: search || undefined,
        severity: severityFilter || undefined,
        status: statusFilter || undefined,
      })
      setIncidents(list)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void loadIncidents()
    const onFocus = () => void loadIncidents()
    window.addEventListener('focus', onFocus)
    return () => window.removeEventListener('focus', onFocus)
  }, [severityFilter, statusFilter])

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    setSubmitting(true)
    try {
      let created: Incident
      if (logFile) {
        const fd = new FormData()
        fd.append('title', title)
        fd.append('description', description)
        fd.append('service_name', serviceName)
        fd.append('environment', environment)
        fd.append('category', category)
        fd.append('severity', severity)
        fd.append('raw_logs', rawLogs)
        fd.append('log_file', logFile)
        created = await api.uploadIncident(fd)
      } else {
        created = await api.createIncident({
          title,
          description,
          service_name: serviceName,
          environment,
          category,
          severity,
          raw_logs: rawLogs,
        })
      }
      setTitle('')
      setDescription('')
      setRawLogs('')
      setLogFile(null)
      await loadIncidents()
      navigate(`/workspace?incidentId=${created.id}`)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">Incident Management</h1>
          <p className="text-sm text-slate-400 mt-1">
            Submit software incidents, upload or paste stack traces, and track operational history
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {DEMO_SCENARIOS.map((sc) => (
            <button
              key={sc.label}
              type="button"
              onClick={() => {
                setTitle(sc.title)
                setDescription(sc.description)
                setServiceName(sc.service_name)
                setEnvironment(sc.environment)
                setCategory(sc.category)
                setSeverity(sc.severity)
                setRawLogs(sc.raw_logs)
              }}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-surface-850 border border-indigo-500/30 text-indigo-300 hover:bg-indigo-500/15"
            >
              <Sparkles className="h-3.5 w-3.5" />
              {sc.label}
            </button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <Card className="lg:col-span-5 p-5">
          <div className="flex items-center gap-2 mb-4">
            <PlusCircle className="h-4 w-4 text-indigo-400" />
            <h2 className="text-sm font-semibold text-white">Submit New Incident</h2>
          </div>

          {error && (
            <div className="mb-4 p-3 rounded-lg bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300">
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1">Incident Title</label>
              <input
                required
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g., Database Connection Pool Exhaustion"
                className="w-full px-3 py-2 rounded-lg bg-surface-950 border border-slate-700 text-sm text-white focus:outline-none focus:border-indigo-500"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">Service Name</label>
                <input
                  required
                  value={serviceName}
                  onChange={(e) => setServiceName(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-surface-950 border border-slate-700 text-sm text-white focus:outline-none focus:border-indigo-500"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">Environment</label>
                <select
                  value={environment}
                  onChange={(e) => setEnvironment(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-surface-950 border border-slate-700 text-sm text-white focus:outline-none focus:border-indigo-500"
                >
                  <option value="production">Production</option>
                  <option value="staging">Staging</option>
                  <option value="dev">Development</option>
                </select>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">Category</label>
                <select
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-surface-950 border border-slate-700 text-sm text-white focus:outline-none focus:border-indigo-500"
                >
                  <option value="database">Database</option>
                  <option value="auth">Authentication</option>
                  <option value="network">Network / Gateway</option>
                  <option value="deployment">Deployment</option>
                  <option value="memory_leak">Memory / Resource Leak</option>
                  <option value="api_timeout">API Timeout</option>
                  <option value="other">Other</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">Severity</label>
                <select
                  value={severity}
                  onChange={(e) => setSeverity(e.target.value as Severity)}
                  className="w-full px-3 py-2 rounded-lg bg-surface-950 border border-slate-700 text-sm text-white focus:outline-none focus:border-indigo-500"
                >
                  <option value="critical">Critical</option>
                  <option value="high">High</option>
                  <option value="medium">Medium</option>
                  <option value="low">Low</option>
                </select>
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1">Description</label>
              <textarea
                rows={2}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Observed customer or system impact..."
                className="w-full px-3 py-2 rounded-lg bg-surface-950 border border-slate-700 text-sm text-white focus:outline-none focus:border-indigo-500"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1">
                Paste Error Logs or Stack Trace
              </label>
              <textarea
                rows={5}
                value={rawLogs}
                onChange={(e) => setRawLogs(e.target.value)}
                placeholder="Paste ERROR / WARN log lines here..."
                className="w-full px-3 py-2 rounded-lg bg-surface-950 border border-slate-700 text-xs font-mono text-slate-200 focus:outline-none focus:border-indigo-500"
              />
            </div>

            <div>
              <label className="flex items-center gap-2 px-3 py-2 rounded-lg border border-dashed border-slate-700 bg-surface-950/60 cursor-pointer hover:border-indigo-500/60 text-xs text-slate-300">
                <FileUp className="h-4 w-4 text-indigo-400" />
                <span>{logFile ? `Attached: ${logFile.name}` : 'Or upload .log / .txt file'}</span>
                <input
                  type="file"
                  accept=".log,.txt,.json"
                  className="hidden"
                  onChange={(e) => setLogFile(e.target.files?.[0] || null)}
                />
              </label>
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full py-2.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-sm font-medium text-white transition-colors"
            >
              {submitting ? 'Submitting Incident...' : 'Submit & Open Workspace'}
            </button>
          </form>
        </Card>

        <Card className="lg:col-span-7 overflow-hidden flex flex-col">
          <div className="p-4 border-b border-slate-800/80 flex flex-wrap gap-3 items-center justify-between">
            <div className="relative flex-1 min-w-[200px]">
              <Search className="h-4 w-4 text-slate-400 absolute left-3 top-2.5" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && void loadIncidents()}
                placeholder="Search title, service, code..."
                className="w-full pl-9 pr-3 py-1.5 rounded-lg bg-surface-950 border border-slate-700 text-sm text-white focus:outline-none focus:border-indigo-500"
              />
            </div>
            <select
              value={severityFilter}
              onChange={(e) => setSeverityFilter(e.target.value)}
              className="px-2.5 py-1.5 rounded-lg bg-surface-950 border border-slate-700 text-xs text-slate-200"
            >
              <option value="">All Severities</option>
              <option value="critical">Critical</option>
              <option value="high">High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
            </select>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="px-2.5 py-1.5 rounded-lg bg-surface-950 border border-slate-700 text-xs text-slate-200"
            >
              <option value="">All Statuses</option>
              <option value="open">Open</option>
              <option value="investigating">Investigating</option>
              <option value="awaiting_approval">Awaiting Approval</option>
              <option value="resolved">Resolved</option>
            </select>
          </div>

          <div className="overflow-x-auto flex-1">
            <table className="w-full text-left text-sm">
              <thead className="bg-surface-950/60 text-xs uppercase text-slate-400">
                <tr>
                  <th className="px-4 py-3">Incident</th>
                  <th className="px-4 py-3">Service</th>
                  <th className="px-4 py-3">Severity</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Open</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {loading ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-8 text-center text-slate-400">
                      Loading incidents...
                    </td>
                  </tr>
                ) : incidents.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-8 text-center text-slate-400">
                      No matching incidents found.
                    </td>
                  </tr>
                ) : (
                  incidents.map((inc) => (
                    <tr key={inc.id} className="hover:bg-surface-850/60">
                      <td className="px-4 py-3">
                        <div className="font-mono text-xs text-indigo-300">{inc.incident_code}</div>
                        <div className="font-medium text-slate-100">{inc.title}</div>
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-300">{inc.service_name}</td>
                      <td className="px-4 py-3">
                        <SeverityBadge severity={inc.severity} />
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge status={inc.status} />
                      </td>
                      <td className="px-4 py-3 text-right">
                        <button
                          onClick={() => navigate(`/workspace?incidentId=${inc.id}`)}
                          className="text-xs px-2.5 py-1.5 rounded bg-indigo-600/20 border border-indigo-500/30 text-indigo-200 hover:bg-indigo-600/40"
                        >
                          Workspace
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
    </div>
  )
}
