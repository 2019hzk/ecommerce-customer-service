from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    # LLM
    llm_api_key: str
    llm_model: str
    llm_base_url: str

    # 数据库
    database_url: str

    # 商城 API
    commerce_api_base_url: str

    # TTS（DashScope CosyVoice，智能客服推荐 cosyvoice-v3-flash）
    tts_model: str = "cosyvoice-v3-flash"
    tts_voice: str = ""
    tts_voice_audio_url: str = ""
    tts_voice_prefix: str = "myvoice"

    # 服务器
    app_host: str
    app_port: int


settings = Settings()


if __name__ == '__main__':
    print(settings.llm_base_url)
