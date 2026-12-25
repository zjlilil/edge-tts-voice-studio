"""Persistent checkpoint/resume job store for long-text TTS synthesis."""

from __future__ import annotations

import json
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

JOBS_DIR = Path(__file__).parent / "data" / "jobs"
JOBS_DIR.mkdir(parents=True, exist_ok=True)

_LOCK = threading.Lock()


def _now_iso() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())


def _job_dir(job_id: str) -> Path:
    # Basic path-traversal guard
    safe = "".join(ch for ch in job_id if ch.isalnum() or ch in ("-", "_"))
    if not safe or safe != job_id:
        raise ValueError("无效的任务 ID")
    return JOBS_DIR / safe


def _manifest_path(job_id: str) -> Path:
    return _job_dir(job_id) / "manifest.json"


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def create_job(
    *,
    title: str,
    model: str,
    voice: str,
    audio_format: str,
    sample_rate: int,
    rate: float,
    pitch: float,
    volume: int,
    instruction: str,
    silence_ms: int,
    max_chunk_chars: int,
    chunks_text: list[str],
    estimate: dict[str, Any],
    azure_style: str = "",
    azure_style_degree: float = 1.0,
) -> dict[str, Any]:
    job_id = time.strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:6]
    jdir = _job_dir(job_id)
    (jdir / "chunks").mkdir(parents=True, exist_ok=True)

    ext = "wav" if audio_format == "wav" else ("pcm" if audio_format == "pcm" else "mp3")
    chunks = []
    for i, text in enumerate(chunks_text, start=1):
        chunks.append(
            {
                "index": i,
                "text": text,
                "chars": len(text),
                "status": "pending",
                "file": f"chunks/chunk_{i:04d}.{ext}",
                "bytes": 0,
                "retries": 0,
                "request_id": None,
                "error": None,
                "updated_at": None,
            }
        )

    manifest: dict[str, Any] = {
        "job_id": job_id,
        "title": title.strip() or f"长文本任务 {time.strftime('%m-%d %H:%M')}",
        "status": "pending",  # pending | running | paused | completed | partial_failed
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "model": model,
        "voice": voice,
        "format": ext,
        "sample_rate": sample_rate,
        "rate": rate,
        "pitch": pitch,
        "volume": volume,
        "instruction": instruction,
        "azure_style": azure_style,
        "azure_style_degree": azure_style_degree,
        "silence_ms": silence_ms,
        "max_chunk_chars": max_chunk_chars,
        "estimate": {
            "raw_chars": estimate.get("raw_chars", 0),
            "effective_chars": estimate.get("effective_chars", 0),
            "price_per_10k_chars": estimate.get("price_per_10k_chars", 0),
            "estimated_cost_cny": estimate.get("estimated_cost_cny", 0),
            "estimated_duration_sec": estimate.get("estimated_duration_sec", 0),
        },
        "total_chunks": len(chunks),
        "done_chunks": 0,
        "failed_chunks": 0,
        "merged_file": None,
        "merged_bytes": 0,
        "merge_method": None,
        "chunks": chunks,
    }
    with _LOCK:
        _atomic_write_json(_manifest_path(job_id), manifest)
    return manifest


def load_job(job_id: str) -> dict[str, Any]:
    path = _manifest_path(job_id)
    if not path.exists():
        raise FileNotFoundError(f"任务不存在：{job_id}")
    with _LOCK:
        return json.loads(path.read_text(encoding="utf-8"))


def save_job(manifest: dict[str, Any]) -> dict[str, Any]:
    done = sum(1 for c in manifest["chunks"] if c["status"] == "done")
    failed = sum(1 for c in manifest["chunks"] if c["status"] == "failed")
    manifest["total_chunks"] = len(manifest["chunks"])
    manifest["done_chunks"] = done
    manifest["failed_chunks"] = failed
    manifest["updated_at"] = _now_iso()
    with _LOCK:
        _atomic_write_json(_manifest_path(manifest["job_id"]), manifest)
    return manifest


def list_jobs() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for p in sorted(JOBS_DIR.glob("*/manifest.json"), reverse=True):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            summary = {k: v for k, v in data.items() if k != "chunks"}
            items.append(summary)
        except Exception:
            continue
    return items


def delete_job(job_id: str) -> None:
    jdir = _job_dir(job_id)
    if jdir.exists():
        shutil.rmtree(jdir, ignore_errors=False)


def get_job_file_path(job_id: str, rel_path: str) -> Path:
    jdir = _job_dir(job_id).resolve()
    target = (jdir / rel_path).resolve()
    if jdir not in target.parents and target != jdir:
        raise ValueError("非法文件路径")
    return target
