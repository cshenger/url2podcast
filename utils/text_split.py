"""面向 LLM 上下文窗口、按段落感知的文本分块。"""

from __future__ import annotations


def _split_long_paragraph(paragraph: str, max_chars: int) -> list[str]:
    """按句子、单词、字符的优先级切分过长的段落。"""
    remaining = paragraph.strip()
    chunks: list[str] = []
    while len(remaining) > max_chars:
        window = remaining[:max_chars]
        # 尽可能将边界后的句末标点一并纳入当前分块。
        boundary = max(window.rfind("。"), window.rfind("！"), window.rfind("？"),
                       window.rfind(". "), window.rfind("! "), window.rfind("? "))
        if boundary >= max_chars // 2:
            cut = boundary + (1 if boundary == len(window) - 1 or window[boundary] in "。！？" else 2)
        else:
            cut = window.rfind(" ")
            if cut < max_chars // 2:
                cut = max_chars
        chunks.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    if remaining:
        chunks.append(remaining)
    return chunks


def split_text(text: str, max_chars: int = 1800) -> list[str]:
    """将文本按顺序切分为多个分块，优先在段落边界处切分。

    过长的段落会尽可能在句子或空白边界处切分。空白会被规范化，空分块会被丢弃。
    """
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    paragraphs = [" ".join(paragraph.split()) for paragraph in text.split("\n") if paragraph.strip()]
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        pieces = _split_long_paragraph(paragraph, max_chars)
        for piece in pieces:
            if current and len(current) + 2 + len(piece) > max_chars:
                chunks.append(current)
                current = ""
            current = f"{current}\n\n{piece}" if current else piece
    if current:
        chunks.append(current)
    return chunks
