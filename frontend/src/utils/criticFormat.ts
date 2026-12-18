import type { CriticVerdict, EvidenceItem } from '../types'

export interface FormattedCriticVerdict {
  summary: string
  unsupportedHypotheses: string[]
  challenges: string[]
}

function dedupeStrings(items: string[] | undefined): string[] {
  const seen = new Set<string>()
  const out: string[] = []
  for (const raw of items || []) {
    const clean = raw.replace(/\s+/g, ' ').trim()
    if (!clean) continue
    const key = clean.toLowerCase()
    if (!seen.has(key)) {
      seen.add(key)
      out.push(clean)
    }
  }
  return out
}

function isRedundantSentence(
  sentence: string,
  evidence: EvidenceItem[],
  hypotheses: string[],
  uncertaintyNotes: string,
): boolean {
  const low = sentence.toLowerCase().trim()
  if (!low) return true

  if (
    /^observed\s+logs\s+establish:/i.test(sentence) ||
    /^unverified\s+hypothesis\s+claims\s+cannot\s+be\s+approved/i.test(sentence) ||
    /^evidence\s+is\s+incomplete:\s+the\s+root\s+cause\s+is\s+probable/i.test(sentence)
  ) {
    return true
  }

  const uncertLow = uncertaintyNotes.toLowerCase().trim()
  if (uncertLow && (low.includes(uncertLow.slice(0, 40)) || uncertLow.includes(low.slice(0, 40)))) {
    return true
  }

  for (const ev of evidence) {
    const claimLow = (ev.claim || '').toLowerCase().trim()
    if (claimLow.length >= 20 && (low.includes(claimLow.slice(0, 32)) || claimLow.includes(low))) {
      return true
    }
  }

  for (const hyp of hypotheses) {
    const hypLow = hyp.toLowerCase().trim()
    if (hypLow.length >= 16 && low.includes(hypLow.slice(0, 28))) {
      return true
    }
  }

  return false
}

export function formatCriticVerdict(
  verdict: CriticVerdict | undefined,
  evidence: EvidenceItem[] = [],
  uncertaintyNotes = '',
): FormattedCriticVerdict {
  const unsupportedHypotheses = dedupeStrings(verdict?.unsupported_claims_flagged)
  const hypSet = new Set(unsupportedHypotheses.map((h) => h.toLowerCase()))
  const uncertLow = uncertaintyNotes.toLowerCase()

  const challenges = dedupeStrings(verdict?.challenges_raised).filter((item) => {
    const low = item.toLowerCase()
    if (hypSet.has(low)) return false
    if (uncertLow && low.length >= 20 && uncertLow.includes(low.slice(0, 32))) return false
    return true
  })

  const rawNotes = (verdict?.verification_notes || '').replace(/\s+/g, ' ').trim()
  const sentences = rawNotes ? rawNotes.split(/(?<=[.!?])\s+/) : []
  const concise = sentences
    .filter((s) => !isRedundantSentence(s, evidence, unsupportedHypotheses, uncertaintyNotes))
    .slice(0, 2)
    .join(' ')
    .trim()

  const summary =
    concise ||
    (verdict?.approved_for_reporting
      ? 'Draft claims align with observed evidence.'
      : unsupportedHypotheses.length > 0
      ? 'Primary cause is not confirmed by logs alone; flagged hypotheses require verification.'
      : 'Verification requires engineer confirmation due to incomplete evidence.')

  return {
    summary,
    unsupportedHypotheses,
    challenges,
  }
}
