import asyncio
from datetime import datetime, timezone
import hashlib
import math
import re
import time
from typing import Any

import httpx

from app.core.config import get_settings
from app.schemas.schemas import RecalledMemoryItem


_RECALL_CACHE_TTL_SECONDS = 30.0
_RECALL_CACHE: dict[tuple[str, str, int], tuple[float, list[RecalledMemoryItem]]] = {}
_REFLECT_CACHE: dict[tuple[str, str], tuple[float, str]] = {}
_REFLECT_COOLDOWN_UNTIL: tuple[float, int | None, bool, str] | None = None
_RETAINED_FINGERPRINTS: set[str] = set()


def clear_hindsight_caches() -> None:
    """Clear process-local Hindsight deduplication, cache, and cooldown state (used in tests)."""
    global _REFLECT_COOLDOWN_UNTIL
    _RECALL_CACHE.clear()
    _REFLECT_CACHE.clear()
    _RETAINED_FINGERPRINTS.clear()
    _REFLECT_COOLDOWN_UNTIL = None


class HindsightUnavailableError(RuntimeError):
    pass


class HindsightQuotaExhaustedError(HindsightUnavailableError):
    """Raised when Hindsight Reflect fails due to provider HTTP 429 / quota limits."""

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

    m = re.search(
        r"try again in\s+(?:(\d+)h)?\s*(?:(\d+)m)?\s*([0-9]+(?:\.[0-9]+)?)s",
        str(exc),
        flags=re.IGNORECASE,
    )
    if m:
        hours = int(m.group(1) or 0)
        mins = int(m.group(2) or 0)
        secs = float(m.group(3) or 0.0)
        return max(1, int(math.ceil(hours * 3600 + mins * 60 + secs)))
    return None


def _is_quota_or_rate_limit_error(msg: str) -> bool:
    low = msg.lower()
    return (
        "429" in low
        or "rate_limit_exceeded" in low
        or "rate limit reached" in low
        or "quota exhausted" in low
        or "tokens per day" in low
        or "(tpd)" in low
    )


class HindsightService:
    """Wrapper around official `hindsight-client` for retain, recall, and reflect."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def _normalized_base_url(self) -> str:
        base = self.settings.hindsight_base_url.rstrip("/")
        if base.endswith("/v1"):
            base = base[:-3]
        return base

    def _create_client(self):
        from hindsight_client import Hindsight

        kwargs: dict[str, Any] = {"base_url": self._normalized_base_url()}
        if self.settings.hindsight_api_key:
            kwargs["api_key"] = self.settings.hindsight_api_key
        return Hindsight(**kwargs)

    async def check_health(self) -> tuple[bool, str | None]:
        base = self._normalized_base_url()
        headers = {}
        if self.settings.hindsight_api_key:
            headers["Authorization"] = f"Bearer {self.settings.hindsight_api_key}"
        try:
            async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as http:
                health_resp = await http.get(f"{base}/health")
                if health_resp.status_code != 200:
                    return False, (
                        f"Hindsight Memory API /health at {base}/health returned HTTP {health_resp.status_code} "
                        "(expected 200). If using Hindsight Cloud, set HINDSIGHT_BASE_URL=https://api.hindsight.vectorize.io."
                    )
                try:
                    health_body = health_resp.json()
                    if isinstance(health_body, dict) and health_body.get("status") not in (None, "healthy", "ok"):
                        return False, f"Hindsight server at {base}/health reported status '{health_body.get('status')}'."
                except ValueError:
                    pass
                if self.settings.hindsight_api_key:
                    banks_resp = await http.get(f"{base}/v1/default/banks", headers=headers)
                    if banks_resp.status_code in (401, 403):
                        return False, f"Hindsight authentication/scope error ({banks_resp.status_code}): {banks_resp.text[:180]}"
                    if banks_resp.status_code >= 400:
                        return False, f"Hindsight Memory API error ({banks_resp.status_code}): {banks_resp.text[:180]}"
                return True, None
        except Exception as exc:
            return False, f"Cannot reach Hindsight server at {base}: {exc}"

    async def retain_verified_resolution(
        self,
        *,
        incident_id: str,
        incident_code: str,
        title: str,
        service_name: str,
        category: str,
        severity: str,
        error_signature: str,
        actual_root_cause: str,
        actual_resolution_steps: str,
        outcome_notes: str,
        engineer_name: str,
        bank_id: str | None = None,
    ) -> dict[str, Any]:
        if (
            not (engineer_name or "").strip()
            or len((actual_root_cause or "").strip()) < 5
            or len((actual_resolution_steps or "").strip()) < 5
        ):
            raise ValueError("Verified engineer name, root cause, and resolution steps are required for Hindsight retain.")
        target_bank = bank_id or self.settings.hindsight_bank_id
        norm_cause = " ".join((actual_root_cause or "").lower().split())
        norm_steps = " ".join((actual_resolution_steps or "").lower().split())
        fp_src = f"{target_bank}|{incident_code.strip().lower()}|{norm_cause}|{norm_steps}"
        fingerprint = hashlib.sha256(fp_src.encode("utf-8")).hexdigest()

        if fingerprint in _RETAINED_FINGERPRINTS:
            return {"retained": True, "deduplicated": True, "bank_id": target_bank, "raw": "skipped_duplicate"}

        timestamp_iso = datetime.now(timezone.utc).isoformat()
        content = (
            f"Verified Incident [{incident_code}] {title[:140]}\n"
            f"Service: {service_name} | Category: {category} | Severity: {severity}\n"
            f"Error: {(error_signature or '')[:220]}\n"
            f"Verified Root Cause: {actual_root_cause.strip()[:450]}\n"
            f"Verified Resolution: {actual_resolution_steps.strip()[:500]}\n"
            f"Outcome: {(outcome_notes.strip() or 'Verified by engineer.')[:250]}"
        )
        metadata = {
            "incident_id": incident_id,
            "incident_code": incident_code,
            "service_name": service_name,
            "category": category,
            "severity": severity,
            "verified": "true",
            "engineer": engineer_name,
            "fingerprint": fingerprint[:16],
        }
        tags = [
            f"service:{service_name.lower().replace(' ', '-')}",
            f"category:{category.lower()}",
            f"severity:{severity.lower()}",
            "verified_resolution",
        ]
        document_id = f"{incident_code.lower()}-{fingerprint[:12]}"

        def _sync_retain():
            client = self._create_client()
            try:
                return client.retain(
                    bank_id=target_bank,
                    content=content,
                    context="verified_incident_resolution",
                    timestamp=timestamp_iso,
                    document_id=document_id,
                    tags=tags,
                    metadata=metadata,
                )
            finally:
                client.close()

        try:
            result = await asyncio.to_thread(_sync_retain)
            _RETAINED_FINGERPRINTS.add(fingerprint)
            for key in [k for k in _RECALL_CACHE if k[0] == target_bank or k[0].startswith(f"{target_bank}|")]:
                _RECALL_CACHE.pop(key, None)
            for key in [k for k in _REFLECT_CACHE if k[0] == target_bank or k[0].startswith(f"{target_bank}|")]:
                _REFLECT_CACHE.pop(key, None)
            return {"retained": True, "deduplicated": False, "bank_id": target_bank, "raw": str(result)}
        except Exception as exc:
            raise HindsightUnavailableError(f"Hindsight retain failed: {exc}") from exc

    async def recall_incidents(
        self,
        *,
        query: str,
        bank_id: str | None = None,
        limit: int = 3,
        exclude_incident_id: str | None = None,
        exclude_incident_code: str | None = None,
    ) -> list[RecalledMemoryItem]:
        target_bank = bank_id or self.settings.hindsight_bank_id
        norm_query = " ".join((query or "").split())[:260]
        excl_id = (exclude_incident_id or "").strip()
        excl_code = (exclude_incident_code or "").strip()
        cache_key = (f"{target_bank}|{excl_id}|{excl_code.lower()}", norm_query.lower(), limit)
        cached = _RECALL_CACHE.get(cache_key)
        if cached is not None:
            ts, cached_items = cached
            if (time.monotonic() - ts) < _RECALL_CACHE_TTL_SECONDS:
                return [item.model_copy(deep=True) for item in cached_items]

        def _sync_recall():
            client = self._create_client()
            try:
                return client.recall(
                    bank_id=target_bank,
                    query=norm_query,
                    types=["world", "experience", "observation"],
                    max_tokens=900,
                    budget="mid",
                )
            finally:
                client.close()

        try:
            response = await asyncio.to_thread(_sync_recall)
        except Exception as exc:
            raise HindsightUnavailableError(f"Hindsight recall failed: {exc}") from exc

        raw_results = getattr(response, "results", None)
        if raw_results is None and isinstance(response, dict):
            raw_results = response.get("results", [])
        if raw_results is None and isinstance(response, list):
            raw_results = response

        items: list[RecalledMemoryItem] = []
        seen_texts: set[str] = set()
        for item in raw_results or []:
            if isinstance(item, dict):
                candidate = RecalledMemoryItem(
                    memory_id=item.get("id") or item.get("memory_id"),
                    memory_type=str(item.get("type") or item.get("memory_type") or "experience"),
                    text=str(item.get("text") or item.get("content") or ""),
                    context=item.get("context"),
                    occurred_at=str(item.get("occurred_at") or item.get("timestamp") or "") or None,
                    score=item.get("score"),
                    metadata=item.get("metadata") or {},
                )
            else:
                candidate = RecalledMemoryItem(
                    memory_id=getattr(item, "id", None),
                    memory_type=str(getattr(item, "type", "experience")),
                    text=str(getattr(item, "text", getattr(item, "content", str(item)))),
                    context=getattr(item, "context", None),
                    occurred_at=str(getattr(item, "occurred_at", "") or "") or None,
                    score=getattr(item, "score", None),
                    metadata=getattr(item, "metadata", None) or {},
                )
            meta = candidate.metadata or {}
            if excl_id and str(meta.get("incident_id") or "").strip() == excl_id:
                continue
            if excl_code:
                code_pat = re.compile(rf"\b{re.escape(excl_code)}\b", re.IGNORECASE)
                if str(meta.get("incident_code") or "").strip().lower() == excl_code.lower():
                    continue
                if code_pat.search(candidate.text or "") or code_pat.search(candidate.context or ""):
                    continue
            dedup_key = " ".join(candidate.text.lower().split())[:180]
            if dedup_key and dedup_key in seen_texts:
                continue
            if dedup_key:
                seen_texts.add(dedup_key)
            items.append(candidate)
            if len(items) >= limit:
                break

        _RECALL_CACHE[cache_key] = (time.monotonic(), [item.model_copy(deep=True) for item in items])
        return items

    async def _try_configured_fallback_reflect(
        self,
        *,
        query: str,
        bank_id: str,
    ) -> str | None:
        from pydantic_ai import Agent
        from pydantic_ai.models.groq import GroqModelSettings

        from app.agents.groq_agents import build_authorized_fallback_model

        fallback_model = build_authorized_fallback_model(self.settings.groq_fast_model or self.settings.groq_model)
        if fallback_model is None:
            return None

        recalled = await self.recall_incidents(query=query, bank_id=bank_id, limit=3)
        if not recalled:
            return ""

        memories_text = "\n".join(f"- [{m.memory_type}] {m.text[:240]}" for m in recalled)
        agent = Agent(
            fallback_model,
            model_settings=GroqModelSettings(max_tokens=350, groq_service_tier="on_demand"),
            retries=1,
            system_prompt=(
                "Synthesize only the provided Hindsight memories into a concise recurring root-cause "
                "and verified-fix summary (<=120 words). Never invent facts beyond the memories."
            ),
        )
        res = await agent.run(f"Query: {query}\nMemories:\n{memories_text}")
        return str(res.output).strip()

    async def reflect_on_incidents(
        self,
        *,
        query: str,
        bank_id: str | None = None,
    ) -> str:
        global _REFLECT_COOLDOWN_UNTIL

        target_bank = bank_id or self.settings.hindsight_bank_id
        norm_query = " ".join((query or "").split())[:220]
        cache_key = (target_bank, norm_query.lower())

        cached = _REFLECT_CACHE.get(cache_key)
        if cached is not None:
            ts, cached_text = cached
            if (time.monotonic() - ts) < _RECALL_CACHE_TTL_SECONDS:
                return cached_text

        if _REFLECT_COOLDOWN_UNTIL is not None:
            until_ts, _, is_daily, reason = _REFLECT_COOLDOWN_UNTIL
            remaining = int(math.ceil(until_ts - time.monotonic()))
            if remaining > 0:
                try:
                    fb_text = await self._try_configured_fallback_reflect(query=norm_query, bank_id=target_bank)
                    if fb_text is not None:
                        if fb_text:
                            _REFLECT_CACHE[cache_key] = (time.monotonic(), fb_text)
                        return fb_text
                except Exception:
                    pass
                raise HindsightQuotaExhaustedError(
                    f"{reason} (cooldown active; retry after ~{remaining}s).",
                    retry_after_seconds=remaining,
                    is_daily_limit=is_daily,
                )
            _REFLECT_COOLDOWN_UNTIL = None

        def _sync_reflect():
            global _REFLECT_COOLDOWN_UNTIL
            last_exc: Exception | None = None
            for attempt in range(3):
                client = self._create_client()
                try:
                    return client.reflect(
                        bank_id=target_bank,
                        query=norm_query,
                        budget="mid",
                        max_tokens=450,
                        fact_types=["world", "experience"],
                        exclude_mental_models=True,
                    )
                except Exception as exc:
                    last_exc = exc
                    msg = str(exc)
                    if not _is_quota_or_rate_limit_error(msg):
                        raise

                    retry_after = _extract_retry_after_seconds(exc)
                    low = msg.lower()
                    is_daily = "tokens per day" in low or "(tpd)" in low or (retry_after is not None and retry_after > 60)
                    if is_daily:
                        duration = min(float(retry_after or 300), 3600.0)
                        _REFLECT_COOLDOWN_UNTIL = (
                            time.monotonic() + max(1.0, duration),
                            retry_after,
                            True,
                            "Groq daily token limit (TPD) exhausted during Hindsight reflect",
                        )
                        raise HindsightQuotaExhaustedError(
                            f"Hindsight reflect quota exhausted (HTTP 429 / TPD): {msg}",
                            retry_after_seconds=retry_after,
                            is_daily_limit=True,
                        ) from exc

                    if attempt < 2:
                        exp_backoff = 8.0 * (2**attempt)
                        wait_s = min(45.0, max(float(retry_after) + 1.0 if retry_after else 0.0, exp_backoff))
                        time.sleep(wait_s)
                        continue

                    duration = min(float(retry_after or 30), 120.0)
                    _REFLECT_COOLDOWN_UNTIL = (
                        time.monotonic() + max(1.0, duration),
                        retry_after,
                        False,
                        "Groq TPM rate limit reached during Hindsight reflect",
                    )
                    raise HindsightQuotaExhaustedError(
                        f"Hindsight reflect rate limited (HTTP 429) after 3 attempts: {msg}",
                        retry_after_seconds=retry_after,
                        is_daily_limit=False,
                    ) from exc
                finally:
                    client.close()
            if last_exc:
                raise last_exc

        try:
            response = await asyncio.to_thread(_sync_reflect)
        except HindsightQuotaExhaustedError as exc:
            try:
                fb_text = await self._try_configured_fallback_reflect(query=norm_query, bank_id=target_bank)
                if fb_text is not None:
                    if fb_text:
                        _REFLECT_CACHE[cache_key] = (time.monotonic(), fb_text)
                    return fb_text
            except Exception:
                pass
            raise exc
        except Exception as exc:
            if _is_quota_or_rate_limit_error(str(exc)):
                ra = _extract_retry_after_seconds(exc)
                raise HindsightQuotaExhaustedError(
                    f"Hindsight reflect rate limited: {exc}",
                    retry_after_seconds=ra,
                    is_daily_limit="tokens per day" in str(exc).lower() or "(tpd)" in str(exc).lower(),
                ) from exc
            raise HindsightUnavailableError(f"Hindsight reflect failed: {exc}") from exc

        text_out = ""
        if isinstance(response, str):
            text_out = response
        else:
            extracted = None
            for attr in ("text", "answer", "response", "content"):
                if hasattr(response, attr):
                    val = getattr(response, attr)
                    if val is not None:
                        extracted = str(val)
                        break
            if extracted is None and isinstance(response, dict):
                for key in ("text", "answer", "response", "content"):
                    if key in response and response[key] is not None:
                        extracted = str(response[key])
                        break
            text_out = extracted if extracted is not None else str(response)

        _REFLECT_CACHE[cache_key] = (time.monotonic(), text_out)
        return text_out
