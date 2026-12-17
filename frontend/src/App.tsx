import { useEffect, useState } from 'react'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { api } from './api/client'
import type { HealthStatus } from './types'
import { AppShell } from './components/layout/AppShell'
import { OverviewPage } from './pages/OverviewPage'
import { IncidentsPage } from './pages/IncidentsPage'
import { InvestigationWorkspacePage } from './pages/InvestigationWorkspacePage'
import { MemoryInsightsPage } from './pages/MemoryInsightsPage'
import { AgentCollaborationPage } from './pages/AgentCollaborationPage'
import { ComparisonPage } from './pages/ComparisonPage'
import { ReportsPage } from './pages/ReportsPage'

export function App() {
  const [health, setHealth] = useState<HealthStatus | null>(null)
  const [refreshingHealth, setRefreshingHealth] = useState(false)

  const fetchHealth = () => {
    setRefreshingHealth(true)
    api
      .getHealth()
      .then(setHealth)
      .catch(() => setHealth(null))
      .finally(() => setRefreshingHealth(false))
  }

  useEffect(() => {
    fetchHealth()
    const timer = window.setInterval(fetchHealth, 10000)
    const onFocus = () => fetchHealth()
    window.addEventListener('focus', onFocus)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener('focus', onFocus)
    }
  }, [])

  return (
    <BrowserRouter>
      <AppShell
        health={health}
        onRefreshHealth={fetchHealth}
        refreshingHealth={refreshingHealth}
      >
        <Routes>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/incidents" element={<IncidentsPage />} />
          <Route path="/workspace" element={<InvestigationWorkspacePage />} />
          <Route path="/memory" element={<MemoryInsightsPage />} />
          <Route path="/agents" element={<AgentCollaborationPage />} />
          <Route path="/comparison" element={<ComparisonPage />} />
          <Route path="/reports" element={<ReportsPage />} />
        </Routes>
      </AppShell>
    </BrowserRouter>
  )
}

export default App
