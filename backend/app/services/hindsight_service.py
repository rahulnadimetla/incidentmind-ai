import asyncio
from datetime import datetime, timezone
from typing import Any

import httpx

from app.core.config import get_settings
from app.schemas.schemas import RecalledMemoryItem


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
        timestamp_iso = datetime.now(timezone.utc).isoformat()
        content = (
            f"Verified Incident Resolution [{incident_code}] - {title}\n"
            f"Service: {service_name} | Category: {category} | Severity: {severity}\n"
            f"Error Signature: {error_signature}\n"
            f"Verified Root Cause: {actual_root_cause}\n"
            f"Verified Resolution Steps: {actual_resolution_steps}\n"
            f"Outcome Notes: {outcome_notes or 'Resolved and verified by engineer.'}\n"
            f"Verified By: {engineer_name} at {timestamp_iso}"
        )
        metadata = {
            "incident_id": incident_id,
            "incident_code": incident_code,
            "service_name": service_name,
            "category": category,
            "severity": severity,
            "verified": "true",
            "engineer": engineer_name,
        }
        tags = [
            f"service:{service_name.lower().replace(' ', '-')}",
            f"category:{category.lower()}",
            f"severity:{severity.lower()}",
            "verified_resolution",
        ]

        def _sync_retain():
            client = self._create_client()
            try:
                return client.retain(
                    bank_id=target_bank,
                    content=content,
                    context="verified_incident_resolution",
                    timestamp=timestamp_iso,
                    tags=tags,
                    metadata=metadata,
                )
            finally:
                client.close()

        try:
            result = await asyncio.to_thread(_sync_retain)
            return {"retained": True, "bank_id": target_bank, "raw": str(result)}
        except Exception as exc:
            raise HindsightUnavailableError(f"Hindsight retain failed: {exc}") from exc

    async def recall_incidents(
        self,
        *,
        query: str,
        bank_id: str | None = None,
        limit: int = 4,
    ) -> list[RecalledMemoryItem]:
        target_bank = bank_id or self.settings.hindsight_bank_id

        def _sync_recall():
            client = self._create_client()
            try:
                return client.recall(bank_id=target_bank, query=query)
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
        for item in (raw_results or [])[:limit]:
            if isinstance(item, dict):
                items.append(
                    RecalledMemoryItem(
                        memory_id=item.get("id") or item.get("memory_id"),
                        memory_type=str(item.get("type") or item.get("memory_type") or "experience"),
                        text=str(item.get("text") or item.get("content") or ""),
                        context=item.get("context"),
                        occurred_at=str(item.get("occurred_at") or item.get("timestamp") or "") or None,
                        score=item.get("score"),
                        metadata=item.get("metadata") or {},
                    )
                )
            else:
                items.append(
                    RecalledMemoryItem(
                        memory_id=getattr(item, "id", None),
                        memory_type=str(getattr(item, "type", "experience")),
                        text=str(getattr(item, "text", getattr(item, "content", str(item)))),
                        context=getattr(item, "context", None),
                        occurred_at=str(getattr(item, "occurred_at", "") or "") or None,
                        score=getattr(item, "score", None),
                        metadata=getattr(item, "metadata", None) or {},
                    )
                )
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
            import time

            last_exc: Exception | None = None
            for attempt in range(3):
                client = self._create_client()
                try:
                    return client.reflect(
                        bank_id=target_bank,
                        query=query[:400],
                        budget="low",
                        max_tokens=800,
                        fact_types=["world", "experience"],
                    )
                except Exception as exc:
                    last_exc = exc
                    msg = str(exc)
                    low = msg.lower()
                    if "tokens per day" in low or "(tpd)" in low:
                        raise
                    if ("429" in msg or "rate_limit_exceeded" in msg) and attempt < 2:
                        m = re.search(r"try again in\s+(?:(\d+)h)?\s*(?:(\d+)m)?\s*([0-9]+(?:\.[0-9]+)?)s", msg, flags=re.IGNORECASE)
                        if m:
                            total_s = int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + float(m.group(3) or 0.0)
                            if total_s > 60:
                                raise
                            wait_s = min(45.0, total_s + 1.5)
                        else:
                            wait_s = 12.0 * (attempt + 1)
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
            val = getattr(response, attr, None)
            if val:
                return str(val)
        if isinstance(response, dict):
            for key in ("text", "answer", "response", "content"):
                if response.get(key):
                    return str(response[key])
        return str(response)
