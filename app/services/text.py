from __future__ import annotations

import re
import unicodedata

_CJK = r"\u4e00-\u9fff\u3400-\u4dbf"
_CJK_RE = re.compile(f"[{_CJK}]")
_TOKEN_RE = re.compile(f"[a-z0-9_]+|[^{_CJK}a-z0-9_]+|[{_CJK}]+")
_SENTENCE_RE = re.compile(r"(?<=[。！？!?；;.\n])")


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.strip() for line in text.split("\n")]
    return "\n".join(lines).strip()


def tokens(text: str) -> list[str]:
    """Language-agnostic tokens: latin words plus CJK uni/bigrams."""
    out: list[str] = []
    for match in _TOKEN_RE.finditer((text or "").lower()):
        part = match.group(0)
        if _CJK_RE.match(part):
            if len(part) == 1:
                out.append(part)
            else:
                out.extend(part[i : i + 2] for i in range(len(part) - 1))
                out.extend(part)
        elif part.strip() and not part.isspace():
            out.append(part)
    return out


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    cjk = len(_CJK_RE.findall(text))
    latin = len(re.findall(r"[A-Za-z0-9_]+", text))
    other = max(0, len(text) - cjk - latin)
    return max(1, int(cjk + latin * 1.3 + other / 4))


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENTENCE_RE.split(text) if p and p.strip()]
    return parts


def chunk_text(text: str, target_tokens: int = 420, overlap_tokens: int = 60) -> list[str]:
    """Greedy sentence packing with tail overlap; preserves paragraph breaks."""
    text = normalize_text(text)
    if not text:
        return []
    sentences: list[str] = []
    for paragraph in re.split(r"\n{2,}", text):
        buf = ""
        for sentence in split_sentences(paragraph):
            if estimate_tokens(buf + sentence) > target_tokens and buf:
                sentences.append(buf.strip())
                buf = sentence
            else:
                buf += sentence
        if buf.strip():
            sentences.append(buf.strip())

    chunks: list[str] = []
    current: list[str] = []
    current_tokens = 0
    for sentence in sentences:
        size = estimate_tokens(sentence)
        if current and current_tokens + size > target_tokens:
            chunks.append("".join(current).strip())
            tail: list[str] = []
            tail_tokens = 0
            for prev in reversed(current):
                if tail_tokens + estimate_tokens(prev) > overlap_tokens:
                    break
                tail.insert(0, prev)
                tail_tokens += estimate_tokens(prev)
            current = tail
            current_tokens = tail_tokens
        current.append(sentence)
        current_tokens += size
    if current:
        chunks.append("".join(current).strip())
    return [c for c in chunks if c]
