"""IMS call control only. The application never proxies microphone data."""

from alibabacloud_ice20201109 import models
from alibabacloud_ice20201109.client import Client
from alibabacloud_tea_openapi.utils_models import Config
from darabonba.exceptions import RetryError, ValidateException
from Tea.exceptions import TeaException

from app.application.ports.live_talk import ProviderError, Room

# SDK and transport errors may contain access signatures. Map them before logging.
_SDK_ERRORS = (
    TeaException,
    RetryError,
    ValidateException,
    OSError,
    ValueError,
    TypeError,
    AttributeError,
)


class IMS:
    def __init__(
        self,
        client: Client,
        agent_id: str,
        *,
        recorded_agent_id: str = "",
        caption_board: bool = False,
    ):
        self.caption_board = caption_board
        self.client = client
        self.agent_id = agent_id
        self.recorded_agent_id = recorded_agent_id

    @classmethod
    def connect(
        cls,
        region,
        agent_id,
        key,
        secret,
        *,
        recorded_agent_id: str = "",
        caption_board: bool = False,
    ):
        config = Config(
            region_id=region,
            access_key_id=key,
            access_key_secret=secret,
            connect_timeout=5000,
            read_timeout=10000,
        )
        return cls(
            Client(config),
            agent_id,
            recorded_agent_id=recorded_agent_id,
            caption_board=caption_board,
        )

    def start(
        self,
        session_id: str,
        instructions: str,
        *,
        greeting: str | None = None,
        speech_rate: float | None = None,
        recording: bool = False,
    ) -> Room:
        target_agent_id = self.recorded_agent_id if recording else self.agent_id
        if not target_agent_id:
            raise ProviderError()
        use_caption_board = self.caption_board and not recording
        # Wire format for the workflow whose TTS node filters Chinese square brackets.
        if use_caption_board and "【板书：内容】" not in instructions:
            instructions += (
                "\n面板输出协议：需要展示文字时，在回答最前面输出一个【板书：内容】，"
                "将内容替换成不超过1200字的纯文本，不嵌套或省略括号。"
                "括号外是语音，不重复板书内容。不需要展示时只输出语音。"
            )
        tts_config = (
            models.AIAgentConfigTtsConfig(speech_rate=speech_rate)
            if speech_rate is not None and speech_rate != 1.0
            else None
        )
        request = models.GenerateAIAgentCallRequest(
            aiagent_id=target_agent_id,
            session_id=session_id,
            user_id=session_id.replace("-", ""),
            expire=1800,
            agent_config=models.AIAgentConfig(
                greeting=greeting,
                user_online_timeout=60,
                user_offline_timeout=30,
                asr_config=models.AIAgentConfigAsrConfig(
                    vad_model="near_meeting_16k",
                    vad_level=11,
                    vad_duration=400,
                ),
                turn_detection_config=models.AIAgentConfigTurnDetectionConfig(
                    mode="Semantic",
                    eagerness="Medium",
                ),
                tts_config=tts_config,
                llm_config=models.AIAgentConfigLlmConfig(
                    llm_system_prompt=instructions
                ),
            ),
        )
        try:
            result = self.client.generate_aiagent_call(request).body
            room = Room(
                result.instance_id,
                result.channel_id,
                result.user_id,
                result.aiagent_user_id,
                result.token,
                target_agent_id,
                "caption_v1" if use_caption_board else None,
            )
            if not all(
                (
                    room.instance_id,
                    room.channel_id,
                    room.user_id,
                    room.agent_user_id,
                    room.token,
                    room.agent_id,
                )
            ):
                if room.instance_id:
                    self.stop(room.instance_id)
                raise ProviderError()
            return room
        except _SDK_ERRORS:
            raise ProviderError() from None

    def stop(self, instance_id: str):
        try:
            self.client.stop_aiagent_instance(
                models.StopAIAgentInstanceRequest(instance_id=instance_id)
            )
        except _SDK_ERRORS:
            raise ProviderError() from None

    def send_text(self, instance_id: str, content: str):
        try:
            self.client.send_aiagent_text(
                models.SendAIAgentTextRequest(instance_id=instance_id, text=content)
            )
        except _SDK_ERRORS:
            raise ProviderError() from None

    def board(self, instance_id: str, message_id: str, content: str):
        import json

        message = json.dumps(
            {"type": "board_message", "message_id": message_id, "content": content},
            ensure_ascii=False,
        )
        if len(message.encode()) > 8192:
            raise ProviderError()
        try:
            self.client.send_aiagent_data_channel_message(
                models.SendAIAgentDataChannelMessageRequest(
                    instance_id=instance_id, message=message
                )
            )
        except _SDK_ERRORS:
            raise ProviderError() from None
