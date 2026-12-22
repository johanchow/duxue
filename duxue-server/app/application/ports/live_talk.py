from dataclasses import dataclass, field
from typing import Protocol


class ProviderError(Exception):
    """Transport failure. Do not propagate vendor credentials or request bodies."""


@dataclass(frozen=True)
class Room:
    instance_id: str
    channel_id: str
    user_id: str
    agent_user_id: str
    token: str = field(repr=False)
    agent_id: str = ""
    board_protocol: str | None = None


class TalkProvider(Protocol):
    def start(
        self,
        session_id: str,
        instructions: str,
        *,
        greeting: str | None = None,
        speech_rate: float | None = None,
        recording: bool = False,
    ) -> Room: ...
    def stop(self, instance_id: str) -> None: ...
    def send_text(self, instance_id: str, content: str) -> None: ...
    def board(self, instance_id: str, message_id: str, content: str) -> None: ...
