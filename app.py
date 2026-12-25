"""Bailian Voice Studio - Local FastAPI web app.

Features:
  1. Voice Cloning (local file upload via Base64 Data URI or public URL, poll OK, list, delete)
  2. Short-text TTS (full model/voice catalog, live cloned voices, custom voice ID,
     rate / pitch / volume / instruction / inline emotion tags, preview & download)
  3. Long-text TTS (paste or upload .txt/.md, smart sentence splitting, cost estimate,
     checkpoint/resume jobs, single-chunk edit & retry, pause/resume, audio merge)
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import audio_utils
import dashscope_service
import job_store
import microsoft_tts_service
import text_splitter
import voices_catalog

BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Bailian Voice Studio", version="1.0.0")

# Track running job workers and pause signals
_RUN_LOCK = threading.Lock()
_ACTIVE_JOBS: dict[str, threading.Event] = {}


def _extract_creds(req: Request, api_key: str | None = None, workspace_id: str | None = None, base_url: str | None = None):
    h_key = req.headers.get("X-DashScope-Api-Key")
    h_ws = req.headers.get("X-DashScope-Workspace-Id")
    h_bu = req.headers.get("X-DashScope-Base-Url")
    return (
        api_key or h_key or None,
        workspace_id or h_ws or None,
        base_url or h_bu or None,
    )


def _extract_azure_creds(req: Request) -> tuple[str | None, str | None, str | None]:
    return (
        req.headers.get("X-Azure-Speech-Key") or None,
        req.headers.get("X-Azure-Speech-Region") or None,
        req.headers.get("X-Azure-Speech-Endpoint") or None,
    )


def _get_provider(model_id: str) -> str:
    info = voices_catalog.get_model_info((model_id or "").strip())
    return (info or {}).get("provider", "dashscope")


def _dispatch_synthesize(
    *,
    dash_creds: tuple[str | None, str | None, str | None],
    azure_creds: tuple[str | None, str | None, str | None],
    text: str,
    model: str,
    voice: str,
    audio_format: str = "mp3",
    sample_rate: int = 24000,
    rate: float = 1.0,
    pitch: float = 1.0,
    volume: int = 50,
    instruction: str = "",
    enable_ssml: bool = False,
    language_hints: list[str] | None = None,
    azure_style: str = "",
    azure_style_degree: float = 1.0,
) -> dict[str, Any]:
    provider = _get_provider(model)
    if provider == "edge":
        return microsoft_tts_service.synthesize_edge_tts(
            text=text,
            voice=voice,
            rate=rate,
            pitch=pitch,
            volume=volume,
        )
    if provider == "azure":
        return microsoft_tts_service.synthesize_azure_tts(
            azure_key=azure_creds[0],
            azure_region=azure_creds[1],
            azure_endpoint=azure_creds[2],
            text=text,
            voice=voice,
            audio_format=audio_format,
            sample_rate=sample_rate,
            rate=rate,
            pitch=pitch,
            volume=volume,
            style=azure_style,
            style_degree=azure_style_degree,
        )
    res = dashscope_service.synthesize_tts(
        api_key=dash_creds[0],
        workspace_id=dash_creds[1],
        base_url=dash_creds[2],
        text=text,
        model=model,
        voice=voice,
        audio_format=audio_format,
        sample_rate=sample_rate,
        rate=rate,
        pitch=pitch,
        volume=volume,
        instruction=instruction,
        enable_ssml=enable_ssml or None,
        language_hints=language_hints,
    )
    res["format"] = audio_format
    return res


def _decode_text_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


@app.exception_handler(Exception)
async def _global_err(_request: Request, exc: Exception):
    if isinstance(exc, HTTPException):
        return JSONResponse(status_code=exc.status_code, content={"error": str(exc.detail)})
    return JSONResponse(status_code=400 if isinstance(exc, ValueError) else 500, content={"error": str(exc)})


# ---------- Catalog & Env ----------

@app.get("/api/catalog")
def api_catalog():
    payload = voices_catalog.get_catalog_payload()
    payload["ffmpeg_available"] = audio_utils.has_ffmpeg()
    payload["env_has_api_key"] = bool(os.getenv("DASHSCOPE_API_KEY", "").strip())
    payload["env_workspace_id"] = os.getenv("DASHSCOPE_WORKSPACE_ID", "").strip()
    payload["env_base_url"] = os.getenv("DASHSCOPE_BASE_URL", "").strip() or "https://dashscope.aliyuncs.com"
    payload["env_has_azure_key"] = bool(os.getenv("AZURE_SPEECH_KEY", "").strip())
    payload["env_azure_region"] = os.getenv("AZURE_SPEECH_REGION", "").strip()
    return payload


@app.get("/api/microsoft/edge/voices")
def api_edge_voices(refresh: int = 0):
    voices = microsoft_tts_service.list_edge_voices(force_refresh=bool(refresh))
    return {"voices": voices, "count": len(voices)}


@app.get("/api/microsoft/azure/voices")
def api_azure_voices(request: Request):
    azure_key, azure_region, azure_endpoint = _extract_azure_creds(request)
    voices = microsoft_tts_service.list_azure_voices(
        azure_key=azure_key,
        azure_region=azure_region,
        azure_endpoint=azure_endpoint,
    )
    return {"voices": voices, "count": len(voices)}


# ---------- Audio Inspection & Voice Cloning ----------

@app.post("/api/audio/inspect")
async def api_inspect_audio(file: UploadFile = File(...)):
    data = await file.read()
    return audio_utils.inspect_audio_bytes(data, file.filename or "audio.wav")


@app.post("/api/voices/clone")
async def api_clone_voice(
    request: Request,
    target_model: str = Form(...),
    prefix: str = Form("myvoice"),
    display_name: str = Form(""),
    audio_url: str = Form(""),
    language_hint: str = Form(""),
    auto_convert: bool = Form(False),
    file: UploadFile | None = File(None),
):
    api_key, workspace_id, base_url = _extract_creds(request)
    lang_hints = [language_hint.strip()] if language_hint.strip() else None

    audio_data_uri: str | None = None
    final_url: str | None = None
    inspection: dict[str, Any] | None = None

    if file is not None and (file.filename or ""):
        raw = await file.read()
        inspection = audio_utils.inspect_audio_bytes(raw, file.filename or "sample.wav")
        if auto_convert and audio_utils.has_ffmpeg():
            raw = audio_utils.convert_to_clone_wav_with_ffmpeg(raw, Path(file.filename or ".wav").suffix.lower())
            mime = "audio/wav"
            inspection = audio_utils.inspect_audio_bytes(raw, "converted.wav")
            inspection["auto_converted"] = True
        else:
            if inspection["errors"]:
                raise HTTPException(status_code=400, detail="；".join(inspection["errors"]))
            mime = inspection["mime"]
        audio_data_uri = audio_utils.to_data_uri(raw, mime)
    elif audio_url.strip():
        final_url = audio_url.strip()
    else:
        raise HTTPException(status_code=400, detail="请上传本地音频文件或填写公网音频 URL。")

    result = dashscope_service.create_cloned_voice(
        api_key=api_key,
        workspace_id=workspace_id,
        base_url=base_url,
        target_model=target_model.strip(),
        prefix=prefix.strip(),
        display_name=display_name.strip(),
        audio_data_uri=audio_data_uri,
        audio_url=final_url,
        language_hints=lang_hints,
    )
    return {"voice": result, "inspection": inspection}


@app.get("/api/voices")
def api_list_voices(request: Request, prefix: str = ""):
    api_key, workspace_id, base_url = _extract_creds(request)
    voices = dashscope_service.list_all_voices(
        api_key=api_key,
        workspace_id=workspace_id,
        base_url=base_url,
        prefix=prefix.strip() or None,
    )
    return {"voices": voices}


@app.get("/api/voices/{voice_id}/status")
def api_voice_status(voice_id: str, request: Request):
    api_key, workspace_id, base_url = _extract_creds(request)
    return dashscope_service.get_voice_status(
        api_key=api_key,
        workspace_id=workspace_id,
        base_url=base_url,
        voice_id=voice_id,
    )


@app.delete("/api/voices/{voice_id}")
def api_delete_voice(voice_id: str, request: Request):
    api_key, workspace_id, base_url = _extract_creds(request)
    return dashscope_service.delete_cloned_voice(
        api_key=api_key,
        workspace_id=workspace_id,
        base_url=base_url,
        voice_id=voice_id,
    )


# ---------- Quick Short-Text TTS ----------

class TtsRequest(BaseModel):
    text: str
    model: str = "qwen-audio-3.1-tts-flash"
    voice: str = "longanhuan_v3.1"
    format: str = "mp3"
    sample_rate: int = 24000
    rate: float = 1.0
    pitch: float = 1.0
    volume: int = 50
    instruction: str = ""
    enable_ssml: bool = False
    language_hint: str = ""
    azure_style: str = ""
    azure_style_degree: float = 1.0


@app.post("/api/tts/synthesize")
def api_tts_synthesize(body: TtsRequest, request: Request):
    dash_creds = _extract_creds(request)
    azure_creds = _extract_azure_creds(request)
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="请输入要合成的文本。")
    if len(text) > 20000:
        raise HTTPException(status_code=400, detail="单次短文本不能超过 20,000 字符，请切换到「长文本任务」页。")

    fmt = body.format.lower()
    if fmt not in ("mp3", "wav", "pcm"):
        raise HTTPException(status_code=400, detail="format 仅支持 mp3 / wav / pcm。")

    res = _dispatch_synthesize(
        dash_creds=dash_creds,
        azure_creds=azure_creds,
        text=text,
        model=body.model.strip(),
        voice=body.voice.strip(),
        audio_format=fmt,
        sample_rate=int(body.sample_rate),
        rate=float(body.rate),
        pitch=float(body.pitch),
        volume=int(body.volume),
        instruction=body.instruction,
        enable_ssml=body.enable_ssml,
        language_hints=[body.language_hint.strip()] if body.language_hint.strip() else None,
        azure_style=body.azure_style,
        azure_style_degree=body.azure_style_degree,
    )
    actual_fmt = (res.get("format") or fmt).lower()
    ct = "audio/wav" if actual_fmt == "wav" else ("application/octet-stream" if actual_fmt == "pcm" else "audio/mpeg")
    headers = {
        "X-Request-Id": str(res.get("request_id") or ""),
        "X-First-Package-Delay": str(res.get("first_package_delay") or ""),
        "X-Actual-Format": actual_fmt,
    }
    return Response(content=res["audio"], media_type=ct, headers=headers)


# ---------- Estimation ----------

class EstimateRequest(BaseModel):
    text: str
    model: str = "qwen-audio-3.1-tts-flash"
    max_chunk_chars: int = 500
    custom_price_per_10k: float | None = None


@app.post("/api/estimate")
def api_estimate(body: EstimateRequest):
    return text_splitter.estimate_cost(
        text=body.text,
        model_id=body.model,
        max_chunk_chars=body.max_chunk_chars,
        custom_price_per_10k=body.custom_price_per_10k,
    )


@app.post("/api/text/parse-file")
async def api_parse_text_file(file: UploadFile = File(...)):
    raw = await file.read()
    text = _decode_text_bytes(raw)
    return {"filename": file.filename, "chars": len(text), "text": text}


# ---------- Long-Text Checkpoint/Resume Jobs ----------

class CreateJobRequest(BaseModel):
    title: str = ""
    text: str
    model: str = "qwen-audio-3.1-tts-flash"
    voice: str = "longanhuan_v3.1"
    format: str = "wav"
    sample_rate: int = 24000
    rate: float = 1.0
    pitch: float = 1.0
    volume: int = 50
    instruction: str = ""
    azure_style: str = ""
    azure_style_degree: float = 1.0
    silence_ms: int = 250
    max_chunk_chars: int = 500
    custom_price_per_10k: float | None = None


def _merge_job_internal(manifest: dict[str, Any]) -> dict[str, Any]:
    done_chunks = [c for c in manifest["chunks"] if c["status"] == "done"]
    if len(done_chunks) != len(manifest["chunks"]) or not done_chunks:
        return manifest
    chunk_paths = [job_store.get_job_file_path(manifest["job_id"], c["file"]) for c in done_chunks]
    ext = manifest["format"]
    merged_rel = f"merged.{ext}"
    merged_abs = job_store.get_job_file_path(manifest["job_id"], merged_rel)
    merge_res = audio_utils.merge_audio_files(
        chunk_paths, merged_abs, ext, silence_ms=int(manifest.get("silence_ms", 250))
    )
    manifest["merged_file"] = merged_rel
    manifest["merged_bytes"] = merge_res["bytes"]
    manifest["merge_method"] = merge_res["method"]
    return manifest


def _run_job_worker(
    job_id: str,
    stop_event: threading.Event,
    dash_creds: tuple[str | None, str | None, str | None],
    azure_creds: tuple[str | None, str | None, str | None],
):
    try:
        manifest = job_store.load_job(job_id)
        manifest["status"] = "running"
        job_store.save_job(manifest)

        for chunk in manifest["chunks"]:
            if stop_event.is_set():
                manifest["status"] = "paused"
                job_store.save_job(manifest)
                return

            if chunk["status"] == "done":
                chunk_path = job_store.get_job_file_path(job_id, chunk["file"])
                if chunk_path.exists() and chunk_path.stat().st_size > 0:
                    continue

            chunk["status"] = "running"
            chunk["error"] = None
            job_store.save_job(manifest)

            # Up to 2 automatic attempts per chunk for transient network hiccups
            last_err: str | None = None
            for attempt in range(2):
                if stop_event.is_set():
                    chunk["status"] = "pending"
                    manifest["status"] = "paused"
                    job_store.save_job(manifest)
                    return
                try:
                    res = _dispatch_synthesize(
                        dash_creds=dash_creds,
                        azure_creds=azure_creds,
                        text=chunk["text"],
                        model=manifest["model"],
                        voice=manifest["voice"],
                        audio_format=manifest["format"],
                        sample_rate=int(manifest["sample_rate"]),
                        rate=float(manifest["rate"]),
                        pitch=float(manifest["pitch"]),
                        volume=int(manifest["volume"]),
                        instruction=manifest.get("instruction") or "",
                        azure_style=manifest.get("azure_style") or "",
                        azure_style_degree=float(manifest.get("azure_style_degree") or 1.0),
                    )
                    out_path = job_store.get_job_file_path(job_id, chunk["file"])
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
                    tmp_path.write_bytes(res["audio"])
                    tmp_path.replace(out_path)

                    chunk["status"] = "done"
                    chunk["bytes"] = len(res["audio"])
                    chunk["request_id"] = res.get("request_id")
                    chunk["error"] = None
                    chunk["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
                    last_err = None
                    break
                except Exception as exc:
                    last_err = str(exc)
                    chunk["retries"] = int(chunk.get("retries", 0)) + 1
                    if attempt == 0:
                        time.sleep(1.5)

            if last_err is not None:
                chunk["status"] = "failed"
                chunk["error"] = last_err
                chunk["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())

            job_store.save_job(manifest)

        # Finalize status and merge if all chunks succeeded
        if all(c["status"] == "done" for c in manifest["chunks"]):
            try:
                _merge_job_internal(manifest)
                manifest["status"] = "completed"
            except Exception as merge_exc:
                manifest["status"] = "partial_failed"
                manifest["merge_error"] = str(merge_exc)
        else:
            manifest["status"] = "partial_failed"
        job_store.save_job(manifest)
    finally:
        with _RUN_LOCK:
            _ACTIVE_JOBS.pop(job_id, None)


@app.post("/api/jobs/create")
def api_create_job(body: CreateJobRequest):
    chunks = text_splitter.split_text(body.text, max_chars=body.max_chunk_chars)
    if not chunks:
        raise HTTPException(status_code=400, detail="文本为空，无法创建任务。")
    fmt = body.format.lower()
    if fmt not in ("wav", "mp3", "pcm"):
        fmt = "wav"
    if _get_provider(body.model) == "edge":
        fmt = "mp3"
    est = text_splitter.estimate_cost(
        body.text, body.model, body.max_chunk_chars, body.custom_price_per_10k
    )
    manifest = job_store.create_job(
        title=body.title,
        model=body.model.strip(),
        voice=body.voice.strip(),
        audio_format=fmt,
        sample_rate=int(body.sample_rate),
        rate=float(body.rate),
        pitch=float(body.pitch),
        volume=int(body.volume),
        instruction=body.instruction.strip(),
        silence_ms=int(body.silence_ms),
        max_chunk_chars=int(body.max_chunk_chars),
        chunks_text=chunks,
        estimate=est,
        azure_style=body.azure_style.strip(),
        azure_style_degree=float(body.azure_style_degree),
    )
    return {"job": manifest}


@app.get("/api/jobs")
def api_list_jobs():
    jobs = job_store.list_jobs()
    with _RUN_LOCK:
        active = set(_ACTIVE_JOBS.keys())
    for j in jobs:
        j["is_running"] = j["job_id"] in active
    return {"jobs": jobs}


@app.get("/api/jobs/{job_id}")
def api_get_job(job_id: str):
    manifest = job_store.load_job(job_id)
    with _RUN_LOCK:
        manifest["is_running"] = job_id in _ACTIVE_JOBS
    return {"job": manifest}


@app.post("/api/jobs/{job_id}/start")
def api_start_job(job_id: str, request: Request):
    dash_creds = _extract_creds(request)
    azure_creds = _extract_azure_creds(request)
    manifest = job_store.load_job(job_id)
    provider = _get_provider(manifest["model"])
    # Validate credentials for the job's provider only
    if provider == "dashscope":
        dashscope_service.resolve_credentials(*dash_creds)
    elif provider == "azure":
        microsoft_tts_service.resolve_azure_creds(*azure_creds)

    with _RUN_LOCK:
        if job_id in _ACTIVE_JOBS:
            return {"job": manifest, "message": "任务已在运行中"}
        stop_event = threading.Event()
        _ACTIVE_JOBS[job_id] = stop_event

    # Reset failed/stale running chunks to pending for clean resume
    for c in manifest["chunks"]:
        if c["status"] in ("running", "failed"):
            c["status"] = "pending"
    manifest["status"] = "running"
    job_store.save_job(manifest)

    t = threading.Thread(target=_run_job_worker, args=(job_id, stop_event, dash_creds, azure_creds), daemon=True)
    t.start()
    return {"job": manifest, "message": "已开始/断点继续执行"}


@app.post("/api/jobs/{job_id}/pause")
def api_pause_job(job_id: str):
    with _RUN_LOCK:
        ev = _ACTIVE_JOBS.get(job_id)
    if ev:
        ev.set()
    return {"message": "已发送暂停信号，当前片段完成后将停止。"}


class RetryChunkRequest(BaseModel):
    text: str | None = None


@app.post("/api/jobs/{job_id}/chunks/{index}/retry")
def api_retry_chunk(job_id: str, index: int, body: RetryChunkRequest, request: Request):
    dash_creds = _extract_creds(request)
    azure_creds = _extract_azure_creds(request)
    with _RUN_LOCK:
        if job_id in _ACTIVE_JOBS:
            raise HTTPException(status_code=409, detail="任务正在运行中，请先暂停后再单段重跑。")
    manifest = job_store.load_job(job_id)
    target = next((c for c in manifest["chunks"] if c["index"] == index), None)
    if not target:
        raise HTTPException(status_code=404, detail=f"未找到片段 #{index}")

    if body.text is not None and body.text.strip():
        target["text"] = body.text.strip()
        target["chars"] = len(target["text"])

    res = _dispatch_synthesize(
        dash_creds=dash_creds,
        azure_creds=azure_creds,
        text=target["text"],
        model=manifest["model"],
        voice=manifest["voice"],
        audio_format=manifest["format"],
        sample_rate=int(manifest["sample_rate"]),
        rate=float(manifest["rate"]),
        pitch=float(manifest["pitch"]),
        volume=int(manifest["volume"]),
        instruction=manifest.get("instruction") or "",
        azure_style=manifest.get("azure_style") or "",
        azure_style_degree=float(manifest.get("azure_style_degree") or 1.0),
    )
    out_path = job_store.get_job_file_path(job_id, target["file"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(res["audio"])

    target["status"] = "done"
    target["bytes"] = len(res["audio"])
    target["request_id"] = res.get("request_id")
    target["error"] = None
    target["retries"] = int(target.get("retries", 0)) + 1
    target["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())

    if all(c["status"] == "done" for c in manifest["chunks"]):
        _merge_job_internal(manifest)
        manifest["status"] = "completed"
    job_store.save_job(manifest)
    return {"job": manifest}


@app.post("/api/jobs/{job_id}/merge")
def api_merge_job(job_id: str):
    manifest = job_store.load_job(job_id)
    done_chunks = [c for c in manifest["chunks"] if c["status"] == "done"]
    if not done_chunks:
        raise HTTPException(status_code=400, detail="没有已完成的音频片段可合并。")
    chunk_paths = [job_store.get_job_file_path(job_id, c["file"]) for c in done_chunks if job_store.get_job_file_path(job_id, c["file"]).exists()]
    ext = manifest["format"]
    merged_rel = f"merged.{ext}"
    merged_abs = job_store.get_job_file_path(job_id, merged_rel)
    merge_res = audio_utils.merge_audio_files(chunk_paths, merged_abs, ext, silence_ms=int(manifest.get("silence_ms", 250)))
    manifest["merged_file"] = merged_rel
    manifest["merged_bytes"] = merge_res["bytes"]
    manifest["merge_method"] = merge_res["method"]
    job_store.save_job(manifest)
    return {"job": manifest}


@app.get("/api/jobs/{job_id}/file/{file_path:path}")
def api_job_file(job_id: str, file_path: str, download: int = 0):
    target = job_store.get_job_file_path(job_id, file_path)
    if not target.exists():
        raise HTTPException(status_code=404, detail="音频文件不存在。")
    media = "audio/wav" if target.suffix == ".wav" else ("audio/mpeg" if target.suffix == ".mp3" else "application/octet-stream")
    filename = f"{job_id}_{target.name}" if download else None
    return FileResponse(path=str(target), media_type=media, filename=filename)


@app.delete("/api/jobs/{job_id}")
def api_delete_job(job_id: str):
    with _RUN_LOCK:
        ev = _ACTIVE_JOBS.get(job_id)
        if ev:
            ev.set()
            raise HTTPException(status_code=409, detail="任务正在运行中，已发送暂停信号，请稍后再删除。")
    job_store.delete_job(job_id)
    return {"deleted": True, "job_id": job_id}


# ---------- Static UI ----------

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def index():
    return FileResponse(str(STATIC_DIR / "index.html"))
