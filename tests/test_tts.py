"""TTS 模块单元测试

覆盖音频格式魔数检测与 OpenAI 兼容引擎的合成路径
（response_format 空/非空、超时），用假 client 隔离网络。
"""

import base64

import pytest

from backend.tts.openai import OpenAITTSEngine, _detect_audio_format


class TestDetectAudioFormat:
    def test_mp3_frame_headers(self):
        assert _detect_audio_format(b"\xff\xfb" + b"\x00" * 8) == "mp3"
        assert _detect_audio_format(b"\xff\xf3" + b"\x00" * 8) == "mp3"
        assert _detect_audio_format(b"\xff\xf2" + b"\x00" * 8) == "mp3"

    def test_id3_header(self):
        assert _detect_audio_format(b"ID3\x04\x00") == "mp3"

    def test_wav(self):
        assert _detect_audio_format(b"RIFFxxxxWAVEfmt ") == "wav"

    def test_opus_ogg(self):
        assert _detect_audio_format(b"OggS" + b"\x00" * 8) == "opus"

    def test_flac(self):
        assert _detect_audio_format(b"fLaC" + b"\x00" * 8) == "flac"

    def test_aac_mp4(self):
        assert _detect_audio_format(b"\x00\x00\x00 ftypM4A ") == "aac"

    def test_unknown_falls_back_to_mp3(self):
        assert _detect_audio_format(b"\xde\xad\xbe\xef") == "mp3"


class _FakeSpeech:
    """模拟 AsyncOpenAI.audio.speech.create 的最小接口"""

    def __init__(self, audio: bytes = b"\xff\xfbfake-audio"):
        self._audio = audio
        self.last_kwargs: dict | None = None

    async def create(self, **kwargs):
        self.last_kwargs = kwargs

        class _Resp:
            content = self._audio

        return _Resp()


def _make_engine(response_format: str = "") -> tuple[OpenAITTSEngine, _FakeSpeech]:
    engine = OpenAITTSEngine(api_key="test-key", response_format=response_format)
    fake = _FakeSpeech()
    engine._client = type(
        "_C", (), {"audio": type("_A", (), {"speech": type("_S", (), {"create": fake.create})()})()}
    )()
    return engine, fake


class TestSynthesize:
    async def test_returns_base64_and_detected_format(self):
        engine, fake = _make_engine(response_format="")
        result = await engine.synthesize("你好")
        # response_format 为空时不传该参数，由魔数检测实际格式
        assert "response_format" not in fake.last_kwargs
        assert result["format"] == "mp3"
        assert base64.b64decode(result["audio"]) == b"\xff\xfbfake-audio"

    async def test_explicit_format_passed_through(self):
        engine, fake = _make_engine(response_format="wav")
        result = await engine.synthesize("你好")
        assert fake.last_kwargs["response_format"] == "wav"
        assert result["format"] == "wav"

    async def test_voice_override(self):
        engine, fake = _make_engine()
        await engine.synthesize("你好", voice="nova")
        assert fake.last_kwargs["voice"] == "nova"

    async def test_default_voice_used_without_override(self):
        engine, fake = _make_engine()
        await engine.synthesize("你好")
        assert fake.last_kwargs["voice"] == "alloy"

    async def test_timeout_wrapped_as_timeout_error(self, monkeypatch):
        import asyncio

        engine, _ = _make_engine()

        async def _hang(**kwargs):
            await asyncio.sleep(3600)

        monkeypatch.setattr(engine._client.audio.speech, "create", _hang)
        with pytest.raises(TimeoutError):
            await engine.synthesize("你好")

    async def test_text_length_logged_not_truncated_request(self):
        """长文本完整传入 API（截断只发生在日志层）"""
        engine, fake = _make_engine()
        text = "啊" * 5000
        await engine.synthesize(text)
        assert fake.last_kwargs["input"] == text
