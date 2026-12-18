import asyncio
from datetime import datetime, timezone
import hashlib
import time
from typing import Any

import httpx

from app.core.config import get_settings
from app.schemas.schemas import RecalledMemoryItem


_RECALL_CACHE_TTL_SECONDS = 30.0
_RECALL_CACHE: dict[tuple[str, str, int], tuple[float, list[RecalledMemoryItem]]] = {}
_RETAINED_FINGERPRINTS: set[str] = set()


def clear_hindsight_caches() -> None:
    """Clear process-local Hindsight deduplication and recall caches (used in tests)."""
    _RECALL_CACHE.clear()
    _RETAINED_FINGERPRINTS.clear()


class HindsightUnavailableError(RuntimeError):
    pass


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
            for key in [k for k in _RECALL_CACHE if k[0] == target_bank]:
                _RECALL_CACHE.pop(key, None)
            return {"retained": True, "deduplicated": False, "bank_id": target_bank, "raw": str(result)}
        except Exception as exc:
            raise HindsightUnavailableError(f"Hindsight retain failed: {exc}") from exc

    async def recall_incidents(
        self,
        *,
        query: str,
        bank_id: str | None = None,
        limit: int = 3,
    ) -> list[RecalledMemoryItem]:
        target_bank = bank_id or self.settings.hindsight_bank_id
        norm_query = " ".join((query or "").split())[:260]
        cache_key = (target_bank, norm_query.lower(), limit)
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

    async def reflect_on_incidents(
        self,
        *,
        query: str,
        bank_id: str | None = None,
    ) -> str:
        target_bank = bank_id or self.settings.hindsight_bank_id

        def _sync_reflect():
            import re

            last_exc: Exception | None = None
            for attempt in range(2):
                client = self._create_client()
                try:
                    return client.reflect(
                        bank_id=target_bank,
                        query=query[:300],
                        budget="mid",
                        max_tokens=600,
                        fact_types=["world", "experience", "observation"],
                    )
                except Exception as exc:
                    last_exc = exc
                    msg = str(exc)
                    low = msg.lower()
                    if "tokens per day" in low or "(tpd)" in low:
                        raise
                    if ("429" in msg or "rate_limit_exceeded" in msg) and attempt == 0:
                        m = re.search(r"try again in\s+(?:(\d+)h)?\s*(?:(\d+)m)?\s*([0-9]+(?:\.[0-9]+)?)s", msg, flags=re.IGNORECASE)
                        if m:
                            total_s = int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + float(m.group(3) or 0.0)
                            if total_s > 60:
                                raise
                            wait_s = min(45.0, total_s + 1.5)
                        else:
                            wait_s = 10.0
                        time.sleep(wait_s)
                        continue
                    raise
                finally:
                    client.close()
            if last_exc:
                raise last_exc

        try:
            response = await asyncio.to_thread(_sync_reflect)
        except Exception as exc:
            raise HindsightUnavailableError(f"Hindsight reflect failed: {exc}") from exc

        if isinstance(response, str):
            return response
        for attr in ("text", "answer", "response", "content"):
            if hasattr(response, attr):
                val = getattr(response, attr)
                if val is not None:
                    return str(val)
        if isinstance(response, dict):
            for key in ("text", "answer", "response", "content"):
                if key in response and response[key] is not None:
                    return str(response[key])
        return str(response)
