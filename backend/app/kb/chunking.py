"""Split document text into overlapping chunks that keep their section heading."""

from dataclasses import dataclass

TARGET_CHARS = 900
OVERLAP_CHARS = 150


@dataclass
class Chunk:
    index: int
    content: str
    heading: str | None


def _sections(text: str) -> list[tuple[str | None, str]]:
    """Split on Markdown headings; text before the first heading has no heading."""
    sections: list[tuple[str | None, list[str]]] = [(None, [])]
    for line in text.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if stripped.startswith("#"):
            sections.append((stripped.lstrip("#").strip() or None, []))
        else:
            sections[-1][1].append(line)
    return [(h, "\n".join(lines).strip()) for h, lines in sections if "\n".join(lines).strip()]


def _split_long(paragraph: str, size: int) -> list[str]:
    """Split one long paragraph at sentence or word boundaries."""
    out, rest = [], paragraph
    while len(rest) > size:
        cut = max(rest.rfind(sep, 0, size) for sep in (". ", "؟ ", "? ", "! ", "، ", "\n", " "))
        cut = cut + 1 if cut > size // 3 else size
        out.append(rest[:cut].strip())
        rest = rest[cut:]
    if rest.strip():
        out.append(rest.strip())
    return out


def chunk_text(text: str, title: str | None = None, size: int = TARGET_CHARS,
               overlap: int = OVERLAP_CHARS) -> list[Chunk]:
    chunks: list[Chunk] = []
    for heading, body in _sections(text):
        paragraphs = []
        for p in (p.strip() for p in body.split("\n\n")):
            if p:
                paragraphs.extend(_split_long(p, size))
        current = ""
        for p in paragraphs:
            if current and len(current) + len(p) + 2 > size:
                chunks.append(Chunk(len(chunks), current, heading))
                current = current[-overlap:].split(" ", 1)[-1] + "\n\n" + p
            else:
                current = f"{current}\n\n{p}" if current else p
        if current:
            chunks.append(Chunk(len(chunks), current, heading))

    # The title and heading go in front so a chunk is understandable on its own.
    for c in chunks:
        prefix = " — ".join(x for x in (title, c.heading) if x)
        if prefix:
            c.content = f"{prefix}\n{c.content}"
    return chunks
