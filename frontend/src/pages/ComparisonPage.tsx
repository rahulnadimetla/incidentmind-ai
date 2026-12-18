import { useEffect, useState } from 'react'
import { ArrowRight, GitCompare, Play } from 'lucide-react'
import { api } from '../api/client'
import type { ComparisonResult, Incident, Investigation } from '../types'
import { Card } from '../components/ui/Badges'

function ModeColumn({
  title,
  badgeClass,
  inv,
}: {
  title: string
  badgeClass: string
  inv: Investigation
}) {
  return (
    <Card className="p-5 space-y-4">
      <div className="flex items-center justify-between gap-2">
        <span className={`text-xs font-mono px-2.5 py-1 rounded border ${badgeClass}`}>{title}</span>
        <span className="text-lg font-bold font-mono text-white">
          {Math.round(inv.confidence_score * 100)}% confidence
        </span>
      </div>

      <div>
        <div className="text-xs uppercase text-slate-400 font-semibold mb-1">Root Cause Conclusion</div>
        <p className="text-sm text-slate-100 leading-relaxed">{inv.root_cause_summary}</p>
        <p className="text-xs text-slate-400 mt-1">{inv.confidence_explanation}</p>
      </div>

      <div>
        <div className="text-xs uppercase text-slate-400 font-semibold mb-1">
          Historical Memories Retrieved ({inv.recalled_memories_json.length})
        </div>
        {inv.recalled_memories_json.length === 0 ? (
          <div className="text-xs text-slate-500 italic">None (memory disabled or no matches).</div>
        ) : (
          <div className="space-y-2">
            {inv.recalled_memories_json.map((m, idx) => (
              <div
                key={idx}
                className="p-2.5 rounded bg-surface-950 border border-cyan-500/20 text-xs text-cyan-100 whitespace-pre-wrap"
              >
                {m.text}
              </div>
            ))}
          </div>
        )}
      </div>

      <div>
        <div className="text-xs uppercase text-slate-400 font-semibold mb-1">
          Recommended Actions ({inv.recommended_steps_json.length})
        </div>
        <ul className="space-y-1.5 text-xs text-slate-300">
          {inv.recommended_steps_json.map((s) => (
            <li key={s.step_number} className="p-2 rounded bg-surface-950 border border-slate-800">
              <span className="font-medium text-white">
                {s.step_number}. {s.action}
              </span>
              <div className="text-slate-400 mt-0.5">{s.rationale}</div>
            </li>
          ))}
        </ul>
      </div>
    </Card>
  )
}

export function ComparisonPage() {
  const [incidents, setIncidents] = useState<Incident[]>([])
  const [incidentId, setIncidentId] = useState('')
  const [result, setResult] = useState<ComparisonResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api.listIncidents().then((list) => {
      setIncidents(list)
      if (list.length > 0) setIncidentId(list[0].id)
    })
  }, [])

  const runComparison = async () => {
    if (!incidentId) return
    setLoading(true)
    setError(null)
    try {
      const comp = await api.compareIncident(incidentId)
      setResult(comp)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">Memory Impact Comparison Lab</h1>
          <p className="text-sm text-slate-400 mt-1">
            Execute identical incident logs through Mode A (Without Memory) and Mode B (With Hindsight)
          </p>
        </div>

        <div className="flex items-center gap-3">
          <select
            value={incidentId}
            onChange={(e) => setIncidentId(e.target.value)}
            className="px-3 py-2 rounded-lg bg-surface-900 border border-slate-700 text-xs text-slate-100 min-w-[260px]"
          >
            {incidents.map((inc) => (
              <option key={inc.id} value={inc.id}>
                {inc.incident_code} — {inc.title}
              </option>
            ))}
          </select>
          <button
            disabled={loading || !incidentId}
            onClick={runComparison}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-xs font-semibold text-white"
          >
            <Play className="h-3.5 w-3.5" />
            {loading ? 'Running A/B Comparison...' : 'Run Mode A vs Mode B'}
          </button>
        </div>
      </div>

      {error && (
        <Card
          className={`p-4 text-sm ${
            /429|quota|tpd|rate.?limit|cooldown|unavailable/i.test(error)
              ? 'border-amber-500/50 bg-amber-500/10 text-amber-200'
              : 'border-rose-500/40 text-rose-300'
          }`}
        >
          {/429|quota|tpd|rate.?limit|cooldown|unavailable/i.test(error) && (
            <div className="font-semibold text-amber-100 mb-1">
              LLM Provider Unavailable / Quota Exhausted — Comparison Stopped Without Fabricating Results
            </div>
          )}
          <div>{error}</div>
        </Card>
      )}

      {!result ? (
        <Card className="p-10 text-center text-slate-400 text-sm">
          <GitCompare className="h-8 w-8 text-indigo-400 mx-auto mb-3" />
          Select an incident (ideally Incident #2 after retaining Incident #1) and click &ldquo;Run Mode A vs Mode B&rdquo;.
        </Card>
      ) : (
        <div className="space-y-6">
          <Card className="p-5 border-indigo-500/30 bg-indigo-500/5">
            <div className="flex flex-wrap items-center justify-between gap-4 mb-3">
              <div className="text-sm font-semibold text-white">
                Measured Comparison Summary ({result.incident_code})
              </div>
              <div className="flex items-center gap-3 text-xs font-mono">
                <span className="px-2.5 py-1 rounded bg-surface-900 border border-slate-700 text-slate-200">
                  Confidence Delta: {result.confidence_delta >= 0 ? '+' : ''}
                  {(result.confidence_delta * 100).toFixed(1)}%
                </span>
                <span className="px-2.5 py-1 rounded bg-cyan-500/15 border border-cyan-500/30 text-cyan-300">
                  Historical Matches: {result.historical_matches_count}
                </span>
              </div>
            </div>
            <ul className="space-y-1.5 text-xs text-slate-200">
              {result.differences_summary.map((line, i) => (
                <li key={i} className="flex items-start gap-2">
                  <ArrowRight className="h-3.5 w-3.5 text-indigo-400 shrink-0 mt-0.5" />
                  <span>{line}</span>
                </li>
              ))}
            </ul>
          </Card>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <ModeColumn
              title="MODE A: Without Hindsight Memory"
              badgeClass="bg-slate-700/30 border-slate-600 text-slate-300"
              inv={result.without_memory}
            />
            <ModeColumn
              title="MODE B: With Hindsight Memory"
              badgeClass="bg-indigo-500/20 border-indigo-500/40 text-indigo-200"
              inv={result.with_memory}
            />
          </div>
        </div>
      )}
    </div>
  )
}
