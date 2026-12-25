"""Wrapper around dashscope SDK 2.1.x Client for voice cloning & TTS."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from dashscope import Client
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

LOCAL_VOICES_FILE = Path(__file__).parent / "data" / "voices_meta.json"
LOCAL_VOICES_FILE.parent.mkdir(parents=True, exist_ok=True)


def resolve_credentials(
    api_key: str | None = None,
    workspace_id: str | None = None,
    base_url: str | None = None,
) -> tuple[str, str | None, str | None]:
    key = (api_key or "").strip() or os.getenv("DASHSCOPE_API_KEY", "").strip()
    if not key:
        raise ValueError("缺少 DASHSCOPE_API_KEY，请在右上角「连接设置」或 .env 文件中填写。")
    ws = (workspace_id or "").strip() or os.getenv("DASHSCOPE_WORKSPACE_ID", "").strip() or None
    bu = (base_url or "").strip() or os.getenv("DASHSCOPE_BASE_URL", "").strip() or None
    if bu and bu.rstrip("/") == "https://dashscope.aliyuncs.com":
        bu = None
    return key, ws, bu


def build_client(
    api_key: str | None = None,
    workspace_id: str | None = None,
    base_url: str | None = None,
) -> Client:
    key, ws, bu = resolve_credentials(api_key, workspace_id, base_url)
    kwargs: dict[str, Any] = {"api_key": key}
    if ws:
        kwargs["workspace"] = ws
    if bu:
        kwargs["base_url"] = bu
    return Client(**kwargs)


def _load_local_meta() -> dict[str, dict[str, Any]]:
    if not LOCAL_VOICES_FILE.exists():
        return {}
    try:
        return json.loads(LOCAL_VOICES_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_local_meta(meta: dict[str, dict[str, Any]]) -> None:
    LOCAL_VOICES_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = LOCAL_VOICES_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(LOCAL_VOICES_FILE)


def remember_voice_meta(voice_id: str, info: dict[str, Any]) -> None:
    meta = _load_local_meta()
    existing = meta.get(voice_id, {})
    existing.update(info)
    existing["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
    meta[voice_id] = existing
    _save_local_meta(meta)


def forget_voice_meta(voice_id: str) -> None:
    meta = _load_local_meta()
    if voice_id in meta:
        meta.pop(voice_id)
        _save_local_meta(meta)


def _voice_to_dict(obj: Any) -> dict[str, Any]:
    if isinstance(obj, dict):
        d = dict(obj)
    else:
        d = {}
        for attr in (
            "voice_id",
            "status",
            "target_model",
            "prefix",
            "gmt_create",
            "gmt_modified",
            "resource_link",
            "request_id",
        ):
            if hasattr(obj, attr):
                d[attr] = getattr(obj, attr)
        if not d and hasattr(obj, "model_dump"):
            d = obj.model_dump()
    return d


def create_cloned_voice(
    *,
    api_key: str | None,
    workspace_id: str | None,
    base_url: str | None,
    target_model: str,
    prefix: str,
    display_name: str = "",
    audio_data_uri: str | None = None,
    audio_url: str | None = None,
    language_hints: list[str] | None = None,
) -> dict[str, Any]:
    clean_prefix = "".join(ch for ch in (prefix or "myvoice") if ch.isalnum())[:10]
    if not clean_prefix:
        raise ValueError("音色前缀 prefix 仅限英文字母和数字，且不能为空（最长 10 位）。")

    if bool(audio_data_uri) == bool(audio_url):
        raise ValueError("请提供本地音频文件或公网 URL 中的一种。")

    kwargs: dict[str, Any] = {
        "target_model": target_model,
        "prefix": clean_prefix,
        "timeout": 90.0,
    }
    if audio_data_uri:
        kwargs["audio"] = audio_data_uri
    else:
        kwargs["url"] = audio_url
    if language_hints:
        kwargs["language_hints"] = language_hints

    with build_client(api_key, workspace_id, base_url) as client:
        voice = client.audio.voices.create(**kwargs)
        result = _voice_to_dict(voice)

    voice_id = result.get("voice_id")
    if voice_id:
        remember_voice_meta(
            voice_id,
            {
                "voice_id": voice_id,
                "display_name": display_name.strip() or clean_prefix,
                "target_model": target_model,
                "prefix": clean_prefix,
                "source": "local_upload" if audio_data_uri else "url",
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
            },
        )
    return result


def get_voice_status(
    *,
    api_key: str | None,
    workspace_id: str | None,
    base_url: str | None,
    voice_id: str,
) -> dict[str, Any]:
    with build_client(api_key, workspace_id, base_url) as client:
        voice = client.audio.voices.get(voice_id, timeout=30.0)
        d = _voice_to_dict(voice)
    meta = _load_local_meta().get(voice_id, {})
    if meta:
        d["display_name"] = meta.get("display_name") or d.get("voice_id")
        if not d.get("target_model") and meta.get("target_model"):
            d["target_model"] = meta["target_model"]
    return d


def list_all_voices(
    *,
    api_key: str | None,
    workspace_id: str | None,
    base_url: str | None,
    prefix: str | None = None,
    max_pages: int = 5,
    page_size: int = 50,
) -> list[dict[str, Any]]:
    meta = _load_local_meta()
    collected: list[dict[str, Any]] = []
    with build_client(api_key, workspace_id, base_url) as client:
        for page in range(max_pages):
            res = client.audio.voices.list(
                prefix=prefix or None,
                page_index=page,
                page_size=page_size,
                timeout=30.0,
            )
            items = getattr(res, "voices", None)
            if items is None and isinstance(res, dict):
                items = res.get("voices", [])
            items = items or []
            for raw in items:
                d = _voice_to_dict(raw)
                vid = d.get("voice_id", "")
                local = meta.get(vid, {})
                d["display_name"] = local.get("display_name") or vid
                if not d.get("target_model") and local.get("target_model"):
                    d["target_model"] = local["target_model"]
                d["source"] = local.get("source", "cloud")
                collected.append(d)
            if len(items) < page_size:
                break
    return collected


def delete_cloned_voice(
    *,
    api_key: str | None,
    workspace_id: str | None,
    base_url: str | None,
    voice_id: str,
) -> dict[str, Any]:
    with build_client(api_key, workspace_id, base_url) as client:
        res = client.audio.voices.delete(voice_id, timeout=30.0)
        d = _voice_to_dict(res)
    forget_voice_meta(voice_id)
    return {"deleted": True, "voice_id": voice_id, "detail": d}


def synthesize_tts(
    *,
    api_key: str | None,
    workspace_id: str | None,
    base_url: str | None,
    text: str,
    model: str,
    voice: str,
    audio_format: str = "mp3",
    sample_rate: int = 24000,
    rate: float | None = 1.0,
    pitch: float | None = 1.0,
    volume: int | None = 50,
    instruction: str | None = None,
    enable_ssml: bool | None = None,
    language_hints: list[str] | None = None,
    timeout: float = 120.0,
) -> dict[str, Any]:
    params: dict[str, Any] = {}
    if instruction and instruction.strip():
        params["instruction"] = instruction.strip()

    with build_client(api_key, workspace_id, base_url) as client:
        res = client.audio.tts.synthesize(
            text,
            model=model,
            voice=voice,
            format=audio_format,
            sample_rate=sample_rate,
            rate=rate,
            pitch=pitch,
            volume=volume,
            language_hints=language_hints or None,
            enable_ssml=enable_ssml,
            parameters=params or None,
            timeout=timeout,
            with_response=True,
        )

    audio_bytes = getattr(res, "audio", None)
    if not isinstance(audio_bytes, (bytes, bytearray)) or len(audio_bytes) == 0:
        raise RuntimeError("合成返回音频为空，请检查音色与模型是否匹配。")

    return {
        "audio": bytes(audio_bytes),
        "request_id": getattr(res, "request_id", None),
        "task_id": getattr(res, "task_id", None),
        "first_package_delay": getattr(res, "first_package_delay", None),
    }
