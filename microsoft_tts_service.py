"""Microsoft TTS integrations:
1. Community edge-tts (free, no API key, MP3 output, rate/pitch/volume).
2. Official Azure AI Speech REST API (SSML, WAV/MP3/PCM, emotion styles).
"""

from __future__ import annotations

import asyncio
import html
import os
import time
from typing import Any

import requests

# Simple in-memory cache for Edge voice list (changes rarely)
_EDGE_VOICES_CACHE: dict[str, Any] = {"ts": 0.0, "voices": []}
_EDGE_CACHE_TTL = 3600.0


def resolve_azure_creds(
    azure_key: str | None = None,
    azure_region: str | None = None,
    azure_endpoint: str | None = None,
) -> tuple[str, str, str]:
    key = (azure_key or "").strip() or os.getenv("AZURE_SPEECH_KEY", "").strip()
    region = (azure_region or "").strip() or os.getenv("AZURE_SPEECH_REGION", "").strip()
    endpoint = (azure_endpoint or "").strip() or os.getenv("AZURE_SPEECH_ENDPOINT", "").strip()

    if not key:
        raise ValueError("缺少 AZURE_SPEECH_KEY，请在右上角「⚙️ 连接设置」或 .env 中填写。")
    if not region and not endpoint:
        raise ValueError("缺少 AZURE_SPEECH_REGION（例如 eastasia / eastus / chinaeast2）。")

    if endpoint:
        base = endpoint.rstrip("/")
    elif region.lower().startswith("china"):
        base = f"https://{region}.tts.speech.azure.cn"
    else:
        base = f"https://{region}.tts.speech.microsoft.com"

    return key, region, base


def _rate_to_pct(rate: float | None) -> str:
    val = 1.0 if rate is None else float(rate)
    pct = round((val - 1.0) * 100)
    pct = max(-50, min(100, pct))
    return f"{pct:+d}%"


def _pitch_to_hz(pitch: float | None) -> str:
    """Map multiplier 0.5..2.0 to Edge/Azure pitch offset in Hz (roughly -50Hz..+50Hz)."""
    val = 1.0 if pitch is None else float(pitch)
    hz = round((val - 1.0) * 50)
    hz = max(-50, min(50, hz))
    return f"{hz:+d}Hz"


def _volume_to_pct(volume: int | None) -> str:
    """Map 0..100 slider (default 50 = neutral) to -50%..+50%."""
    val = 50 if volume is None else int(volume)
    pct = max(-50, min(50, val - 50))
    return f"{pct:+d}%"


def _azure_output_format(audio_format: str, sample_rate: int) -> tuple[str, str]:
    fmt = (audio_format or "mp3").lower()
    sr = int(sample_rate or 24000)

    if fmt == "wav":
        if sr >= 48000:
            return "riff-48khz-16bit-mono-pcm", "wav"
        if sr <= 16000:
            return "riff-16khz-16bit-mono-pcm", "wav"
        return "riff-24khz-16bit-mono-pcm", "wav"

    if fmt == "pcm":
        if sr >= 48000:
            return "raw-48khz-16bit-mono-pcm", "pcm"
        if sr <= 16000:
            return "raw-16khz-16bit-mono-pcm", "pcm"
        return "raw-24khz-16bit-mono-pcm", "pcm"

    # MP3 default
    if sr >= 48000:
        return "audio-48khz-96kbitrate-mono-mp3", "mp3"
    if sr <= 16000:
        return "audio-16khz-64kbitrate-mono-mp3", "mp3"
    return "audio-24khz-96kbitrate-mono-mp3", "mp3"


# ---------- Edge-TTS ----------

def _sort_voice_key(v: dict[str, Any]) -> tuple[int, str]:
    loc = (v.get("locale") or "").lower()
    if loc == "zh-cn":
        rank = 0
    elif loc.startswith("zh-hk") or loc.startswith("zh-tw"):
        rank = 1
    elif loc.startswith("zh"):
        rank = 2
    elif loc.startswith("en-"):
        rank = 3
    elif loc.startswith("ja-") or loc.startswith("ko-"):
        rank = 4
    else:
        rank = 5
    return (rank, v.get("id") or "")


async def _fetch_edge_voices_async() -> list[dict[str, Any]]:
    import edge_tts

    raw = await edge_tts.list_voices()
    out: list[dict[str, Any]] = []
    for item in raw:
        short_name = item.get("ShortName", "")
        locale = item.get("Locale", "")
        gender = item.get("Gender", "")
        gender_zh = "女" if gender == "Female" else ("男" if gender == "Male" else gender)
        tag = item.get("VoiceTag") or {}
        cats = tag.get("ContentCategories") or []
        pers = tag.get("VoicePersonalities") or []
        friendly = item.get("FriendlyName") or short_name
        # Extract neat display name (e.g. zh-CN-XiaoxiaoNeural -> Xiaoxiao)
        parts = short_name.split("-")
        display = parts[-1].replace("Neural", "") if len(parts) >= 3 else short_name
        style_desc = " / ".join(list(cats) + list(pers)) or friendly
        out.append(
            {
                "id": short_name,
                "name": f"{display} ({locale})",
                "gender": gender_zh,
                "locale": locale,
                "languages": locale,
                "category": " / ".join(cats) if cats else locale,
                "style": style_desc,
                "styles": [],
                "source": "edge",
            }
        )
    out.sort(key=_sort_voice_key)
    return out


def list_edge_voices(force_refresh: bool = False) -> list[dict[str, Any]]:
    now = time.monotonic()
    if not force_refresh and _EDGE_VOICES_CACHE["voices"] and (now - _EDGE_VOICES_CACHE["ts"]) < _EDGE_CACHE_TTL:
        return _EDGE_VOICES_CACHE["voices"]
    voices = asyncio.run(_fetch_edge_voices_async())
    _EDGE_VOICES_CACHE["ts"] = now
    _EDGE_VOICES_CACHE["voices"] = voices
    return voices


async def _synthesize_edge_async(
    text: str,
    voice: str,
    rate: str,
    pitch: str,
    volume: str,
) -> bytes:
    import edge_tts

    comm = edge_tts.Communicate(
        text=text,
        voice=voice,
        rate=rate,
        pitch=pitch,
        volume=volume,
    )
    chunks: list[bytes] = []
    async for chunk in comm.stream():
        if chunk.get("type") == "audio":
            data = chunk.get("data")
            if data:
                chunks.append(data)
    audio = b"".join(chunks)
    if not audio:
        raise RuntimeError("Edge-TTS 返回音频为空，请检查网络、音色名或稍后重试。")
    return audio


def synthesize_edge_tts(
    *,
    text: str,
    voice: str = "zh-CN-XiaoxiaoNeural",
    rate: float | None = 1.0,
    pitch: float | None = 1.0,
    volume: int | None = 50,
) -> dict[str, Any]:
    t0 = time.monotonic()
    audio = asyncio.run(
        _synthesize_edge_async(
            text=text,
            voice=voice or "zh-CN-XiaoxiaoNeural",
            rate=_rate_to_pct(rate),
            pitch=_pitch_to_hz(pitch),
            volume=_volume_to_pct(volume),
        )
    )
    elapsed_ms = round((time.monotonic() - t0) * 1000)
    return {
        "audio": audio,
        "format": "mp3",
        "request_id": f"edge-{int(time.time())}",
        "task_id": None,
        "first_package_delay": elapsed_ms,
    }


# ---------- Official Azure AI Speech REST ----------

def list_azure_voices(
    *,
    azure_key: str | None = None,
    azure_region: str | None = None,
    azure_endpoint: str | None = None,
) -> list[dict[str, Any]]:
    key, _region, base = resolve_azure_creds(azure_key, azure_region, azure_endpoint)
    resp = requests.get(
        f"{base}/cognitiveservices/voices/list",
        headers={"Ocp-Apim-Subscription-Key": key},
        timeout=30,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Azure 音色列表请求失败 ({resp.status_code}): {resp.text[:300]}")
    raw = resp.json()
    out: list[dict[str, Any]] = []
    for item in raw:
        short_name = item.get("ShortName", "")
        local_name = item.get("LocalName") or item.get("DisplayName") or short_name
        locale = item.get("Locale", "")
        gender = item.get("Gender", "")
        gender_zh = "女" if gender == "Female" else ("男" if gender == "Male" else gender)
        styles = item.get("StyleList") or []
        voice_type = item.get("VoiceType") or "Neural"
        out.append(
            {
                "id": short_name,
                "name": f"{local_name} ({locale})",
                "gender": gender_zh,
                "locale": locale,
                "languages": locale,
                "category": f"{voice_type}" + (" · 支持情绪" if styles else ""),
                "style": f"支持风格：{', '.join(styles[:8])}" if styles else voice_type,
                "styles": styles,
                "source": "azure",
            }
        )
    out.sort(key=_sort_voice_key)
    return out


def _build_azure_ssml(
    *,
    text: str,
    voice: str,
    rate: float | None,
    pitch: float | None,
    volume: int | None,
    style: str | None = None,
    style_degree: float | None = 1.0,
) -> str:
    # Derive xml:lang from voice prefix (e.g. zh-CN-XiaoxiaoNeural -> zh-CN)
    parts = (voice or "zh-CN-XiaoxiaoNeural").split("-")
    lang = f"{parts[0]}-{parts[1]}" if len(parts) >= 2 else "zh-CN"

    escaped_text = html.escape(text)
    prosody = (
        f'<prosody rate="{_rate_to_pct(rate)}" '
        f'pitch="{_pitch_to_hz(pitch)}" '
        f'volume="{_volume_to_pct(volume)}">'
        f"{escaped_text}</prosody>"
    )

    clean_style = (style or "").strip()
    if clean_style and clean_style != "general":
        deg = max(0.01, min(2.0, float(style_degree if style_degree is not None else 1.0)))
        inner = (
            f'<mstts:express-as style="{html.escape(clean_style)}" '
            f'styledegree="{deg:.2f}">{prosody}</mstts:express-as>'
        )
    else:
        inner = prosody

    return (
        '<speak version="1.0" '
        'xmlns="http://www.w3.org/2001/10/synthesis" '
        'xmlns:mstts="https://www.w3.org/2001/mstts" '
        f'xml:lang="{html.escape(lang)}">'
        f'<voice name="{html.escape(voice)}">{inner}</voice>'
        "</speak>"
    )


def synthesize_azure_tts(
    *,
    azure_key: str | None = None,
    azure_region: str | None = None,
    azure_endpoint: str | None = None,
    text: str,
    voice: str = "zh-CN-XiaoxiaoNeural",
    audio_format: str = "mp3",
    sample_rate: int = 24000,
    rate: float | None = 1.0,
    pitch: float | None = 1.0,
    volume: int | None = 50,
    style: str | None = None,
    style_degree: float | None = 1.0,
    timeout: float = 90.0,
) -> dict[str, Any]:
    key, _region, base = resolve_azure_creds(azure_key, azure_region, azure_endpoint)
    output_fmt, actual_ext = _azure_output_format(audio_format, sample_rate)
    ssml = _build_azure_ssml(
        text=text,
        voice=voice or "zh-CN-XiaoxiaoNeural",
        rate=rate,
        pitch=pitch,
        volume=volume,
        style=style,
        style_degree=style_degree,
    )

    t0 = time.monotonic()
    resp = requests.post(
        f"{base}/cognitiveservices/v1",
        headers={
            "Ocp-Apim-Subscription-Key": key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": output_fmt,
            "User-Agent": "BailianVoiceStudio/1.0",
        },
        data=ssml.encode("utf-8"),
        timeout=timeout,
    )
    elapsed_ms = round((time.monotonic() - t0) * 1000)
    if resp.status_code != 200 or not resp.content:
        raise RuntimeError(f"Azure 语音合成失败 ({resp.status_code}): {resp.text[:300]}")

    return {
        "audio": resp.content,
        "format": actual_ext,
        "request_id": resp.headers.get("X-RequestId") or f"azure-{int(time.time())}",
        "task_id": None,
        "first_package_delay": elapsed_ms,
    }
