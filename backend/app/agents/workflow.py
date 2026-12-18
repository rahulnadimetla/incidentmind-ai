from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import json
import math
import re
import time
from typing import Any

from pydantic import ValidationError

try:
    from pydantic_ai.exceptions import UnexpectedModelBehavior
except ImportError:  # pragma: no cover
    UnexpectedModelBehavior = tuple()  # type: ignore[misc,assignment]

from app.agents.groq_agents import (
    build_analyst_agent,
    build_authorized_fallback_model,
    build_commander_agent,
    build_critic_agent,
    build_reporter_agent,
)
from app.agents.schemas import (
    CommanderTriage,
    CriticVerification,
    FinalResolutionReport,
    MemoryRetrievalBundle,
    RootCauseDraft,
)
from app.core.config import get_settings
from app.models.models import Incident
from app.services.hindsight_service import HindsightService, HindsightUnavailableError


@dataclass
class AgentStepRecord:
    step_order: int
    agent_role: str
    agent_display_name: str
    target_agent: str | None
    event_type: str
    transport: str
    summary: str
    payload_json: dict[str, Any] = field(default_factory=dict)
    band_message_id: str | None = None


_SIGNAL_LOG_RE = re.compile(r"(error|warn|fatal|exception|timeout|exhausted|failed|refused|50[0-9]|429|401)", re.I)
_METRIC_LOG_RE = re.compile(
    r"(?:(?:waiting|thread|threads|active|idle|pool|connection|connections|queue|pending|blocked|locked|latency|duration)\b.*\b\d+|\b\d+(?:\.\d+)?\s*(?:waiting|threads|connections|requests|ms\b))",
    re.I,
)


def _compact_logs(raw_logs: str, max_chars: int = 950) -> str:
    lines = [line.rstrip() for line in (raw_logs or "").splitlines() if line.strip()]
    cleaned = "\n".join(lines)
    if len(cleaned) <= max_chars:
        return cleaned
    high_signal = [line for line in lines if _SIGNAL_LOG_RE.search(line) or _METRIC_LOG_RE.search(line)]
    if high_signal:
        prioritized = "\n".join(high_signal)
        if len(prioritized) <= max_chars:
            return prioritized
        head = max_chars // 2 - 20
        tail = max_chars - head - 28
        return f"{prioritized[:head]}\n...[truncated logs]...\n{prioritized[-tail:]}"
    head = max_chars // 2 - 20
    tail = max_chars - head - 28
    return f"{cleaned[:head]}\n...[truncated logs]...\n{cleaned[-tail:]}"


def _compact_memories(
    recalled_dicts: list[dict[str, Any]],
    *,
    max_items: int = 3,
    max_chars: int = 260,
) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in recalled_dicts:
        text = str(m.get("text") or "").strip()
        key = " ".join(text.lower().split())[:160]
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        deduped.append(
            {
                "type": m.get("memory_type"),
                "occurred_at": m.get("occurred_at"),
                "score": round(float(m["score"]), 3) if isinstance(m.get("score"), (int, float)) else None,
                "text": text[:max_chars],
            }
        )
        if len(deduped) >= max_items:
            break
    return deduped


_NO_INFO_PHRASES = (
    "don't have any information",
    "do not have any information",
    "no relevant information",
    "no information on that incident",
    "no matching memories",
    "cannot find any information",
    "no historical incidents",
)


def _is_no_info_reflection(text: str) -> bool:
    cleaned = (text or "").strip().lower()
    if not cleaned:
        return True
    return any(phrase in cleaned for phrase in _NO_INFO_PHRASES)


def _build_grounded_memory_summary(recalled_dicts: list[dict[str, Any]]) -> str:
    if not recalled_dicts:
        return "No historical incidents matched in Hindsight memory bank."
    lines = ["Grounded summary from retrieved Hindsight records:"]
    for idx, item in enumerate(recalled_dicts[:3], start=1):
        mtype = item.get("memory_type") or "experience"
        when = f" ({item['occurred_at']})" if item.get("occurred_at") else ""
        snippet = " ".join(str(item.get("text") or "").split())[:220]
        lines.append(f"{idx}. [{mtype}]{when}: {snippet}")
    return "\n".join(lines)


_CLAIM_STOPWORDS = {
    "about",
    "after",
    "already",
    "also",
    "because",
    "been",
    "being",
    "cause",
    "caused",
    "causes",
    "causing",
    "claim",
    "claims",
    "confirmed",
    "could",
    "current",
    "during",
    "error",
    "errors",
    "evidence",
    "failed",
    "failure",
    "from",
    "have",
    "hypothesis",
    "incident",
    "incomplete",
    "inferred",
    "into",
    "issue",
    "issues",
    "likely",
    "logs",
    "only",
    "possible",
    "probable",
    "probably",
    "problem",
    "related",
    "root",
    "service",
    "should",
    "since",
    "some",
    "status",
    "such",
    "supported",
    "system",
    "that",
    "their",
    "them",
    "then",
    "there",
    "these",
    "this",
    "through",
    "under",
    "until",
    "verified",
    "were",
    "when",
    "where",
    "which",
    "while",
    "with",
    "without",
}

_OVERCLAIMING_CRITIC_RE = re.compile(
    r"[^.?!\n]*\b(?:"
    r"all\s+(?:primary\s+)?claims\s+(?:are|appear\s+to\s+be|remain)\s+(?:fully\s+)?(?:supported|verified|confirmed)"
    r"|(?:fully|completely)\s+supported\s+by\s+observed\s+logs"
    r"|(?:confirmed|verified)\s+by\s+observed\s+logs"
    r"|primary\s+claims\s+are\s+supported\s+by\s+observed\s+logs"
    r")\b[^.?!\n]*[.?!]?",
    re.IGNORECASE,
)

_UNCERTAINTY_GAP_RE = re.compile(
    r"\b(?:differ|differs|unknown|unclear|unverified|not\s+confirmed|unconfirmed|missing|"
    r"incomplete|verify|check|pending|may\s+not|cannot\s+confirm|hypothesis)\b",
    re.IGNORECASE,
)


def _claim_tokens(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9_]{4,}", (text or "").lower())
        if tok not in _CLAIM_STOPWORDS
    }


def _dedupe_strs(items: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in items:
        clean = " ".join(str(raw or "").split())
        if not clean:
            continue
        key = clean.lower()
        if key not in seen:
            seen.add(key)
            out.append(clean)
    return out


def _sanitize_overclaiming_text(text: str) -> str:
    stripped = _OVERCLAIMING_CRITIC_RE.sub("", text or "")
    return re.sub(r"\s{2,}", " ", stripped).strip(" .;,-")


def _analyze_claim_classification(draft: RootCauseDraft) -> dict[str, Any]:
    observed_claims = [ev.claim for ev in draft.evidence if ev.fact_status == "observed_fact"]
    historical_claims = [ev.claim for ev in draft.evidence if ev.fact_status == "historical_verified"]
    hypothesis_claims = [ev.claim for ev in draft.evidence if ev.fact_status == "hypothesis"]

    observed_tokens = set().union(*(_claim_tokens(c) for c in observed_claims)) if observed_claims else set()
    historical_tokens = set().union(*(_claim_tokens(c) for c in historical_claims)) if historical_claims else set()
    verified_tokens = observed_tokens | historical_tokens
    primary_tokens = _claim_tokens(draft.primary_root_cause)

    unverified_root_claims: list[str] = []
    for h_claim in hypothesis_claims:
        h_only_tokens = _claim_tokens(h_claim) - observed_tokens
        if not observed_claims or (h_only_tokens & primary_tokens):
            unverified_root_claims.append(h_claim)

    # Also catch primary root cause statements whose specific causal tokens have zero observed/historical backing
    unbacked_primary_tokens = primary_tokens - verified_tokens
    if not observed_claims or (len(unbacked_primary_tokens) >= 2 and primary_tokens and not hypothesis_claims):
        if not unverified_root_claims and draft.primary_root_cause.strip():
            unverified_root_claims.append(
                "Primary root cause is not directly confirmed by current log evidence."
            )

    uncertainty_gap = bool(_UNCERTAINTY_GAP_RE.search(draft.uncertainty_notes or ""))
    evidence_incomplete = (
        bool(hypothesis_claims)
        or not observed_claims
        or bool(draft.alternative_hypotheses)
        or bool(unverified_root_claims)
        or uncertainty_gap
    )
    return {
        "observed_claims": observed_claims,
        "historical_claims": historical_claims,
        "hypothesis_claims": hypothesis_claims,
        "unverified_root_claims": _dedupe_strs(unverified_root_claims),
        "evidence_incomplete": evidence_incomplete,
    }


_LOG_REFERENCE_RE = re.compile(r"\b(?:INC-\d{4}-\d+|log:\d+)\b", re.IGNORECASE)


def _extract_numeric_tokens(text: str) -> list[str]:
    scrubbed = _LOG_REFERENCE_RE.sub(" ", text or "")
    return re.findall(r"\b\d+(?:\.\d+)?\b", scrubbed)


def _claim_words(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z]{3,}", (text or "").lower())
        if tok not in _CLAIM_STOPWORDS and tok not in {"log", "observed", "evidence", "supported", "unsupported"}
    }


def _has_unverified_numeric_claim(claim: str, raw_logs: str | None) -> bool:
    """Return True when a claim asserts numeric values absent from original submitted logs."""
    if not (raw_logs or "").strip():
        return False
    nums = _extract_numeric_tokens(claim)
    if not nums:
        return False
    return any(not re.search(rf"\b{re.escape(num)}\b", raw_logs) for num in nums)


def _is_numeric_fact_verified_in_logs(claim: str, raw_logs: str | None) -> bool:
    """Return True when a claim cites numeric log facts whose numbers and content words match raw_logs."""
    if not (raw_logs or "").strip():
        return False
    nums = _extract_numeric_tokens(claim)
    if not nums:
        return False
    if any(not re.search(rf"\b{re.escape(num)}\b", raw_logs) for num in nums):
        return False
    words = _claim_words(claim)
    if not words:
        return False
    raw_words = set(re.findall(r"[a-z]{3,}", raw_logs.lower()))
    # Every descriptive word in the flagged claim must be grounded in the submitted logs
    if not words.issubset(raw_words):
        return False
    # Also ensure at least one log line contains the numeric token alongside >=1 descriptive word
    for line in raw_logs.splitlines():
        if any(re.search(rf"\b{re.escape(num)}\b", line) for num in nums):
            line_words = set(re.findall(r"[a-z]{3,}", line.lower()))
            if words & line_words:
                return True
    return False


def _enforce_evidence_hygiene(
    draft: RootCauseDraft,
    recalled_count: int,
    *,
    raw_logs: str | None = None,
) -> RootCauseDraft:
    sanitized_claims = []
    changed_memory_flag = draft.used_historical_memory
    for ev in draft.evidence:
        if recalled_count == 0 and (ev.source == "hindsight_memory" or ev.fact_status == "historical_verified"):
            sanitized_claims.append(
                ev.model_copy(
                    update={
                        "source": "system_inference",
                        "fact_status": "hypothesis",
                        "citation": ev.citation or "no_hindsight_match",
                    }
                )
            )
            changed_memory_flag = False
        elif ev.source == "system_inference" and ev.fact_status != "hypothesis":
            sanitized_claims.append(ev.model_copy(update={"fact_status": "hypothesis"}))
        elif ev.source == "current_logs" and ev.fact_status == "historical_verified":
            if _has_unverified_numeric_claim(ev.claim, raw_logs):
                sanitized_claims.append(
                    ev.model_copy(update={"source": "system_inference", "fact_status": "hypothesis"})
                )
            else:
                sanitized_claims.append(ev.model_copy(update={"fact_status": "observed_fact"}))
        elif ev.fact_status == "observed_fact" and _has_unverified_numeric_claim(ev.claim, raw_logs):
            sanitized_claims.append(
                ev.model_copy(
                    update={
                        "source": "system_inference",
                        "fact_status": "hypothesis",
                        "citation": ev.citation or "unverified_numeric_claim",
                    }
                )
            )
        else:
            sanitized_claims.append(ev)

    deduped_evidence = []
    seen_ev: set[tuple[str, str]] = set()
    for ev in sanitized_claims:
        clean_claim = " ".join((ev.claim or "").split())[:240]
        if not clean_claim:
            continue
        key = (" ".join(clean_claim.lower().split())[:140], ev.fact_status)
        if key in seen_ev:
            continue
        seen_ev.add(key)
        deduped_evidence.append(
            ev.model_copy(
                update={
                    "claim": clean_claim,
                    "citation": (ev.citation or "")[:80],
                }
            )
        )

    # Preserve classification diversity while preventing oversized evidence lists.
    if len(deduped_evidence) > 5:
        selected: list[Any] = []
        used_idx: set[int] = set()
        for status in ("observed_fact", "historical_verified", "hypothesis"):
            for idx, ev in enumerate(deduped_evidence):
                if ev.fact_status == status and idx not in used_idx:
                    selected.append(ev)
                    used_idx.add(idx)
                    break
        for idx, ev in enumerate(deduped_evidence):
            if len(selected) >= 5:
                break
            if idx not in used_idx:
                selected.append(ev)
        deduped_evidence = selected

    cleaned = draft.model_copy(
        update={
            "evidence": deduped_evidence,
            "alternative_hypotheses": _dedupe_strs(draft.alternative_hypotheses)[:3],
            "used_historical_memory": changed_memory_flag,
        }
    )
    audit = _analyze_claim_classification(cleaned)
    requires_qualification = bool(
        audit["hypothesis_claims"] or audit["unverified_root_claims"] or not audit["observed_claims"]
    )
    if requires_qualification:
        primary = re.sub(
            r"^\s*(?:confirmed|verified)\s+(?:root\s+cause)?\s*[:\-]\s*",
            "",
            cleaned.primary_root_cause.strip(),
            flags=re.IGNORECASE,
        )
        if not re.search(r"\b(?:probable|not\s+confirmed|unconfirmed|likely|suspected)\b", primary, re.IGNORECASE):
            primary = f"Probable (not confirmed): {primary}"
        elif "not confirmed" not in primary.lower() and "unconfirmed" not in primary.lower():
            primary = f"{primary} (probable, not confirmed)"

        uncert = (cleaned.uncertainty_notes or "").strip()
        gap_note = "Evidence is incomplete: the root cause is probable but not confirmed."
        if "not confirmed" not in uncert.lower() and "unconfirmed" not in uncert.lower():
            uncert = f"{uncert} {gap_note}".strip()
        cleaned = cleaned.model_copy(update={"primary_root_cause": primary, "uncertainty_notes": uncert})
    return cleaned


def _compact_draft_for_downstream(draft: RootCauseDraft, *, include_steps: bool = False) -> str:
    """Serialize the exact canonical RootCauseDraft evidence concisely without dropping numeric facts."""
    compact_evidence: list[dict[str, str]] = [
        {
            "source": ev.source,
            "fact_status": ev.fact_status,
            "claim": ev.claim,
            "citation": ev.citation,
        }
        for ev in draft.evidence[:5]
    ]

    payload: dict[str, Any] = {
        "primary_root_cause": " ".join((draft.primary_root_cause or "").split())[:200],
        "alternative_hypotheses": _dedupe_strs(draft.alternative_hypotheses)[:2],
        "evidence": compact_evidence,
        "confidence_score": draft.confidence_score,
        "uncertainty_notes": " ".join((draft.uncertainty_notes or "").split())[:200],
        "used_historical_memory": draft.used_historical_memory,
    }
    if include_steps:
        payload["recommended_steps"] = [
            {
                "step_number": s.step_number,
                "action": " ".join((s.action or "").split())[:100],
                "risk_level": s.risk_level,
            }
            for s in (draft.recommended_steps or [])[:3]
        ]
    return json.dumps(payload)


def _enforce_critic_consistency(
    draft: RootCauseDraft,
    verdict: CriticVerification,
    *,
    raw_logs: str | None = None,
) -> CriticVerification:
    audit = _analyze_claim_classification(draft)
    observed_claims: list[str] = audit["observed_claims"]
    hypothesis_claims: list[str] = audit["hypothesis_claims"]
    unverified_root_claims: list[str] = audit["unverified_root_claims"]
    has_verified_fact = bool(observed_claims or audit["historical_claims"])
    evidence_incomplete: bool = audit["evidence_incomplete"]

    llm_flagged = [
        c
        for c in verdict.unsupported_claims_flagged
        if str(c).strip() and not _is_numeric_fact_verified_in_logs(str(c), raw_logs)
    ]
    cleaned_challenges = [
        c
        for c in verdict.challenges_raised
        if str(c).strip() and not _is_numeric_fact_verified_in_logs(str(c), raw_logs)
    ]
    auto_flagged = hypothesis_claims + unverified_root_claims
    all_flagged = _dedupe_strs(llm_flagged + auto_flagged)

    must_reject_approval = bool(
        all_flagged or not has_verified_fact or (verdict.approved_for_reporting and evidence_incomplete)
    )
    was_erroneously_approved = bool(verdict.approved_for_reporting and must_reject_approval)

    notes = (verdict.verification_notes or "").strip()
    if raw_logs and notes:
        # Remove sentences that falsely claim a verified numeric log fact is unsupported.
        kept_from_notes: list[str] = []
        for sent in re.split(r"(?<=[.!?])\s+", notes):
            s_clean = sent.strip()
            if not s_clean:
                continue
            if "unsupported" in s_clean.lower() and _extract_numeric_tokens(s_clean):
                # Check if any falsely-flagged numeric log item is the subject of this sentence
                dropped_false_flags = [
                    c for c in verdict.unsupported_claims_flagged if _is_numeric_fact_verified_in_logs(str(c), raw_logs)
                ]
                if any(
                    all(tok in s_clean.lower() for tok in _extract_numeric_tokens(df))
                    and (_claim_words(df) & _claim_words(s_clean))
                    for df in dropped_false_flags
                ):
                    continue
            kept_from_notes.append(s_clean)
        notes = " ".join(kept_from_notes).strip()

    handoff = (verdict.handoff_message or "").strip()
    if all_flagged or evidence_incomplete or not has_verified_fact:
        notes = _sanitize_overclaiming_text(notes)
        handoff = _sanitize_overclaiming_text(handoff)

    if must_reject_approval:
        # Keep the Critic verdict concise without repeating evidence claims,
        # hypothesis bullets (listed separately), or uncertainty explanations.
        sentences = re.split(r"(?<=[.!?])\s+", notes) if notes else []
        skip_terms = [c.lower()[:32] for c in (observed_claims + all_flagged) if len(c.strip()) >= 16]
        kept_sentences: list[str] = []
        for sent in sentences:
            s_clean = sent.strip()
            s_low = s_clean.lower()
            if not s_clean:
                continue
            if any(term in s_low for term in skip_terms):
                continue
            if "evidence is incomplete" in s_low or "may differ from" in s_low:
                continue
            kept_sentences.append(s_clean)
            if len(kept_sentences) >= 2:
                break

        concise_notes = " ".join(kept_sentences).strip()
        if not concise_notes:
            concise_notes = (
                "Primary cause is not confirmed by logs alone; flagged hypotheses require verification."
                if all_flagged
                else "Evidence is insufficient to confirm root cause; engineer verification required."
            )
        elif all_flagged and "unconfirmed" not in concise_notes.lower() and "not confirmed" not in concise_notes.lower():
            concise_notes = f"{concise_notes} Flagged hypotheses remain unconfirmed.".strip()

        if not handoff:
            handoff = "Root cause probable (not confirmed); verify flagged hypotheses before approval."
        elif "probable" not in handoff.lower() and "not confirmed" not in handoff.lower():
            handoff = f"{handoff}. Root cause is probable but not confirmed.".strip()

        new_confidence = (
            min(verdict.adjusted_confidence_score, 0.65)
            if was_erroneously_approved
            else verdict.adjusted_confidence_score
        )
        return verdict.model_copy(
            update={
                "approved_for_reporting": False,
                "challenges_raised": cleaned_challenges,
                "unsupported_claims_flagged": all_flagged,
                "adjusted_confidence_score": new_confidence,
                "verification_notes": concise_notes,
                "handoff_message": handoff,
            }
        )

    return verdict.model_copy(
        update={
            "challenges_raised": cleaned_challenges,
            "unsupported_claims_flagged": all_flagged,
            "verification_notes": notes or (
                "Observed log metrics verified against submitted logs." if has_verified_fact else verdict.verification_notes
            ),
        }
    )


def _enforce_report_integrity(
    draft: RootCauseDraft,
    verdict: CriticVerification,
    report: FinalResolutionReport,
) -> FinalResolutionReport:
    audit = _analyze_claim_classification(draft)
    observed_claims: list[str] = audit["observed_claims"]
    historical_claims: list[str] = audit["historical_claims"]
    hypothesis_claims: list[str] = audit["hypothesis_claims"]
    evidence_incomplete: bool = audit["evidence_incomplete"] or not verdict.approved_for_reporting

    hypothesis_keys = {h.lower() for h in (hypothesis_claims + draft.alternative_hypotheses)}
    filtered_verified: list[str] = []
    demoted_hypotheses: list[str] = []
    for fact in report.verified_facts:
        f_clean = fact.strip()
        if not f_clean:
            continue
        f_low = f_clean.lower()
        is_hypothesis_leak = any(hk in f_low or f_low in hk for hk in hypothesis_keys if len(hk) >= 8)
        if is_hypothesis_leak:
            demoted_hypotheses.append(f_clean)
        else:
            filtered_verified.append(f_clean)

    if not filtered_verified:
        filtered_verified = _dedupe_strs(observed_claims + historical_claims)

    all_hypotheses = _dedupe_strs(
        list(report.hypotheses) + demoted_hypotheses + hypothesis_claims + list(draft.alternative_hypotheses)
    )

    summary = _sanitize_overclaiming_text(report.executive_summary) if evidence_incomplete else report.executive_summary
    markdown = _sanitize_overclaiming_text(report.report_markdown) if evidence_incomplete else report.report_markdown

    if evidence_incomplete:
        if "probable" not in summary.lower() and "not confirmed" not in summary.lower():
            summary = f"Probable (not confirmed): {summary or draft.primary_root_cause}".strip()
        extra_sections: list[str] = []
        if "not confirmed" not in markdown.lower() and "unconfirmed" not in markdown.lower():
            extra_sections.append(
                "\n\n### Verification Status\n"
                "- **Probable, not confirmed:** Current evidence is incomplete; hypotheses are separated from verified facts."
            )
        uncert = (draft.uncertainty_notes or "").strip()
        if uncert and uncert[:40].lower() not in markdown.lower():
            extra_sections.append(f"\n\n### Uncertainty & Gaps\n- {uncert}")
        missing_alts = [
            alt for alt in draft.alternative_hypotheses if alt.strip() and alt[:35].lower() not in markdown.lower()
        ]
        if missing_alts:
            alts_md = "\n".join(f"- {alt}" for alt in missing_alts)
            extra_sections.append(f"\n\n### Alternative Hypotheses\n{alts_md}")
        if extra_sections:
            markdown = f"{markdown}{''.join(extra_sections)}".strip()

    return report.model_copy(
        update={
            "executive_summary": summary,
            "verified_facts": filtered_verified,
            "hypotheses": all_hypotheses,
            "report_markdown": markdown,
        }
    )


def _record_is_current_incident(
    item: dict[str, Any],
    *,
    incident_id: str,
    incident_code: str,
) -> bool:
    meta = item.get("metadata") or {}
    if incident_id and str(meta.get("incident_id") or "").strip() == incident_id:
        return True
    if incident_code:
        if str(meta.get("incident_code") or "").strip().lower() == incident_code.lower():
            return True
        code_pat = re.compile(rf"\b{re.escape(incident_code)}\b", re.IGNORECASE)
        if code_pat.search(str(item.get("text") or "")) or code_pat.search(str(item.get("context") or "")):
            return True
    return False


_QUOTA_COOLDOWN_UNTIL: dict[str, tuple[float, bool, str]] = {}


def clear_quota_cooldowns() -> None:
    """Clear in-process quota cooldown tracking (used in tests)."""
    _QUOTA_COOLDOWN_UNTIL.clear()


def _agent_model_name(agent: Any) -> str:
    return str(getattr(getattr(agent, "model", None), "model_name", "") or "unknown")


def _active_cooldown(model_name: str) -> tuple[int, bool, str] | None:
    entry = _QUOTA_COOLDOWN_UNTIL.get(model_name)
    if entry is None:
        return None
    until_ts, is_daily, reason = entry
    remaining = int(math.ceil(until_ts - time.monotonic()))
    if remaining <= 0:
        _QUOTA_COOLDOWN_UNTIL.pop(model_name, None)
        return None
    return remaining, is_daily, reason


def _record_cooldown(model_name: str, retry_after: int | None, is_daily: bool, reason: str) -> None:
    if model_name == "unknown":
        return
    duration = min(float(retry_after) if retry_after else (300.0 if is_daily else 30.0), 3600.0)
    _QUOTA_COOLDOWN_UNTIL[model_name] = (time.monotonic() + max(1.0, duration), is_daily, reason)


class GroqQuotaExhaustedError(RuntimeError):
    """Raised when Groq rate or daily token quota is exhausted."""

    def __init__(
        self,
        message: str,
        *,
        retry_after_seconds: int | None = None,
        is_daily_limit: bool = False,
    ) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds
        self.is_daily_limit = is_daily_limit


class StructuredOutputValidationError(RuntimeError):
    """Raised when an LLM fails to produce valid/complete structured JSON."""

    def __init__(self, message: str, *, is_token_truncation: bool = False) -> None:
        super().__init__(message)
        self.is_token_truncation = is_token_truncation


def _is_structured_output_error(exc: Exception) -> tuple[bool, bool]:
    """Return (is_structured_output_error, is_token_truncation)."""
    parts: list[str] = []
    cur: BaseException | None = exc
    depth = 0
    truncation = False
    typed_match = False
    while cur is not None and depth < 5:
        if isinstance(cur, (UnexpectedModelBehavior, ValidationError, json.JSONDecodeError)):
            typed_match = True
        parts.append(str(cur))
        body = getattr(cur, "body", None)
        if body is not None:
            parts.append(str(body))
        cur = getattr(cur, "__cause__", None) or getattr(cur, "__context__", None)
        depth += 1

    combined = " ".join(parts).lower()
    if "max completion tokens reached" in combined or (
        "max_tokens" in combined and "json" in combined
    ) or "completion tokens" in combined and "valid document" in combined:
        truncation = True

    is_struct = truncation or typed_match or any(
        marker in combined
        for marker in (
            "json_validate_failed",
            "failed to generate json",
            "failed_generation",
            "exceeded maximum retries",
            "invalid json",
            "eof while parsing",
        )
    )
    return is_struct, truncation


def _extract_retry_after_seconds(exc: Exception) -> int | None:
    for candidate in (exc, getattr(exc, "__cause__", None)):
        if candidate is None:
            continue
        headers = getattr(candidate, "headers", None)
        if headers is None and getattr(candidate, "response", None) is not None:
            headers = getattr(candidate.response, "headers", None)
        if headers and hasattr(headers, "get"):
            ra = headers.get("retry-after") or headers.get("Retry-After")
            if ra:
                try:
                    return max(1, int(math.ceil(float(str(ra).strip()))))
                except ValueError:
                    pass

    msg = str(exc)
    m = re.search(
        r"try again in\s+(?:(\d+)h)?\s*(?:(\d+)m)?\s*([0-9]+(?:\.[0-9]+)?)s",
        msg,
        flags=re.IGNORECASE,
    )
    if m:
        hours = int(m.group(1) or 0)
        mins = int(m.group(2) or 0)
        secs = float(m.group(3) or 0.0)
        return max(1, int(math.ceil(hours * 3600 + mins * 60 + secs)))
    return None


def _is_rate_limit_exception(exc: Exception) -> bool:
    msg = str(exc).lower()
    if getattr(exc, "status_code", None) == 429:
        return True
    if "429" in msg or "rate_limit_exceeded" in msg or "rate limit reached" in msg:
        return True
    return "tokens per day" in msg or "(tpd)" in msg


def _is_daily_or_hard_quota(msg: str, retry_after: int | None) -> bool:
    low = msg.lower()
    if "tokens per day" in low or "(tpd)" in low:
        return True
    if retry_after is not None and retry_after > 60:
        return True
    return False


async def _try_authorized_fallback(agent: Any, prompt: str, failed_model: str) -> Any | None:
    if not hasattr(agent, "override"):
        return None
    fallback_model = build_authorized_fallback_model(failed_model)
    if fallback_model is None:
        return None
    if _active_cooldown(str(fallback_model.model_name)) is not None:
        return None
    with agent.override(model=fallback_model):
        return await agent.run(prompt)


async def _run_agent_with_rate_limit_retry(agent: Any, prompt: str, *, max_attempts: int = 2) -> Any:
    model_name = _agent_model_name(agent)
    cooldown = _active_cooldown(model_name)
    if cooldown is not None:
        remaining, is_daily, reason = cooldown
        fb_res = await _try_authorized_fallback(agent, prompt, model_name)
        if fb_res is not None:
            return fb_res
        raise GroqQuotaExhaustedError(
            f"{reason} (cooldown active; retry after ~{remaining}s). No AI output was fabricated.",
            retry_after_seconds=remaining,
            is_daily_limit=is_daily,
        )

    last_exc: Exception | None = None
    active_prompt = prompt
    brevity_retried = False
    override_max_tokens: int | None = None

    for attempt in range(max_attempts):
        try:
            if override_max_tokens is not None and hasattr(agent, "override"):
                base_settings = dict(getattr(agent, "model_settings", None) or {})
                base_settings["max_tokens"] = override_max_tokens
                with agent.override(model_settings=base_settings):
                    return await agent.run(active_prompt)
            return await agent.run(active_prompt)
        except Exception as exc:
            last_exc = exc
            msg = str(exc)

            is_struct_err, is_truncation = _is_structured_output_error(exc)
            if is_struct_err:
                if not brevity_retried and attempt < max_attempts - 1:
                    brevity_retried = True
                    active_prompt = (
                        f"{prompt}\n\n"
                        "CRITICAL: Output a single COMPLETE valid JSON object matching the schema. "
                        "Keep strings brief (<=120 chars) and lists <=3 items."
                    )
                    if is_truncation and hasattr(agent, "override"):
                        cur_settings = getattr(agent, "model_settings", None)
                        cur_cap = cur_settings.get("max_tokens") if isinstance(cur_settings, dict) else None
                        if isinstance(cur_cap, int) and cur_cap < 1800:
                            override_max_tokens = min(1800, cur_cap + 350)
                    continue
                if is_truncation:
                    raise StructuredOutputValidationError(
                        "Groq structured JSON output failed (json_validate_failed: max completion tokens "
                        "reached before generating valid JSON). Investigation stopped without fabricating results.",
                        is_token_truncation=True,
                    ) from exc
                raise StructuredOutputValidationError(
                    "LLM structured JSON output failed validation after retry (invalid or incomplete JSON). "
                    "Investigation stopped without fabricating results.",
                    is_token_truncation=False,
                ) from exc

            if not _is_rate_limit_exception(exc):
                raise

            retry_after = _extract_retry_after_seconds(exc)
            is_daily = _is_daily_or_hard_quota(msg, retry_after)
            # Fail fast on daily (TPD) quota exhaustion instead of hanging in retries.
            if is_daily:
                wait_hint = f" Retry after ~{retry_after}s." if retry_after else ""
                err_msg = (
                    f"Groq daily token limit (TPD) exhausted.{wait_hint} "
                    "Please wait for quota reset or update billing/model settings; no AI output was fabricated."
                )
                _record_cooldown(model_name, retry_after, True, "Groq daily token limit (TPD) exhausted")
                fb_res = await _try_authorized_fallback(agent, prompt, model_name)
                if fb_res is not None:
                    return fb_res
                raise GroqQuotaExhaustedError(
                    err_msg,
                    retry_after_seconds=retry_after,
                    is_daily_limit=True,
                ) from exc

            # Single-request payload oversized without a rolling window reset cannot be cured by sleeping.
            if "request too large" in msg.lower() and "used " not in msg.lower() and "try again in" not in msg.lower():
                raise GroqQuotaExhaustedError(
                    f"Groq request exceeded model TPM ceiling: {msg}",
                    retry_after_seconds=retry_after,
                    is_daily_limit=False,
                ) from exc

            if attempt >= max_attempts - 1:
                _record_cooldown(model_name, retry_after, False, "Groq rate limit reached (HTTP 429)")
                fb_res = await _try_authorized_fallback(agent, prompt, model_name)
                if fb_res is not None:
                    return fb_res
                wait_hint = f" Retry-After: {retry_after}s." if retry_after else ""
                raise GroqQuotaExhaustedError(
                    f"Groq rate limit reached (HTTP 429) after {max_attempts} attempts.{wait_hint} "
                    "Wait briefly before retrying; no AI output was fabricated.",
                    retry_after_seconds=retry_after,
                    is_daily_limit=False,
                ) from exc

            wait_s = min(45.0, float(retry_after) + 1.0) if retry_after is not None else float(10 * (attempt + 1))
            await asyncio.sleep(wait_s)
    if last_exc:
        raise last_exc


@dataclass
class WorkflowResult:
    collaboration_backend: str
    band_room_id: str | None
    root_cause_summary: str
    confidence_score: float
    confidence_explanation: str
    uncertainty_notes: str
    evidence_json: list[dict[str, Any]]
    recommended_steps_json: list[dict[str, Any]]
    recalled_memories_json: list[dict[str, Any]]
    hindsight_reflection: str
    critic_verdict_json: dict[str, Any]
    final_report_markdown: str
    events: list[AgentStepRecord]


async def run_five_agent_workflow(
    incident: Incident,
    *,
    mode: str,
    use_band: bool = False,
) -> WorkflowResult:
    """Execute the 5-agent investigation pipeline for Mode A (no memory) or Mode B (with Hindsight)."""
    settings = get_settings()
    band_room_id: str | None = None
    transport = "pydantic_ai_groq"
    collaboration_backend = "pydantic_ai_groq"

    if use_band:
        if not settings.band_configured:
            raise RuntimeError(
                "Band AI 5-agent collaboration was requested, but BAND_*_AGENT_ID / BAND_*_API_KEY "
                "credentials are not configured in .env. Register all 5 agents in Band Desktop / Band AI "
                "and populate .env, or uncheck 'Use Band AI Room' to run via local PydanticAI+Groq pipeline."
            )
        from app.agents.band_bridge import BandRoomBridge

        bridge = BandRoomBridge()
        band_room_id = await bridge.create_incident_room(
            incident_code=incident.incident_code,
            title=incident.title,
        )
        transport = "band_ai_room"
        collaboration_backend = "band_ai_room"

    events: list[AgentStepRecord] = []
    step_num = 1

    async def record_event(
        *,
        role: str,
        display_name: str,
        target: str | None,
        event_type: str,
        summary: str,
        payload: dict[str, Any],
        step_transport: str = transport,
    ) -> None:
        nonlocal step_num
        band_msg_id: str | None = None
        if use_band and band_room_id:
            from app.agents.band_bridge import BandRoomBridge

            bridge = BandRoomBridge()
            mention = f"@{target} " if target else ""
            target_role_map = {
                "incident-commander": "incident_commander",
                "memory-retriever": "memory_retriever",
                "root-cause-analyst": "root_cause_analyst",
                "critic-verifier": "critic_verifier",
                "resolution-reporter": "resolution_reporter",
            }
            band_msg_id = await bridge.post_agent_handoff(
                agent_role=role,
                room_id=band_room_id,
                message=f"[{display_name}] {mention}{summary}",
                target_agent_role=target_role_map.get(target or ""),
            )
        events.append(
            AgentStepRecord(
                step_order=step_num,
                agent_role=role,
                agent_display_name=display_name,
                target_agent=target,
                event_type=event_type,
                transport=step_transport,
                summary=summary,
                payload_json=payload,
                band_message_id=band_msg_id,
            )
        )
        step_num += 1

    incident_header = (
        f"Incident: {incident.incident_code} | {incident.title[:120]}\n"
        f"Service: {incident.service_name} ({incident.environment}) | {incident.category}/{incident.severity}\n"
        f"Sig: {(incident.error_signature or '')[:180]}"
    )

    # 1. Agent 1: Incident Commander
    commander = build_commander_agent()
    commander_prompt = (
        f"Triage:\n{incident_header}\n"
        f"Desc: {(incident.description or '')[:240]}\n"
        f"Logs:\n{_compact_logs(incident.raw_logs, 950)}"
    )
    cmd_res = await _run_agent_with_rate_limit_retry(commander, commander_prompt)
    triage: CommanderTriage = cmd_res.output
    await record_event(
        role="incident_commander",
        display_name="Agent 1: Incident Commander",
        target="memory-retriever",
        event_type="handoff",
        summary=triage.handoff_message_to_memory_agent,
        payload=triage.model_dump(),
    )

    # 2. Agent 2: Memory Retrieval Agent (Hindsight)
    recalled_dicts: list[dict[str, Any]] = []
    reflection_text = ""
    if mode == "with_memory":
        hindsight = HindsightService()
        try:
            recalled_items = await hindsight.recall_incidents(
                query=f"{incident.service_name} {triage.memory_search_query} {incident.error_signature}",
                limit=3,
                exclude_incident_id=incident.id,
                exclude_incident_code=incident.incident_code,
            )
            recalled_dicts = [
                m.model_dump()
                for m in recalled_items
                if not _record_is_current_incident(
                    m.model_dump(),
                    incident_id=incident.id,
                    incident_code=incident.incident_code,
                )
            ]
            if recalled_dicts:
                try:
                    raw_reflection = await hindsight.reflect_on_incidents(
                        query=(
                            f"Recurring root causes and verified fixes for {incident.service_name}: "
                            f"{(incident.error_signature or incident.title)[:160]}"
                        )
                    )
                    if _is_no_info_reflection(raw_reflection):
                        reflection_text = _build_grounded_memory_summary(recalled_dicts)
                    else:
                        reflection_text = raw_reflection
                except HindsightUnavailableError:
                    reflection_text = _build_grounded_memory_summary(recalled_dicts)
                bundle = MemoryRetrievalBundle(
                    hindsight_status="recalled",
                    search_query_used=triage.memory_search_query,
                    recalled_count=len(recalled_dicts),
                    historical_matches=recalled_dicts,
                    reflection_summary=reflection_text,
                    handoff_message_to_analyst=(
                        f"Retrieved {len(recalled_dicts)} historical Hindsight record(s) and synthesized reflection."
                    ),
                )
            else:
                bundle = MemoryRetrievalBundle(
                    hindsight_status="no_matches",
                    search_query_used=triage.memory_search_query,
                    recalled_count=0,
                    historical_matches=[],
                    reflection_summary="No historical incidents matched in Hindsight memory bank.",
                    handoff_message_to_analyst="No historical precedent found in Hindsight; analyze from raw logs only.",
                )
        except HindsightUnavailableError as exc:
            bundle = MemoryRetrievalBundle(
                hindsight_status="unavailable",
                search_query_used=triage.memory_search_query,
                recalled_count=0,
                historical_matches=[],
                reflection_summary=str(exc),
                handoff_message_to_analyst=f"Hindsight unavailable ({exc}); proceeding without historical matches.",
            )
    else:
        bundle = MemoryRetrievalBundle(
            hindsight_status="skipped_mode_a",
            search_query_used=triage.memory_search_query,
            recalled_count=0,
            historical_matches=[],
            reflection_summary="Mode A (Without Hindsight Memory) active — historical recall intentionally disabled.",
            handoff_message_to_analyst="Mode A baseline: analyze strictly from current logs without Hindsight.",
        )

    await record_event(
        role="memory_retriever",
        display_name="Agent 2: Memory Retrieval Agent",
        target="root-cause-analyst",
        event_type="memory_recall",
        summary=bundle.handoff_message_to_analyst,
        payload={
            "hindsight_status": bundle.hindsight_status,
            "recalled_count": bundle.recalled_count,
            "reflection_summary": bundle.reflection_summary,
        },
        step_transport="hindsight_client" if mode == "with_memory" else transport,
    )

    # 3. Agent 3: Root Cause Analyst
    canonical_logs = _compact_logs(incident.raw_logs, 850)
    analyst = build_analyst_agent()
    concise_memories = _compact_memories(recalled_dicts, max_items=3, max_chars=260)
    triage_compact = json.dumps(
        {
            "domain": triage.suspected_domain,
            "signals": triage.key_log_signals[:5],
        }
    )
    memory_block = (
        f"Hindsight={bundle.hindsight_status}({bundle.recalled_count})\n"
        f"Memories={json.dumps(concise_memories)}\n"
        f"Reflect={(bundle.reflection_summary or '')[:350]}"
    )
    analyst_res = await _run_agent_with_rate_limit_retry(
        analyst,
        f"{incident_header}\n"
        f"Logs:\n{canonical_logs}\n"
        f"Triage={triage_compact}\n"
        f"{memory_block}",
    )
    draft: RootCauseDraft = _enforce_evidence_hygiene(
        analyst_res.output, len(recalled_dicts), raw_logs=incident.raw_logs
    )
    await record_event(
        role="root_cause_analyst",
        display_name="Agent 3: Root Cause Analyst",
        target="critic-verifier",
        event_type="hypothesis",
        summary=draft.handoff_message_to_critic or f"Drafted RCA ({round(draft.confidence_score * 100)}% confidence).",
        payload=draft.model_dump(),
    )

    # 4. Agent 4: Critic & Verification Agent (with up to 1 revision loop)
    critic = build_critic_agent()
    critic_memories = _compact_memories(recalled_dicts, max_items=3, max_chars=180)
    draft_for_critic = _compact_draft_for_downstream(draft, include_steps=False)
    critic_res = await _run_agent_with_rate_limit_retry(
        critic,
        f"Verify draft (concise complete JSON).\n"
        f"{incident_header}\n"
        f"Logs:\n{canonical_logs}\n"
        f"Memories={json.dumps(critic_memories)}\n"
        f"Draft={draft_for_critic}",
    )
    llm_requested_revision = not critic_res.output.approved_for_reporting
    verdict: CriticVerification = _enforce_critic_consistency(
        draft, critic_res.output, raw_logs=incident.raw_logs
    )
    revised_by_analyst = False

    if llm_requested_revision and not verdict.approved_for_reporting:
        await record_event(
            role="critic_verifier",
            display_name="Agent 4: Critic & Verification Agent",
            target="root-cause-analyst",
            event_type="critique",
            summary=f"Challenged draft: {verdict.verification_notes}",
            payload=verdict.model_dump(),
        )
        critic_feedback_compact = json.dumps(
            {
                "challenges": verdict.challenges_raised[:3],
                "unsupported": verdict.unsupported_claims_flagged[:3],
                "notes": verdict.verification_notes[:180],
            }
        )
        prev_draft_compact = _compact_draft_for_downstream(draft, include_steps=True)
        revised_res = await _run_agent_with_rate_limit_retry(
            analyst,
            f"Revise draft concisely (complete JSON).\n"
            f"{incident_header}\n"
            f"Logs:\n{canonical_logs}\n"
            f"Critic={critic_feedback_compact}\n"
            f"PrevDraft={prev_draft_compact}\n"
            f"Memories={json.dumps(critic_memories)}",
        )
        draft = _enforce_evidence_hygiene(
            revised_res.output, len(recalled_dicts), raw_logs=incident.raw_logs
        )
        revised_by_analyst = True
        if verdict.unsupported_claims_flagged:
            note = "Critic flagged unverified claims; treat uncorroborated items strictly as hypotheses."
            if note not in (draft.uncertainty_notes or ""):
                draft = draft.model_copy(
                    update={"uncertainty_notes": f"{draft.uncertainty_notes} {note}".strip()}
                )
        verdict = _enforce_critic_consistency(draft, verdict, raw_logs=incident.raw_logs)
        await record_event(
            role="root_cause_analyst",
            display_name="Agent 3: Root Cause Analyst (Revision)",
            target="critic-verifier",
            event_type="hypothesis",
            summary="Submitted revised root cause analysis addressing Critic challenges.",
            payload=draft.model_dump(),
        )

    await record_event(
        role="critic_verifier",
        display_name="Agent 4: Critic & Verification Agent",
        target="resolution-reporter",
        event_type="critique",
        summary=verdict.handoff_message or verdict.verification_notes,
        payload={**verdict.model_dump(), "revised_by_analyst": revised_by_analyst},
    )

    # 5. Agent 5: Resolution & Reporting Agent
    reporter = build_reporter_agent()
    draft_for_report = _compact_draft_for_downstream(draft, include_steps=False)
    critic_for_report = json.dumps(
        {
            "approved": verdict.approved_for_reporting,
            "confidence": verdict.adjusted_confidence_score,
            "flagged": verdict.unsupported_claims_flagged[:3],
            "notes": verdict.verification_notes[:160],
        }
    )
    report_res = await _run_agent_with_rate_limit_retry(
        reporter,
        f"Concise complete JSON report (report_markdown <=110 words; recommended_steps=[]).\n"
        f"Mode={mode} | Matches={len(recalled_dicts)}\n"
        f"{incident_header}\n"
        f"Draft={draft_for_report}\n"
        f"Critic={critic_for_report}",
    )
    report: FinalResolutionReport = _enforce_report_integrity(draft, verdict, report_res.output)
    await record_event(
        role="resolution_reporter",
        display_name="Agent 5: Resolution & Reporting Agent",
        target="incident-commander",
        event_type="final_report",
        summary=report.executive_summary,
        payload={
            "verified_facts": report.verified_facts,
            "hypotheses": report.hypotheses,
            "historical_lessons_applied": report.historical_lessons_applied,
            "human_approval_required_notice": report.human_approval_required_notice,
        },
    )

    final_confidence = min(draft.confidence_score, verdict.adjusted_confidence_score)

    return WorkflowResult(
        collaboration_backend=collaboration_backend,
        band_room_id=band_room_id,
        root_cause_summary=draft.primary_root_cause,
        confidence_score=final_confidence,
        confidence_explanation=draft.confidence_explanation,
        uncertainty_notes=draft.uncertainty_notes,
        evidence_json=[e.model_dump() for e in draft.evidence],
        recommended_steps_json=[s.model_dump() for s in report.recommended_steps or draft.recommended_steps],
        recalled_memories_json=recalled_dicts,
        hindsight_reflection=bundle.reflection_summary,
        critic_verdict_json={**verdict.model_dump(), "revised_by_analyst": revised_by_analyst},
        final_report_markdown=report.report_markdown,
        events=events,
    )
