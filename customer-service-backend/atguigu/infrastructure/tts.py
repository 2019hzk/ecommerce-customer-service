import asyncio
import logging
import threading
import time

import dashscope
from dashscope.audio.tts_v2 import ResultCallback, SpeechSynthesizer, VoiceEnrollmentService

from atguigu.conf.config import settings

logger = logging.getLogger(__name__)

dashscope.api_key = settings.llm_api_key
dashscope.base_websocket_api_url = "wss://dashscope.aliyuncs.com/api-ws/v1/inference"


class _StreamCallback(ResultCallback):
    def __init__(self):
        self.chunks: list[bytes] = []
        self.error: str | None = None
        self._done = threading.Event()

    def on_open(self):
        pass

    def on_data(self, data: bytes):
        self.chunks.append(data)

    def on_error(self, message: str):
        self.error = message

    def on_complete(self):
        self._done.set()

    def on_close(self):
        self._done.set()

    def on_event(self, message: str):
        pass


async def synthesize_speech(text: str) -> bytes:
    _ensure_voice_ready()
    callback = _StreamCallback()

    def _run():
        synthesizer = SpeechSynthesizer(
            model=settings.tts_model,
            voice=settings.tts_voice,
            callback=callback,
        )
        synthesizer.call(text)

    await asyncio.to_thread(_run)
    await asyncio.to_thread(callback._done.wait)

    if callback.error:
        raise RuntimeError(f"TTS synthesis failed: {callback.error}")
    return b"".join(callback.chunks)


def enroll_custom_voice(audio_url: str, prefix: str = "myvoice", target_model: str = "cosyvoice-v3-flash") -> str:
    """Create a custom cloned voice and poll until it's ready.

    Returns the voice_id for use with SpeechSynthesizer.
    """
    service = VoiceEnrollmentService()
    voice_id = service.create_voice(target_model=target_model, prefix=prefix, url=audio_url)
    logger.info("Voice enrollment submitted. voice_id=%s request_id=%s", voice_id, service.get_last_request_id())

    max_attempts = 30
    poll_interval = 10
    for attempt in range(max_attempts):
        time.sleep(poll_interval)
        voice_info = service.query_voice(voice_id=voice_id)
        status = voice_info.get("status")
        logger.info("Polling voice status: attempt %s/%s status=%s", attempt + 1, max_attempts, status)
        if status == "OK":
            logger.info("Voice enrollment completed successfully. voice_id=%s", voice_id)
            return voice_id
        if status == "UNDEPLOYED":
            raise RuntimeError(f"Voice enrollment failed with status UNDEPLOYED. Check audio quality.")

    raise TimeoutError(f"Voice enrollment timed out after {max_attempts * poll_interval}s. voice_id={voice_id}")


_voice_ensured = False


def _ensure_voice_ready() -> None:
    """Ensure a valid voice_id is configured. Call once before first synthesis."""
    global _voice_ensured
    if _voice_ensured:
        return
    _voice_ensured = True

    if settings.tts_voice:
        logger.info("Using configured TTS voice: %s", settings.tts_voice)
        return

    audio_url = settings.tts_voice_audio_url
    if not audio_url:
        raise RuntimeError(
            "No TTS voice configured. Set TTS_VOICE with a voice_id, "
            "or set TTS_VOICE_AUDIO_URL to enroll a custom voice."
        )

    logger.info("No TTS voice set — enrolling custom voice from audio URL: %s", audio_url)
    voice_id = enroll_custom_voice(audio_url=audio_url, prefix=settings.tts_voice_prefix, target_model=settings.tts_model)
    settings.tts_voice = voice_id
    logger.info("Custom voice enrolled and ready: %s", voice_id)
