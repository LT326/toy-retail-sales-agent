"""切块：Markdown 标题感知的父子块切分。

为什么不用定长切块：政策类文档的答案几乎总落在某个小节里，
按标题切能保证"检索到的片段自带上下文"，避免答案落在切缝上。

产出每个块带 parent_title（标题路径），回答时用它做引用标注。
"""

import re

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
DEFAULT_MAX_LEN = 400
DEFAULT_OVERLAP = 60


def _flush(buffer: list[str], title: str, out: list[dict], overlap: int) -> None:
    """把缓冲区落成一个块。"""
    text = "\n".join(buffer).strip()
    if not text:
        return
    out.append({"parent_title": title, "content": text})


def split_markdown(
    text: str,
    max_len: int = DEFAULT_MAX_LEN,
    overlap: int = DEFAULT_OVERLAP,
) -> list[dict]:
    """按标题切分 Markdown 文本，超长小节再按段落二次切分。

    Args:
        text: Markdown 原文。
        max_len: 单块最大字符数。
        overlap: 相邻块的重叠字符数（防止答案落在切缝）。

    Returns:
        list[dict]: [{"parent_title": 标题路径, "content": 正文}, ...]。
    """
    out: list[dict] = []
    title_stack: list[tuple[int, str]] = []
    buffer: list[str] = []
    buffer_len = 0

    def current_title() -> str:
        return " / ".join(t for _, t in title_stack) or "未命名小节"

    def flush_with_overlap() -> None:
        nonlocal buffer, buffer_len
        if not buffer:
            return
        _flush(buffer, current_title(), out, overlap)
        # 保留尾部若干字符作为下一块的开头，制造重叠
        tail = "\n".join(buffer)[-overlap:] if overlap > 0 else ""
        buffer = [tail] if tail else []
        buffer_len = len(tail)

    def append(piece: str) -> None:
        """追加一段文本，超长就先落块（保证块长不超过 max_len）。"""
        nonlocal buffer, buffer_len
        while buffer and buffer_len + len(piece) + 1 > max_len:
            flush_with_overlap()
            if buffer and buffer_len + len(piece) + 1 > max_len:
                # 重叠尾巴本身就会超限：放弃重叠，避免死循环
                buffer = []
                buffer_len = 0
        buffer.append(piece)
        buffer_len += len(piece) + 1

    for raw_line in (text or "").splitlines():
        line = raw_line.rstrip()
        m = HEADING_RE.match(line)
        if m:
            flush_with_overlap()
            buffer = []
            buffer_len = 0
            level = len(m.group(1))
            title = m.group(2).strip()
            while title_stack and title_stack[-1][0] >= level:
                title_stack.pop()
            title_stack.append((level, title))
            append(line)
            continue

        # 超长单行（无换行的长段落）先按 max_len 切片，避免单块爆长
        if len(line) > max_len:
            for start in range(0, len(line), max_len):
                append(line[start : start + max_len])
        else:
            append(line)

    flush_with_overlap()
    # 去掉纯标题（没有正文）的碎片块
    return [
        chunk
        for chunk in out
        if len(re.sub(r"^#+\s*.*$", "", chunk["content"], flags=re.MULTILINE).strip()) > 0
    ]
