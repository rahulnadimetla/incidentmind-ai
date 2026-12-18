import React, { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  AlertCircle,
  CheckCircle2,
  Cpu,
  History,
  Play,
  ShieldCheck,
  XCircle,
} from 'lucide-react'
import { api } from '../api/client'
import type { FeedbackDecision, Incident, IncidentDetail, Investigation } from '../types'
import { Card, SeverityBadge, StatusBadge } from '../components/ui/Badges'
import { formatCriticVerdict } from '../utils/criticFormat'

export function InvestigationWorkspacePage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const selectedId = searchParams.get('incidentId') || ''

  const [incidents, setIncidents] = useState<Incident[]>([])
  const [detail, setDetail] = useState<IncidentDetail | null>(null)
  const [activeInv, setActiveInv] = useState<Investigation | null>(null)
  const [runningMode, setRunningMode] = useState<string | null>(null)
  const [useBand, setUseBand] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [engineerName, setEngineerName] = useState('Aarav (On-Call SRE)')
  const [decision, setDecision] = useState<FeedbackDecision | ''>('')
  const [actualRootCause, setActualRootCause] = useState('')
  const [actualResolution, setActualResolution] = useState('')
  const [outcomeNotes, setOutcomeNotes] = useState('')
  const [feedbackMsg, setFeedbackMsg] = useState<string | null>(null)
  const [submittingFeedback, setSubmittingFeedback] = useState(false)

  useEffect(() => {
    api.listIncidents().then((list) => {
      setIncidents(list)
      if (!selectedId && list.length > 0) {
        setSearchParams({ incidentId: list[0].id })
      }
    })
  }, [])

  const loadDetail = async (id: string) => {
    if (!id) return
    try {
      const d = await api.getIncident(id)
      setDetail(d)
      if (d.investigations.length > 0) {
        const latest = d.investigations[0]
        setActiveInv(latest)
      } else {
        setActiveInv(null)
      }
      setDecision('')
      setActualRootCause('')
      setActualResolution('')
      setOutcomeNotes('')
    } catch (err) {
      setError((err as Error).message)
    }
  }

  useEffect(() => {
    if (selectedId) void loadDetail(selectedId)
  }, [selectedId])

  const runInvestigation = async (mode: 'with_memory' | 'without_memory') => {
    if (!detail) return
    setError(null)
    setFeedbackMsg(null)
    setRunningMode(mode)
    try {
      await api.investigateIncident(detail.id, mode, useBand)
      await loadDetail(detail.id)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setRunningMode(null)
    }
  }

  const handleFeedback = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!activeInv) return
    if (!decision) {
      setError('Please select a verification decision (approved, modified, or rejected) before submitting.')
      return
    }
    if (actualRootCause.trim().length < 5 || actualResolution.trim().length < 5) {
      setError('Please enter actual verified root cause and executed resolution details (at least 5 characters each).')
      return
    }
    setSubmittingFeedback(true)
    setFeedbackMsg(null)
    setError(null)
    try {
      const fb = await api.submitFeedback(activeInv.id, {
        engineer_name: engineerName.trim(),
        decision,
        actual_root_cause: actualRootCause.trim(),
        actual_resolution_steps: actualResolution.trim(),
        outcome_notes: outcomeNotes.trim(),
      })
      if (fb.retained_in_hindsight) {
        setFeedbackMsg(
          `Verified resolution retained in Hindsight memory bank "${fb.hindsight_bank_id}". Future incidents will recall this experience.`,
        )
      } else if (fb.decision === 'rejected') {
        setFeedbackMsg(
          'Recommendation rejected. Per safety rules, rejected AI hypotheses are NOT retained as confirmed solutions in Hindsight.',
        )
      } else {
        setFeedbackMsg(
          `Feedback saved, but Hindsight retain failed: ${fb.hindsight_retain_error || 'Hindsight unreachable'}`,
        )
      }
      if (detail) await loadDetail(detail.id)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setSubmittingFeedback(false)
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">Investigation Workspace</h1>
          <p className="text-sm text-slate-400 mt-1">
            5-Agent root cause investigation, Hindsight memory recall, Critic verification, and human approval gate
          </p>
        </div>

        <div className="flex items-center gap-3">
          <select
            value={selectedId}
            onChange={(e) => setSearchParams({ incidentId: e.target.value })}
            className="px-3 py-2 rounded-lg bg-surface-900 border border-slate-700 text-xs text-slate-100 min-w-[260px]"
          >
            {incidents.length === 0 && <option value="">No incidents yet</option>}
            {incidents.map((inc) => (
              <option key={inc.id} value={inc.id}>
                {inc.incident_code} — {inc.title} ({inc.service_name})
              </option>
            ))}
          </select>
        </div>
      </div>

      {error && (
        <Card
          className={`p-4 text-sm flex items-start gap-2.5 ${
            /429|quota|tpd|rate.?limit|cooldown|unavailable/i.test(error)
              ? 'border-amber-500/50 bg-amber-500/10 text-amber-200'
              : 'border-rose-500/40 bg-rose-500/10 text-rose-200'
          }`}
        >
          <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
          <div>
            {/429|quota|tpd|rate.?limit|cooldown|unavailable/i.test(error) && (
              <div className="font-semibold text-amber-100 mb-0.5">
                LLM Provider Unavailable / Quota Exhausted — Investigation Stopped Without Fabricating Results
              </div>
            )}
            {/json_validate_failed|structured json|max completion tokens/i.test(error) && (
              <div className="font-semibold text-rose-100 mb-0.5">
                LLM Structured Output Failed — Incomplete or Invalid JSON (No Results Fabricated)
              </div>
            )}
            <span>{error}</span>
          </div>
        </Card>
      )}

      {!detail ? (
        <Card className="p-8 text-center text-slate-400 text-sm">
          Select or create an incident in Incident Management to begin investigation.
        </Card>
      ) : (
        <>
          <Card className="p-5 flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-1">
              <div className="flex items-center gap-2.5">
                <span className="font-mono text-xs text-indigo-300">{detail.incident_code}</span>
                <SeverityBadge severity={detail.severity} />
                <StatusBadge status={detail.status} />
                <span className="text-xs text-slate-400">{detail.service_name}</span>
              </div>
              <h2 className="text-lg font-semibold text-white">{detail.title}</h2>
              {detail.description && <p className="text-xs text-slate-400">{detail.description}</p>}
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={useBand}
                  onChange={(e) => setUseBand(e.target.checked)}
                  className="rounded border-slate-600 bg-surface-950"
                />
                Use Band AI Room (requires Band keys)
              </label>

              <button
                disabled={Boolean(runningMode)}
                onClick={() => runInvestigation('without_memory')}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-surface-800 hover:bg-slate-700 disabled:opacity-50 text-xs font-medium text-slate-200 border border-slate-700"
              >
                <Play className="h-3.5 w-3.5" />
                {runningMode === 'without_memory' ? 'Running Mode A...' : 'Analyze Without Memory'}
              </button>

              <button
                disabled={Boolean(runningMode)}
                onClick={() => runInvestigation('with_memory')}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-xs font-medium text-white"
              >
                <Cpu className="h-3.5 w-3.5" />
                {runningMode === 'with_memory' ? 'Investigating with Hindsight...' : 'Investigate with Hindsight'}
              </button>
            </div>
          </Card>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <div className="lg:col-span-5 space-y-6">
              <Card className="p-4">
                <div className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2">
                  Extracted Error Signature
                </div>
                <div className="p-2.5 rounded bg-surface-950 border border-slate-800 font-mono text-xs text-rose-300">
                  {detail.error_signature || 'N/A'}
                </div>
                <div className="text-xs font-semibold uppercase tracking-wider text-slate-400 mt-4 mb-2">
                  Submitted Raw Logs
                </div>
                <pre className="p-3 rounded-lg bg-surface-950 border border-slate-800 font-mono text-[11px] text-slate-300 overflow-x-auto max-h-64 whitespace-pre-wrap">
                  {detail.raw_logs || 'No raw logs attached.'}
                </pre>
              </Card>

              <Card className="p-4">
                <div className="flex items-center justify-between mb-3">
                  <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                    <History className="h-3.5 w-3.5 text-cyan-400" />
                    Recalled Historical Incidents (Hindsight)
                  </div>
                  <span className="text-xs font-mono text-cyan-300">
                    {activeInv?.recalled_memories_json?.length || 0} matches
                  </span>
                </div>
                {!activeInv ? (
                  <div className="text-xs text-slate-400">Run an investigation to view memory recall.</div>
                ) : activeInv.recalled_memories_json.length === 0 ? (
                  <div className="text-xs text-slate-400">
                    No historical matches retrieved for this run ({activeInv.mode}).
                  </div>
                ) : (
                  <div className="space-y-2.5">
                    {activeInv.recalled_memories_json.map((mem, idx) => (
                      <div
                        key={mem.memory_id || idx}
                        className="p-3 rounded-lg bg-surface-950 border border-cyan-500/20 text-xs text-slate-200 whitespace-pre-wrap"
                      >
                        <div className="text-[10px] font-mono text-cyan-300 mb-1">
                          {mem.memory_type} {mem.score ? `• score ${mem.score.toFixed(2)}` : ''}
                        </div>
                        {mem.text}
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            </div>

            <div className="lg:col-span-7 space-y-6">
              {!activeInv ? (
                <Card className="p-8 text-center text-slate-400 text-sm">
                  Click &ldquo;Investigate with Hindsight&rdquo; above to launch the 5-agent workflow.
                </Card>
              ) : (
                <>
                  <Card className="p-5 space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <span className="text-xs font-mono uppercase px-2 py-0.5 rounded bg-indigo-500/15 text-indigo-300 border border-indigo-500/30">
                          {activeInv.mode === 'with_memory' ? 'Mode B: Hindsight Enabled' : 'Mode A: No Memory'}
                        </span>
                        <span className="ml-2 text-xs text-slate-400">
                          Backend: {activeInv.collaboration_backend} • {(activeInv.duration_ms / 1000).toFixed(1)}s
                        </span>
                      </div>
                      <div className="text-right">
                        <div className="text-xs text-slate-400">Verified Confidence</div>
                        <div className="text-xl font-bold text-emerald-300 font-mono">
                          {Math.round(activeInv.confidence_score * 100)}%
                        </div>
                      </div>
                    </div>

                    <div>
                      <div className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-1">
                        Root Cause Analysis
                      </div>
                      <p className="text-sm text-white leading-relaxed">{activeInv.root_cause_summary}</p>
                      <p className="text-xs text-slate-400 mt-2">{activeInv.confidence_explanation}</p>
                    </div>

                    {activeInv.uncertainty_notes && (
                      <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/25 text-xs text-amber-200">
                        <strong className="font-semibold">Uncertainty &amp; Gaps:</strong>{' '}
                        {activeInv.uncertainty_notes}
                      </div>
                    )}

                    <div>
                      <div className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2">
                        Evidence Breakdown (Facts vs. Hypotheses)
                      </div>
                      <div className="space-y-2">
                        {activeInv.evidence_json.map((ev, i) => (
                          <div
                            key={i}
                            className="p-2.5 rounded-lg bg-surface-950 border border-slate-800 text-xs flex flex-col gap-1"
                          >
                            <div className="flex items-center gap-2">
                              <span
                                className={`px-1.5 py-0.5 rounded font-mono text-[10px] ${
                                  ev.fact_status === 'observed_fact'
                                    ? 'bg-emerald-500/15 text-emerald-300'
                                    : ev.fact_status === 'historical_verified'
                                    ? 'bg-cyan-500/15 text-cyan-300'
                                    : 'bg-amber-500/15 text-amber-300'
                                }`}
                              >
                                {ev.fact_status}
                              </span>
                              <span className="text-slate-400 font-mono text-[10px]">{ev.source}</span>
                            </div>
                            <div className="text-slate-200">{ev.claim}</div>
                          </div>
                        ))}
                      </div>
                    </div>

                    {activeInv.critic_verdict_json &&
                      (activeInv.critic_verdict_json.verification_notes ||
                        (activeInv.critic_verdict_json.unsupported_claims_flagged || []).length > 0 ||
                        (activeInv.critic_verdict_json.challenges_raised || []).length > 0 ||
                        activeInv.critic_verdict_json.approved_for_reporting !== undefined) &&
                      (() => {
                        const criticView = formatCriticVerdict(
                          activeInv.critic_verdict_json,
                          activeInv.evidence_json || [],
                          activeInv.uncertainty_notes || '',
                        )
                        return (
                          <div className="p-3.5 rounded-lg bg-surface-950 border border-indigo-500/30 text-xs space-y-2.5">
                            <div className="flex items-center justify-between gap-2 font-semibold text-indigo-300">
                              <span className="flex items-center gap-1.5">
                                <ShieldCheck className="h-4 w-4" />
                                Critic &amp; Verification Verdict
                              </span>
                              <span
                                className={`px-2 py-0.5 rounded font-mono text-[10px] ${
                                  activeInv.critic_verdict_json.approved_for_reporting
                                    ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/30'
                                    : 'bg-amber-500/15 text-amber-300 border border-amber-500/30'
                                }`}
                              >
                                {activeInv.critic_verdict_json.approved_for_reporting
                                  ? 'Verified'
                                  : 'Probable / Unconfirmed'}
                              </span>
                            </div>
                            <p className="text-slate-300 leading-relaxed">{criticView.summary}</p>
                            {criticView.unsupportedHypotheses.length > 0 && (
                              <div className="space-y-1 pt-0.5">
                                <div className="text-[11px] font-medium uppercase tracking-wider text-rose-300/80">
                                  Unsupported Hypotheses
                                </div>
                                <ul className="list-disc pl-4 space-y-1 text-rose-200/90">
                                  {criticView.unsupportedHypotheses.map((c, idx) => (
                                    <li key={idx}>{c}</li>
                                  ))}
                                </ul>
                              </div>
                            )}
                            {criticView.challenges.length > 0 && (
                              <div className="space-y-1 pt-0.5">
                                <div className="text-[11px] font-medium uppercase tracking-wider text-amber-300/80">
                                  Verification Challenges
                                </div>
                                <ul className="list-disc pl-4 space-y-1 text-amber-200/90">
                                  {criticView.challenges.map((c, idx) => (
                                    <li key={idx}>{c}</li>
                                  ))}
                                </ul>
                              </div>
                            )}
                          </div>
                        )
                      })()}

                    <div>
                      <div className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2">
                        Recommended Troubleshooting Steps (Human Approval Required)
                      </div>
                      <div className="space-y-2">
                        {activeInv.recommended_steps_json.map((step) => (
                          <div
                            key={step.step_number}
                            className="p-3 rounded-lg bg-surface-950 border border-slate-800 text-xs"
                          >
                            <div className="flex items-center justify-between font-medium text-slate-100">
                              <span>
                                {step.step_number}. {step.action}
                              </span>
                              <span className="text-[10px] font-mono uppercase px-2 py-0.5 rounded bg-slate-800 text-slate-300">
                                Risk: {step.risk_level}
                              </span>
                            </div>
                            <div className="text-slate-400 mt-1">{step.rationale}</div>
                          </div>
                        ))}
                      </div>
                    </div>
                  </Card>

                  <Card className="p-5 space-y-4 border-emerald-500/25">
                    <div className="flex items-center justify-between">
                      <div>
                        <h3 className="text-sm font-semibold text-white">
                          Engineer Verification &amp; Learning Gate
                        </h3>
                        <p className="text-xs text-slate-400 mt-0.5">
                          Only engineer-verified resolutions are retained in Hindsight memory.
                        </p>
                      </div>
                    </div>

                    {feedbackMsg && (
                      <div className="p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-xs text-emerald-200">
                        {feedbackMsg}
                      </div>
                    )}

                    <form onSubmit={handleFeedback} className="space-y-3">
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <div>
                          <label className="block text-xs text-slate-300 mb-1">Engineer Name</label>
                          <input
                            required
                            value={engineerName}
                            onChange={(e) => setEngineerName(e.target.value)}
                            className="w-full px-3 py-1.5 rounded-lg bg-surface-950 border border-slate-700 text-xs text-white"
                          />
                        </div>
                        <div>
                          <label className="block text-xs text-slate-300 mb-1">Verification Decision</label>
                          <div className="flex gap-2">
                            {(['approved', 'modified', 'rejected'] as FeedbackDecision[]).map((opt) => (
                              <button
                                key={opt}
                                type="button"
                                onClick={() => setDecision(opt)}
                                className={`flex-1 py-1.5 rounded-lg text-xs font-medium border capitalize inline-flex items-center justify-center gap-1 ${
                                  decision === opt
                                    ? opt === 'rejected'
                                      ? 'bg-rose-500/20 border-rose-500 text-rose-200'
                                      : 'bg-emerald-500/20 border-emerald-500 text-emerald-200'
                                    : 'bg-surface-950 border-slate-700 text-slate-400'
                                }`}
                              >
                                {opt === 'rejected' ? (
                                  <XCircle className="h-3.5 w-3.5" />
                                ) : (
                                  <CheckCircle2 className="h-3.5 w-3.5" />
                                )}
                                {opt}
                              </button>
                            ))}
                          </div>
                        </div>
                      </div>

                      <div>
                        <label className="block text-xs text-slate-300 mb-1">
                          Verified Actual Root Cause
                        </label>
                        <textarea
                          required
                          rows={2}
                          value={actualRootCause}
                          onChange={(e) => setActualRootCause(e.target.value)}
                          placeholder="Enter the engineer-verified root cause observed during remediation..."
                          className="w-full px-3 py-2 rounded-lg bg-surface-950 border border-slate-700 text-xs text-white"
                        />
                      </div>

                      <div>
                        <label className="block text-xs text-slate-300 mb-1">
                          Verified Resolution Steps Executed
                        </label>
                        <textarea
                          required
                          rows={3}
                          value={actualResolution}
                          onChange={(e) => setActualResolution(e.target.value)}
                          placeholder="Enter the actual resolution steps executed and verified in production..."
                          className="w-full px-3 py-2 rounded-lg bg-surface-950 border border-slate-700 text-xs text-white"
                        />
                      </div>

                      <div>
                        <label className="block text-xs text-slate-300 mb-1">Outcome Notes</label>
                        <input
                          value={outcomeNotes}
                          onChange={(e) => setOutcomeNotes(e.target.value)}
                          placeholder="e.g., Pool recovered in 2 minutes; latency normalized."
                          className="w-full px-3 py-1.5 rounded-lg bg-surface-950 border border-slate-700 text-xs text-white"
                        />
                      </div>

                      <button
                        type="submit"
                        disabled={
                          submittingFeedback ||
                          !decision ||
                          actualRootCause.trim().length < 5 ||
                          actualResolution.trim().length < 5 ||
                          engineerName.trim().length < 2
                        }
                        className="w-full py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-xs font-semibold text-white"
                      >
                        {submittingFeedback
                          ? 'Saving Verification...'
                          : !decision
                          ? 'Select Verification Decision Above'
                          : decision === 'rejected'
                          ? 'Record Rejection (Do Not Store in Hindsight)'
                          : 'Confirm Verification & Retain in Hindsight'}
                      </button>
                    </form>
                  </Card>
                </>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  )
}
