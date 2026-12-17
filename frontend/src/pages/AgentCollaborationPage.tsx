import { useEffect, useState } from 'react'
import { ArrowRight, Bot, Network } from 'lucide-react'
import { api } from '../api/client'
import type { Investigation } from '../types'
import { Card } from '../components/ui/Badges'

export function AgentCollaborationPage() {
  const [investigations, setInvestigations] = useState<Investigation[]>([])
  const [selectedId, setSelectedId] = useState<string>('')

  useEffect(() => {
    api.listInvestigations().then((list) => {
      setInvestigations(list)
      if (list.length > 0) setSelectedId(list[0].id)
    })
  }, [])

  const selected = investigations.find((inv) => inv.id === selectedId) || investigations[0]

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">5-Agent Collaboration Timeline</h1>
          <p className="text-sm text-slate-400 mt-1">
            Auditable multi-agent handoffs across Incident Commander, Memory Retrieval, Root Cause Analyst, Critic, and Resolution Reporter
          </p>
        </div>
        {investigations.length > 0 && (
          <select
            value={selectedId}
            onChange={(e) => setSelectedId(e.target.value)}
            className="px-3 py-2 rounded-lg bg-surface-900 border border-slate-700 text-xs text-slate-200"
          >
            {investigations.map((inv) => (
              <option key={inv.id} value={inv.id}>
                {inv.mode.toUpperCase()} — {inv.collaboration_backend} ({inv.status})
              </option>
            ))}
          </select>
        )}
      </div>

      {!selected ? (
        <Card className="p-8 text-center text-slate-400 text-sm">
          No investigations have run yet. Open the Investigation Workspace to trigger the 5-agent workflow.
        </Card>
      ) : (
        <Card className="p-5 space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-slate-800">
            <div className="flex items-center gap-2 text-sm font-semibold text-white">
              <Network className="h-4 w-4 text-indigo-400" />
              <span>Collaboration Backend: {selected.collaboration_backend}</span>
            </div>
            {selected.band_room_id && (
              <span className="text-xs font-mono px-2.5 py-1 rounded bg-indigo-500/15 text-indigo-300 border border-indigo-500/30">
                Band Room ID: {selected.band_room_id}
              </span>
            )}
          </div>

          <div className="space-y-4">
            {selected.agent_events.map((ev) => (
              <div
                key={ev.id}
                className="p-4 rounded-xl bg-surface-950/80 border border-slate-800 space-y-2"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="h-6 w-6 rounded-full bg-indigo-500/20 text-indigo-300 text-xs font-mono flex items-center justify-center">
                      {ev.step_order}
                    </span>
                    <Bot className="h-4 w-4 text-indigo-400" />
                    <span className="text-sm font-semibold text-white">{ev.agent_display_name}</span>
                    {ev.target_agent && (
                      <span className="inline-flex items-center gap-1 text-xs font-mono text-cyan-300">
                        <ArrowRight className="h-3 w-3" />@{ev.target_agent}
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-2 text-[11px] font-mono">
                    <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300">
                      {ev.event_type}
                    </span>
                    <span className="px-2 py-0.5 rounded bg-indigo-500/10 text-indigo-300">
                      {ev.transport}
                    </span>
                  </div>
                </div>
                <p className="text-sm text-slate-200">{ev.summary}</p>
                {Object.keys(ev.payload_json || {}).length > 0 && (
                  <pre className="text-[11px] font-mono text-slate-400 bg-surface-900 p-3 rounded-lg overflow-x-auto max-h-48">
                    {JSON.stringify(ev.payload_json, null, 2)}
                  </pre>
                )}
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  )
}
