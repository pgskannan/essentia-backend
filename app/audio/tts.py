from typing import Protocol, Dict, Any, Optional, Iterator, List
import time
from io import BytesIO
from xml.sax.saxutils import escape

import boto3
from botocore.exceptions import BotoCoreError, ClientError

# Try to import mutagen for MP3 duration estimation; fall back to None if unavailable
try:
    from mutagen.mp3 import MP3
except Exception:
    MP3 = None

class TTSProvider(Protocol):
    """Abstract interface for TTS providers."""
    def render_text_to_audio(self, text: str, voice: Optional[str] = None, rate: Optional[float] = 1.0) -> bytes:
        """Render a short piece of text to audio bytes (e.g., wav or mp3)."""
        raise NotImplementedError()

    def render_sections(self, sections: List[Dict[str, Any]], voice: Optional[str] = None, rate: Optional[float] = 1.0) -> List[Dict[str, Any]]:
        """Render a list of sections to audio. Returns list of metadata dicts with keys: section_id, audio_bytes, duration_seconds."""
        raise NotImplementedError()

# Dummy provider for test/dev that returns TTS-like bytes and a fake duration
class DummyTTSProvider:
    def render_text_to_audio(self, text: str, voice: Optional[str] = None, rate: Optional[float] = 1.0) -> bytes:
        # simple deterministic pseudo-audio: bytes of text hash
        import hashlib
        return hashlib.sha256((text + (voice or '') + str(rate)).encode('utf-8')).digest()

    def render_sections(self, sections: List[Dict[str, Any]], voice: Optional[str] = None, rate: Optional[float] = 1.0) -> List[Dict[str, Any]]:
        res = []
        for s in sections:
            audio = self.render_text_to_audio(s['text'], voice=voice, rate=rate)
            # naive duration estimate: one second per 10 words, adjusted by rate
            word_count = len(s['text'].split())
            duration = max(1.0, (word_count / 10.0) / (rate or 1.0))
            res.append({'section_id': s['section_id'], 'audio_bytes': audio, 'duration_seconds': duration, 'index': s.get('index', 0)})
        return res


class PollyTTSProvider:
    """AWS Polly-backed TTS provider using Neural engine.

    Behavior and notes:
    - Uses Engine='neural' and supports specifying `voice` (e.g., 'Joanna', 'Matthew').
    - Uses SSML with a <prosody> tag to control speaking rate. `rate` is a float multiplier (1.0 = 100%).
    - Returns MP3 bytes by default and estimates duration using mutagen when available.
    - Retries transient failures with exponential backoff.

    Limitations:
    - Polly has input size limits for SSML text; sections should be reasonably sized (< ~3000 chars). The provider raises if a section is too large.
    """

    def __init__(self, region_name: Optional[str] = None, voice: str = 'Joanna', engine: str = 'neural', output_format: str = 'mp3', max_text_chars: int = 3000, retries: int = 3, backoff: float = 1.0):
        self.voice = voice
        self.engine = engine
        self.output_format = output_format
        self.max_text_chars = max_text_chars
        self.retries = retries
        self.backoff = backoff
        # boto3 polly client
        self.client = boto3.client('polly', region_name=region_name) if region_name else boto3.client('polly')

    def _build_ssml(self, text: str, rate: Optional[float]) -> str:
        # escape XML-sensitive characters; wrap in prosody with percentage rate
        if rate is None:
            rate = 1.0
        try:
            pct = f"{int(rate * 100)}%"
        except Exception:
            pct = str(rate)
        escaped = escape(text)
        # Use <speak> root for SSML
        ssml = f"<speak><prosody rate=\"{pct}\">{escaped}</prosody></speak>"
        return ssml

    def render_text_to_audio(self, text: str, voice: Optional[str] = None, rate: Optional[float] = 1.0) -> bytes:
        voice = voice or self.voice
        # Validate length
        if len(text) > self.max_text_chars:
            raise ValueError(f"Text too long for single Polly request ({len(text)} chars). Split into smaller sections.")

        ssml = self._build_ssml(text, rate)

        last_exc = None
        for attempt in range(self.retries):
            try:
                resp = self.client.synthesize_speech(Engine=self.engine, VoiceId=voice, OutputFormat=self.output_format, Text=ssml, TextType='ssml')
                audio_stream = resp.get('AudioStream')
                if audio_stream is None:
                    raise RuntimeError('Polly returned no AudioStream')
                audio_bytes = audio_stream.read()
                return audio_bytes
            except (BotoCoreError, ClientError, RuntimeError) as e:
                last_exc = e
                if attempt < self.retries - 1:
                    time.sleep(self.backoff * (2 ** attempt))
                    continue
                raise
        # If we exhausted retries
        raise last_exc

    def render_sections(self, sections: List[Dict[str, Any]], voice: Optional[str] = None, rate: Optional[float] = 1.0) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        for s in sections:
            sec_id = s.get('section_id')
            text = s.get('text', '')
            index = s.get('index', 0)
            try:
                audio_bytes = self.render_text_to_audio(text, voice=voice, rate=rate)
                # Estimate duration via mutagen if available and mp3 format
                duration = None
                if MP3 is not None and self.output_format.lower() == 'mp3':
                    try:
                        audio_file = BytesIO(audio_bytes)
                        mp = MP3(audio_file)
                        duration = float(mp.info.length)
                    except Exception:
                        duration = None
                # Fallback naive estimate: 1 sec per 10 words / rate
                if duration is None:
                    word_count = len(text.split())
                    duration = max(1.0, (word_count / 10.0) / (rate or 1.0))
                results.append({'section_id': sec_id, 'audio_bytes': audio_bytes, 'duration_seconds': duration, 'index': index})
            except Exception as e:
                # Do not raise; record failure entry so caller can decide partial success
                results.append({'section_id': sec_id, 'audio_bytes': None, 'duration_seconds': 0.0, 'index': index, 'error': str(e)})
        return results
