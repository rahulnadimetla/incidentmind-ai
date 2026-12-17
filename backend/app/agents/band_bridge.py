from band_rest import (
    AsyncRestClient,
    ChatMessageRequest,
    ChatMessageRequestMentionsItem,
    ChatRoomRequest,
    ParticipantRequest,
)

from app.core.config import get_settings


class BandRoomBridge:
    """Real Band AI REST bridge using verified `band_rest.AsyncRestClient` endpoints."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def _credentials_for_role(self, agent_role: str) -> tuple[str, str]:
        mapping = {
            "incident_commander": (
                self.settings.band_commander_agent_id,
                self.settings.band_commander_api_key,
            ),
            "memory_retriever": (
                self.settings.band_memory_agent_id,
                self.settings.band_memory_api_key,
            ),
            "root_cause_analyst": (
                self.settings.band_analyst_agent_id,
                self.settings.band_analyst_api_key,
            ),
            "critic_verifier": (
                self.settings.band_critic_agent_id,
                self.settings.band_critic_api_key,
            ),
            "resolution_reporter": (
                self.settings.band_reporter_agent_id,
                self.settings.band_reporter_api_key,
            ),
        }
        agent_id, api_key = mapping.get(agent_role, ("", ""))
        if not agent_id or not api_key:
            raise RuntimeError(f"Missing Band AI credentials for agent role '{agent_role}'.")
        return agent_id, api_key

    async def create_incident_room(
        self,
        *,
        incident_code: str,
        title: str,
        roles_to_add: list[str] | None = None,
    ) -> str:
        _, commander_key = self._credentials_for_role("incident_commander")
        client = AsyncRestClient(
            base_url=self.settings.band_rest_url,
            api_key=commander_key,
        )
        resp = await client.agent_api_chats.create_agent_chat(
            chat=ChatRoomRequest(title=f"{incident_code}: {title[:80]}")
        )
        room_id = str(resp.data.id)

        target_roles = roles_to_add or [
            "memory_retriever",
            "root_cause_analyst",
            "critic_verifier",
            "resolution_reporter",
        ]
        for role in target_roles:
            agent_id, _ = self._credentials_for_role(role)
            try:
                await client.agent_api_participants.add_agent_chat_participant(
                    chat_id=room_id,
                    participant=ParticipantRequest(participant_id=agent_id, role="member"),
                )
            except Exception:
                # Participant may already exist in room or peer contacts may handle visibility
                pass
        return room_id

    async def post_agent_handoff(
        self,
        *,
        agent_role: str,
        room_id: str,
        message: str,
        target_agent_role: str | None = None,
    ) -> str | None:
        _, api_key = self._credentials_for_role(agent_role)
        mentions: list[ChatMessageRequestMentionsItem] = []
        if target_agent_role:
            target_id, _ = self._credentials_for_role(target_agent_role)
            mentions.append(
                ChatMessageRequestMentionsItem(
                    id=target_id,
                    kind="mention",
                    name=target_agent_role,
                )
            )

        client = AsyncRestClient(
            base_url=self.settings.band_rest_url,
            api_key=api_key,
        )
        resp = await client.agent_api_messages.create_agent_chat_message(
            chat_id=room_id,
            message=ChatMessageRequest(content=message, mentions=mentions),
        )
        data = getattr(resp, "data", None)
        return str(getattr(data, "id", "")) or None
