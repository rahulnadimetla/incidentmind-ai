import React, { useState } from 'react'
import { Brain, Database, Search, Sparkles } from 'lucide-react'
import { api } from '../api/client'
import type { MemoryQueryResponse } from '../types'
import { Card } from '../components/ui/Badges'

export function MemoryInsightsPage() {
  const [query, setQuery] = useState('Database connection timeout payment service')
  const [bankId, setBankId] = useState('incidentmind-org')
  const [recallData, setRecallData] = useState<MemoryQueryResponse | null>(null)
  const [reflectData, setReflectData] = useState<MemoryQueryResponse | null>(null)
  const [requestError, setRequestError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  const runRecallAndReflect = async (e: React.FormEvent) => {
    e.preventDefault()
    setLoading(true)
    setRequestError(null)
    try {
      const [rec, ref] = await Promise.all([
        api.recallMemory(query, bankId),
        api.reflectMemory(
          `Identify recurring root causes and verified resolutions related to: ${query}`,
          bankId,
        ),
      ])
      setRecallData(rec)
      setReflectData(ref)
    } catch (err) {
      setRequestError((err as Error).message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white">Hindsight Persistent Memory Insights</h1>
        <p className="text-sm text-slate-400 mt-1">
          Live Hindsight `recall()` and `reflect()` queries against persistent engineering memory bank
        </p>
      </div>

      <Card className="p-5">
        <form onSubmit={runRecallAndReflect} className="flex flex-wrap gap-3 items-end">
          <div className="flex-1 min-w-[260px]">
            <label className="block text-xs font-medium text-slate-300 mb-1">
              Semantic / Episodic Query
            </label>
            <div className="relative">
              <Search className="h-4 w-4 text-slate-400 absolute left-3 top-2.5" />
              <input
                required
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                className="w-full pl-9 pr-3 py-2 rounded-lg bg-surface-950 border border-slate-700 text-sm text-white focus:outline-none focus:border-indigo-500"
              />
            </div>
          </div>
          <div className="w-52">
            <label className="block text-xs font-medium text-slate-300 mb-1">Hindsight Bank ID</label>
            <input
              value={bankId}
              onChange={(e) => setBankId(e.target.value)}
              className="w-full px-3 py-2 rounded-lg bg-surface-950 border border-slate-700 text-sm font-mono text-indigo-300"
            />
          </div>
          <button
            type="submit"
            disabled={loading}
            className="px-5 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-sm font-medium text-white"
          >
            {loading ? 'Querying Hindsight...' : 'Run Recall + Reflect'}
          </button>
        </form>
      </Card>

      {requestError && (
        <Card className="p-5 border-rose-500/40 bg-rose-500/10">
          <div className="text-sm font-semibold text-rose-300">Memory Query Request Failed</div>
          <p className="text-xs text-rose-200/90 mt-1 font-mono">{requestError}</p>
        </Card>
      )}

      {recallData && !recallData.available && (
        <Card className="p-5 border-amber-500/40 bg-amber-500/5">
          <div className="text-sm font-semibold text-amber-300">Hindsight Recall Error</div>
          <p className="text-xs text-amber-200/80 mt-1 font-mono">{recallData.error}</p>
          <p className="text-xs text-slate-300 mt-2">
            Start the local Hindsight API server (port 8888) and verify configuration. No synthetic memories are ever fabricated.
          </p>
        </Card>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card className="p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Database className="h-4 w-4 text-cyan-400" />
              <h2 className="text-sm font-semibold text-white">Hindsight Recall Results</h2>
            </div>
            <span className="text-xs text-slate-400">
              {recallData ? `${recallData.results.length} retrieved` : 'Not queried'}
            </span>
          </div>

          {!recallData ? (
            <div className="text-sm text-slate-400 py-8 text-center">
              Execute a query above to retrieve stored verified incidents from Hindsight.
            </div>
          ) : recallData.results.length === 0 ? (
            <div className="text-sm text-slate-400 py-8 text-center">
              No matching memories found in bank <code className="text-indigo-300">{recallData.bank_id}</code>.
            </div>
          ) : (
            <div className="space-y-3">
              {recallData.results.map((item, idx) => (
                <div
                  key={item.memory_id || idx}
                  className="p-4 rounded-lg bg-surface-950/80 border border-slate-800 space-y-2"
                >
                  <div className="flex items-center justify-between text-xs">
                    <span className="px-2 py-0.5 rounded bg-cyan-500/15 text-cyan-300 border border-cyan-500/30 font-mono">
                      {item.memory_type}
                    </span>
                    {item.score !== null && item.score !== undefined && (
                      <span className="font-mono text-slate-400">
                        score: {item.score.toFixed(3)}
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-slate-200 whitespace-pre-wrap leading-relaxed">
                    {item.text}
                  </p>
                  {item.occurred_at && (
                    <div className="text-[11px] font-mono text-slate-500">
                      Timestamp: {item.occurred_at}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </Card>

        <Card className="p-5 space-y-4">
          <div className="flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-indigo-400" />
            <h2 className="text-sm font-semibold text-white">Hindsight Reflect Synthesis</h2>
          </div>

          {!reflectData ? (
            <div className="text-sm text-slate-400 py-8 text-center">
              Run a query to synthesize cross-incident patterns and verified fixes via Hindsight `reflect()`.
            </div>
          ) : !reflectData.available ? (
            reflectData.error_type === 'quota_exhausted' ||
            /429|quota|tpd|tpm|rate.?limit/i.test(reflectData.error || '') ? (
              <div className="p-4 rounded-lg bg-amber-500/10 border border-amber-500/40 space-y-1.5">
                <div className="text-xs font-semibold text-amber-200">
                  Groq Quota / TPM Limit Reached (HTTP 429)
                  {reflectData.retry_after_seconds ? ` — Retry after ~${reflectData.retry_after_seconds}s` : ''}
                </div>
                <p className="text-xs text-amber-100/90">
                  Hindsight Recall retrieved matching records independently, but Reflect could not run synthesis until provider token capacity resets. No synthetic response was generated.
                </p>
                <div className="text-[11px] text-amber-200/80 font-mono whitespace-pre-wrap">
                  {reflectData.error}
                </div>
              </div>
            ) : (
              <div className="p-4 rounded-lg bg-rose-500/10 border border-rose-500/30 space-y-1.5">
                <div className="text-xs font-semibold text-rose-300">
                  {reflectData.error_type === 'internal_error'
                    ? 'Internal Application Error'
                    : 'Hindsight Reflect Service Error'}
                </div>
                <div className="text-xs text-rose-200/90 font-mono whitespace-pre-wrap">
                  {reflectData.error || 'Hindsight reflect request failed.'}
                </div>
              </div>
            )
          ) : !reflectData.reflection?.trim() ? (
            <div className="p-4 rounded-lg bg-surface-950/80 border border-slate-800 text-xs text-slate-300">
              {recallData && recallData.results.length > 0
                ? 'Hindsight Recall retrieved matching incidents, but Reflect returned an empty synthesis response.'
                : `No stored memories in bank "${reflectData.bank_id}" matched this query.`}
            </div>
          ) : (
            <div className="p-4 rounded-lg bg-surface-950/80 border border-indigo-500/20 text-sm text-slate-200 whitespace-pre-wrap leading-relaxed">
              <div className="flex items-center gap-2 text-xs text-indigo-300 font-medium mb-2">
                <Brain className="h-4 w-4" />
                Pattern &amp; Lesson Reflection
              </div>
              {reflectData.reflection}
            </div>
          )}
        </Card>
      </div>
    </div>
  )
}
