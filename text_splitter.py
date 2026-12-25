"""Smart text splitting and Alibaba Cloud TTS cost estimation utilities."""

from __future__ import annotations

import re

from voices_catalog import get_model_info

# Strip SSML tags and known inline bracket emotion tags only for billing estimate note.
_SSML_RE = re.compile(r"<[^>]+>")
_INLINE_TAG_RE = re.compile(
    r"\[(?:excited|sad|angry|serious|whispers|asmr|shouting|panicked|bored|tired|"
    r"curious|sarcastic|very slowly|very fast|laughing|giggles|sighing|gasp|"
    r"cough|clears throat|snorts)\]",
    re.IGNORECASE,
)


def count_effective_chars(text: str, strip_tags: bool = True) -> dict:
    """Estimate Alibaba Cloud TTS effective characters.

    Alibaba Cloud TTS billing rule:
    - Each CJK / full-width character counts as ~2 effective characters.
    - Each ASCII character (letter, digit, punctuation, internal space) counts as 1.
    - SSML tags are not billed.
    """
    cleaned = _SSML_RE.sub("", text) if strip_tags else text
    tag_count = len(_INLINE_TAG_RE.findall(cleaned))
    if strip_tags:
        cleaned_no_tags = _INLINE_TAG_RE.sub("", cleaned)
    else:
        cleaned_no_tags = cleaned

    raw_chars = len(text)
    cjk_chars = 0
    other_non_ws_or_space = 0
    effective_chars = 0

    for ch in cleaned_no_tags:
        if ch in ("\r", "\n", "\t"):
            continue
        code = ord(ch)
        if code > 0x7F:
            # Treat CJK & non-ASCII Unicode chars as 2 effective chars (conservative estimate)
            cjk_chars += 1
            effective_chars += 2
        else:
            other_non_ws_or_space += 1
            effective_chars += 1

    return {
        "raw_chars": raw_chars,
        "non_ascii_chars": cjk_chars,
        "ascii_chars": other_non_ws_or_space,
        "inline_tags": tag_count,
        "effective_chars": effective_chars,
    }


def _split_long_piece(piece: str, max_chars: int) -> list[str]:
    """Recursively split an oversized piece by sentence, then clause, then hard wrap."""
    piece = piece.strip()
    if not piece:
        return []
    if len(piece) <= max_chars:
        return [piece]

    # Try sentence-ending punctuation
    for pattern in (
        r"(?<=[。！？!?；;…])",
        r"(?<=[，,、：:])",
        r"(?<=\s)",
    ):
        parts = [p for p in re.split(pattern, piece) if p]
        if len(parts) > 1:
            chunks: list[str] = []
            buf = ""
            for p in parts:
                if len(p) > max_chars:
                    if buf.strip():
                        chunks.append(buf.strip())
                        buf = ""
                    # Recurse only if current delimiter didn't shrink it enough
                    if pattern != r"(?<=\s)":
                        chunks.extend(_split_long_piece(p, max_chars))
                    else:
                        chunks.extend(_hard_wrap(p, max_chars))
                elif len(buf) + len(p) <= max_chars:
                    buf += p
                else:
                    if buf.strip():
                        chunks.append(buf.strip())
                    buf = p
            if buf.strip():
                chunks.append(buf.strip())
            if chunks:
                return chunks

    return _hard_wrap(piece, max_chars)


def _hard_wrap(text: str, max_chars: int) -> list[str]:
    out = []
    start = 0
    n = len(text)
    while start < n:
        end = min(start + max_chars, n)
        seg = text[start:end].strip()
        if seg:
            out.append(seg)
        start = end
    return out


def split_text(text: str, max_chars: int = 500) -> list[str]:
    """Split long text into natural chunks <= max_chars (safe for API limit 20,000)."""
    max_chars = max(50, min(int(max_chars), 10000))
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []

    # First split by paragraph breaks
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", normalized) if p.strip()]
    units: list[str] = []
    for para in paragraphs:
        if len(para) <= max_chars:
            units.append(para)
        else:
            # Split by single newlines first
            lines = [ln.strip() for ln in para.split("\n") if ln.strip()]
            for ln in lines:
                units.extend(_split_long_piece(ln, max_chars))

    # Merge adjacent small units when they fit nicely within max_chars
    merged: list[str] = []
    buf = ""
    for u in units:
        if not buf:
            buf = u
        elif len(buf) + 1 + len(u) <= max_chars:
            buf = f"{buf}\n{u}"
        else:
            merged.append(buf)
            buf = u
    if buf:
        merged.append(buf)

    return merged


def estimate_cost(
    text: str,
    model_id: str,
    max_chunk_chars: int = 500,
    custom_price_per_10k: float | None = None,
) -> dict:
    """Compute character counts, chunks preview, and estimated CNY cost."""
    model_info = get_model_info(model_id)
    provider = (model_info or {}).get("provider", "dashscope")
    price = (
        float(custom_price_per_10k)
        if custom_price_per_10k is not None
        else float(model_info["price_per_10k_chars"] if model_info else 2.0)
    )
    counts = count_effective_chars(text)
    chunks = split_text(text, max_chunk_chars)

    # Billing unit differs by provider:
    # - DashScope: ~2 chars per CJK, ~1 per ASCII
    # - Azure / Edge-TTS: billed per Unicode character (1 CJK = 1 char)
    if provider == "edge":
        billed_chars = 0
        est_cost = 0.0
    elif provider == "azure":
        billed_chars = counts["non_ascii_chars"] + counts["ascii_chars"]
        est_cost = round(billed_chars / 10000.0 * price, 4)
    else:
        billed_chars = counts["effective_chars"]
        est_cost = round(billed_chars / 10000.0 * price, 4)

    # Rough spoken duration estimate: ~4.2 Chinese chars/sec (~250 chars/min)
    approx_chars_for_time = counts["non_ascii_chars"] + counts["ascii_chars"] / 4.5
    est_seconds = round(approx_chars_for_time / 4.2) if approx_chars_for_time > 0 else 0

    return {
        **counts,
        "provider": provider,
        "billing_mode": (model_info or {}).get("billing_mode", "char"),
        "billed_chars": billed_chars,
        "chunk_count": len(chunks),
        "max_chunk_chars": max_chunk_chars,
        "price_per_10k_chars": price,
        "estimated_cost_cny": est_cost,
        "estimated_duration_sec": est_seconds,
        "chunks_preview": [
            {
                "index": i + 1,
                "chars": len(c),
                "effective_chars": count_effective_chars(c)["effective_chars"],
                "preview": c[:60] + ("..." if len(c) > 60 else ""),
                "text": c,
            }
            for i, c in enumerate(chunks[:200])
        ],
    }
