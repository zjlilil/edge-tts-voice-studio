"""Audio inspection, optional ffmpeg conversion, and lossless merging helpers."""

from __future__ import annotations

import base64
import io
import mimetypes
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

ALLOWED_CLONE_EXTS = {".wav", ".mp3", ".m4a"}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB official limit


def has_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def guess_audio_mime(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext == ".wav":
        return "audio/wav"
    if ext == ".mp3":
        return "audio/mpeg"
    if ext == ".m4a":
        return "audio/mp4"
    mime, _ = mimetypes.guess_type(filename)
    return mime or "application/octet-stream"


def inspect_audio_bytes(data: bytes, filename: str) -> dict:
    """Validate audio file against Bailian voice-enrollment guidelines."""
    ext = Path(filename).suffix.lower()
    size = len(data)
    info: dict = {
        "filename": filename,
        "ext": ext,
        "mime": guess_audio_mime(filename),
        "size_bytes": size,
        "size_mb": round(size / (1024 * 1024), 2),
        "channels": None,
        "sample_rate": None,
        "sample_width_bits": None,
        "duration_sec": None,
        "warnings": [],
        "errors": [],
        "ffmpeg_available": has_ffmpeg(),
    }

    if ext not in ALLOWED_CLONE_EXTS:
        info["errors"].append(f"不支持的格式 {ext or '(无后缀)'}，仅支持 WAV / MP3 / M4A。")
        return info

    if size == 0:
        info["errors"].append("音频文件为空。")
        return info

    if size >= MAX_UPLOAD_BYTES:
        info["errors"].append(
            f"文件大小 {info['size_mb']} MB 超过官方 10 MB 限制，请裁剪或转码后再上传。"
        )

    if ext == ".wav":
        try:
            with wave.open(io.BytesIO(data), "rb") as wf:
                channels = wf.getnchannels()
                sample_rate = wf.getframerate()
                sample_width = wf.getsampwidth() * 8
                frames = wf.getnframes()
                duration = frames / float(sample_rate) if sample_rate else 0.0
                info.update(
                    {
                        "channels": channels,
                        "sample_rate": sample_rate,
                        "sample_width_bits": sample_width,
                        "duration_sec": round(duration, 2),
                    }
                )
                if channels != 1:
                    info["warnings"].append(f"当前为 {channels} 声道，官方要求单声道（Mono）。")
                if sample_rate < 24000:
                    info["warnings"].append(
                        f"当前采样率 {sample_rate} Hz，官方要求 ≥ 24000 Hz。"
                    )
                if sample_width != 16:
                    info["warnings"].append(f"当前位深 {sample_width} bit，官方推荐 16 bit。")
                if duration < 5:
                    info["warnings"].append(f"时长仅 {duration:.1f} 秒，推荐 10～20 秒清晰人声。")
                elif duration > 60:
                    info["errors"].append(f"时长 {duration:.1f} 秒超过官方 60 秒上限。")
        except Exception as e:
            info["warnings"].append(f"WAV 文件头解析失败（可能是压缩格式 WAV）：{e}")
    else:
        if size > 7 * 1024 * 1024:
            info["warnings"].append(
                "文件超过 7 MB，转成 Base64 Data URI 后可能接近 10 MB 上限，建议压缩或截取 10～20 秒。"
            )
        info["warnings"].append(
            "非 WAV 文件无法在无 ffmpeg 时精确检测采样率/时长；请确认是单声道、≥24kHz、10～20 秒清晰说话（勿用歌曲）。"
        )

    return info


def convert_to_clone_wav_with_ffmpeg(data: bytes, ext: str) -> bytes:
    """Convert any audio bytes to 24kHz / 16bit / mono WAV using ffmpeg."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("未检测到 ffmpeg，无法自动转码。")

    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / f"in{ext or '.bin'}"
        dst = Path(td) / "out.wav"
        src.write_bytes(data)
        proc = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-i",
                str(src),
                "-ac",
                "1",
                "-ar",
                "24000",
                "-sample_fmt",
                "s16",
                "-t",
                "55",
                str(dst),
            ],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0 or not dst.exists():
            raise RuntimeError(f"ffmpeg 转码失败：{proc.stderr[-500:]}")
        return dst.read_bytes()


def to_data_uri(data: bytes, mime: str) -> str:
    b64 = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _strip_id3_tags(mp3_bytes: bytes) -> bytes:
    """Strip leading ID3v2 and trailing ID3v1 tags for cleaner MP3 concatenation."""
    data = mp3_bytes
    if data[:3] == b"ID3" and len(data) >= 10:
        # Syncsafe 28-bit size
        tag_size = (
            ((data[6] & 0x7F) << 21)
            | ((data[7] & 0x7F) << 14)
            | ((data[8] & 0x7F) << 7)
            | (data[9] & 0x7F)
        )
        total = 10 + tag_size
        if data[5] & 0x10:  # footer present
            total += 10
        if total < len(data):
            data = data[total:]
    if len(data) >= 128 and data[-128:-125] == b"TAG":
        data = data[:-128]
    return data


def merge_audio_files(
    chunk_paths: list[Path],
    output_path: Path,
    audio_format: str,
    silence_ms: int = 250,
) -> dict:
    """Merge multiple chunk audio files into a single output file."""
    if not chunk_paths:
        raise ValueError("没有可合并的音频片段。")

    audio_format = audio_format.lower()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    silence_ms = max(0, min(int(silence_ms), 3000))

    if audio_format == "wav":
        with wave.open(str(chunk_paths[0]), "rb") as first:
            params = first.getparams()
        silence_frames = int(params.framerate * silence_ms / 1000.0)
        silence_bytes = b"\x00" * (silence_frames * params.nchannels * params.sampwidth)

        with wave.open(str(output_path), "wb") as out_wf:
            out_wf.setparams(params)
            for idx, cp in enumerate(chunk_paths):
                with wave.open(str(cp), "rb") as wf:
                    out_wf.writeframes(wf.readframes(wf.getnframes()))
                if idx < len(chunk_paths) - 1 and silence_bytes:
                    out_wf.writeframes(silence_bytes)
        return {"method": "wave_lossless", "bytes": output_path.stat().st_size}

    if audio_format == "pcm":
        silence_bytes = b"\x00" * (int(24000 * silence_ms / 1000.0) * 2)
        with output_path.open("wb") as out_f:
            for idx, cp in enumerate(chunk_paths):
                out_f.write(cp.read_bytes())
                if idx < len(chunk_paths) - 1 and silence_bytes:
                    out_f.write(silence_bytes)
        return {"method": "pcm_concat", "bytes": output_path.stat().st_size}

    # MP3: prefer ffmpeg if available for gap insertion and clean container headers
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        with tempfile.TemporaryDirectory() as td:
            list_file = Path(td) / "concat.txt"
            lines = []
            silence_mp3 = Path(td) / "silence.mp3"
            if silence_ms > 0:
                subprocess.run(
                    [
                        ffmpeg,
                        "-y",
                        "-f",
                        "lavfi",
                        "-i",
                        "anullsrc=r=24000:cl=mono",
                        "-t",
                        f"{silence_ms / 1000.0:.3f}",
                        "-q:a",
                        "9",
                        str(silence_mp3),
                    ],
                    capture_output=True,
                )
            for idx, cp in enumerate(chunk_paths):
                safe = str(cp.resolve()).replace("'", "'\\''")
                lines.append(f"file '{safe}'")
                if idx < len(chunk_paths) - 1 and silence_mp3.exists():
                    safe_sil = str(silence_mp3.resolve()).replace("'", "'\\''")
                    lines.append(f"file '{safe_sil}'")
            list_file.write_text("\n".join(lines), encoding="utf-8")
            proc = subprocess.run(
                [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(list_file), "-c", "copy", str(output_path)],
                capture_output=True,
                text=True,
            )
            if proc.returncode == 0 and output_path.exists():
                return {"method": "ffmpeg_concat", "bytes": output_path.stat().st_size}

    # Fallback pure-Python MP3 frame concat (keeps first header, strips ID3 tags from subsequent chunks)
    with output_path.open("wb") as out_f:
        for idx, cp in enumerate(chunk_paths):
            raw = cp.read_bytes()
            if idx == 0:
                out_f.write(raw[:-128] if len(raw) >= 128 and raw[-128:-125] == b"TAG" else raw)
            else:
                out_f.write(_strip_id3_tags(raw))
    return {"method": "mp3_frame_concat", "bytes": output_path.stat().st_size}
