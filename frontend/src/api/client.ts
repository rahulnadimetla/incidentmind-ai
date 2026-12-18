import type {
  ComparisonResult,
  FeedbackDecision,
  HealthStatus,
  Incident,
  IncidentDetail,
  Investigation,
  InvestigationMode,
  MemoryQueryResponse,
  OverviewAnalytics,
  ResolutionFeedback,
  Severity,
} from '../types'

const LOCAL_DEV_API_BASE = 'http://localhost:8000/api/v1'

export function resolveApiBaseUrl(): string {
  const configured = (import.meta.env.VITE_API_BASE_URL || '').trim()
  if (configured) {
    const cleaned = configured.replace(/\/+$/, '')
    if (/^https?:\/\//i.test(cleaned)) {
      try {
        const parsed = new URL(cleaned)
        if (!parsed.pathname || parsed.pathname === '/') {
          return `${cleaned}/api/v1`
        }
      } catch {
        return cleaned
      }
    }
    return cleaned
  }

  const isLocalHost =
    typeof window !== 'undefined' &&
    ['localhost', '127.0.0.1'].includes(window.location.hostname)

  if (import.meta.env.DEV || isLocalHost) {
    return LOCAL_DEV_API_BASE
  }

  return ''
}

const API_BASE = resolveApiBaseUrl()

export class ApiError extends Error {
  status: number
  retryAfter: string | null

  constructor(message: string, status: number, retryAfter: string | null = null) {
    super(message)
    this.status = status
    this.retryAfter = retryAfter
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (!API_BASE) {
    throw new ApiError(
      'VITE_API_BASE_URL is not configured. Set VITE_API_BASE_URL in your Vercel environment variables to your hosted FastAPI backend URL (e.g. https://your-api.example.com/api/v1).',
      0,
    )
  }
  const normalizedPath = path.startsWith('/') ? path : `/${path}`
  const res = await fetch(`${API_BASE}${normalizedPath}`, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
      ...(init?.headers || {}),
    },
  })
  if (!res.ok) {
    const retryAfter = res.headers.get('Retry-After')
    let detail = `HTTP ${res.status}`
    try {
      const body = await res.json()
      detail = body.detail || JSON.stringify(body)
    } catch {
      detail = await res.text()
    }
    throw new ApiError(detail, res.status, retryAfter)
  }
  return res.json() as Promise<T>
}

export const api = {
  getHealth: () => request<HealthStatus>('/health'),
  getOverview: () => request<OverviewAnalytics>('/analytics/overview'),
  listIncidents: (params?: { status?: string; severity?: string; search?: string }) => {
    const qs = new URLSearchParams()
    if (params?.status) qs.set('status', params.status)
    if (params?.severity) qs.set('severity', params.severity)
    if (params?.search) qs.set('search', params.search)
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return request<Incident[]>(`/incidents${suffix}`)
  },
  getIncident: (id: string) => request<IncidentDetail>(`/incidents/${id}`),
  createIncident: (payload: {
    title: string
    description: string
    service_name: string
    environment: string
    category: string
    severity: Severity
    raw_logs: string
  }) =>
    request<Incident>('/incidents', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  uploadIncident: (formData: FormData) =>
    request<Incident>('/incidents/upload', {
      method: 'POST',
      body: formData,
    }),
  investigateIncident: (incidentId: string, mode: InvestigationMode, useBand = false) =>
    request<Investigation>(
      `/investigations/incidents/${incidentId}/investigate?mode=${mode}&use_band=${useBand}`,
      { method: 'POST' },
    ),
  compareIncident: (incidentId: string, useBand = false) =>
    request<ComparisonResult>(`/investigations/incidents/${incidentId}/compare?use_band=${useBand}`, {
      method: 'POST',
    }),
  listInvestigations: () => request<Investigation[]>('/investigations'),
  submitFeedback: (
    investigationId: string,
    payload: {
      engineer_name: string
      decision: FeedbackDecision
      actual_root_cause: string
      actual_resolution_steps: string
      outcome_notes: string
    },
  ) =>
    request<ResolutionFeedback>(`/investigations/${investigationId}/feedback`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  recallMemory: (query: string, bankId?: string) => {
    const qs = new URLSearchParams({ query })
    if (bankId) qs.set('bank_id', bankId)
    return request<MemoryQueryResponse>(`/memory/recall?${qs.toString()}`)
  },
  reflectMemory: (query: string, bankId?: string) => {
    const qs = new URLSearchParams({ query })
    if (bankId) qs.set('bank_id', bankId)
    return request<MemoryQueryResponse>(`/memory/reflect?${qs.toString()}`)
  },
}
