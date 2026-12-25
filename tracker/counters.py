"""Smart metric counters for LaTeX (.tex), Markdown (.md), and plain text files."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, Optional

# Bump whenever counting logic changes so existing baselines auto-rebaseline cleanly (H7).
COUNTER_VERSION = 4

# Word token matching letters/digits including Unicode accented characters
WORD_RE = re.compile(r"\b[\w'-]+\b", re.UNICODE)

# Markdown patterns
MD_FRONTMATTER_RE = re.compile(r"\A---\s*\n.*?\n---\s*(?:\n|\Z)", re.DOTALL)
MD_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
MD_OBSIDIAN_COMMENT_RE = re.compile(r"%%.*?%%", re.DOTALL)
MD_CODE_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
MD_DISPLAY_MATH_RE = re.compile(r"\$\$.*?\$\$", re.DOTALL)
# R12: no space just inside the $ signs and no digit after closing $ (avoids eating two prices on one line)
MD_INLINE_MATH_RE = re.compile(r"(?<![\\$])\$(?![\s$])(?:\\.|[^$\\\n])*?(?<!\s)\$(?!\d)")
MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
MD_OBSIDIAN_EMBED_RE = re.compile(r"!\[\[[^\]]*\]\]")
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
MD_WIKILINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")
MD_HEADING_RE = re.compile(r"^#{1,6}\s+", re.MULTILINE)
MD_CHAPTER_RE = re.compile(r"^#\s+\S", re.MULTILINE)
MD_SCENE_RE = re.compile(r"^#{2,3}\s+\S", re.MULTILINE)

# LaTeX patterns
TEX_DOC_BODY_RE = re.compile(r"\\begin\{document\}(.*?)(?:\\end\{document\}|\Z)", re.DOTALL)
TEX_SKIP_ENV_RE = re.compile(
    r"\\begin\{(tikzpicture|circuitikz|lstlisting|verbatim|minted)\*?\}.*?\\end\{\1\*?\}",
    re.DOTALL,
)
TEX_MATH_ENV_RE = re.compile(
    r"\\begin\{(equation\*?|align\*?|alignat\*?|flalign\*?|gather\*?|multline\*?|eqnarray\*?|displaymath|math)\}"
    r".*?\\end\{\1\}",
    re.DOTALL,
)
TEX_DISPLAY_MATH_RE = re.compile(r"\\\[.*?\\\]|\$\$.*?\$\$", re.DOTALL)
# Ignore escaped \$ and preserve \\ before $ so \\$x$ never eats the linebreak (H8, R12)
TEX_INLINE_MATH_RE = re.compile(
    r"(?<!\\)((?:\\\\)*)(?:\$(?:\\.|[^$\\])+\$|\\\(.*?\\\))", re.DOTALL
)
TEX_HREF_RE = re.compile(r"\\href\{[^}]*\}\{([^}]*)\}")
TEX_CITE_RE = re.compile(r"\\[a-zA-Z]*cite[a-zA-Z]*\*?(?:\[[^\]]*\])*(?:\{[^}]*\})+")
TEX_IGNORE_CMD_WITH_ARG_RE = re.compile(
    r"\\(?:ref|eqref|autoref|cref|Cref|pageref|label|url|includegraphics|"
    r"bibliography|bibliographystyle|input|include|usepackage|documentclass|begin|end|"
    r"pagestyle|thispagestyle|vspace|hspace|setlength|addtolength|newcommand|renewcommand)"
    r"(?![a-zA-Z])\*?(?:\[[^\]]*\])*(?:\{[^}]*\})*",
)
TEX_CHAPTER_RE = re.compile(r"\\chapter\*?\s*(?:\[[^\]]*\])?\{")
TEX_SECTION_RE = re.compile(r"\\section\*?\s*(?:\[[^\]]*\])?\{")
TEX_FORMATTING_CMD_RE = re.compile(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?")
# Unwrap LaTeX accent commands including \i/\j so `caf\'e`, `a\c{c}\~ao`, `sa\'{\i}da` count as 1 word each
TEX_ACCENT_BRACE_RE = re.compile(r"\\(?:['`^\"~=.]|[uvHcdbkr])\{\\?([a-zA-Z])\}")
TEX_ACCENT_CHAR_RE = re.compile(r"\\['`^\"~=.]\s*([a-zA-Z])")
# Handle \\% (line break followed by comment) cleanly
TEX_COMMENT_LINE_RE = re.compile(r"(?<!\\)((?:\\\\)*)%.*$", re.MULTILINE)


def read_text_smart(path: Path) -> Optional[str]:
    """Read a text file handling UTF-8 BOM, UTF-16 BOM, and Windows-1252/Latin-1.

    Returns None if the file cannot be read (locked, deleted, permission error, etc.).
    """
    try:
        raw = path.read_bytes()
    except OSError:
        return None

    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            pass

    if raw.startswith(b"\xef\xbb\xbf"):
        try:
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            pass

    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _strip_tex(text: str, strip_commands: bool = True, strip_math: bool = True) -> str:
    # Remove non-prose environments first (before comments so % inside listings is ignored)
    cleaned = TEX_SKIP_ENV_RE.sub(" ", text)

    # Always remove unescaped comments
    cleaned = TEX_COMMENT_LINE_RE.sub(r"\1", cleaned)

    # Focus on document body when present
    match = TEX_DOC_BODY_RE.search(cleaned)
    if match:
        cleaned = match.group(1)

    if strip_math:
        cleaned = TEX_MATH_ENV_RE.sub(" ", cleaned)
        cleaned = TEX_DISPLAY_MATH_RE.sub(" ", cleaned)
        cleaned = TEX_INLINE_MATH_RE.sub(r"\1 ", cleaned)

    if strip_commands:
        cleaned = TEX_HREF_RE.sub(r"\1", cleaned)
        cleaned = TEX_CITE_RE.sub(" ", cleaned)
        cleaned = TEX_ACCENT_BRACE_RE.sub(r"\1", cleaned)
        cleaned = TEX_ACCENT_CHAR_RE.sub(r"\1", cleaned)
        cleaned = TEX_IGNORE_CMD_WITH_ARG_RE.sub(" ", cleaned)
        cleaned = TEX_FORMATTING_CMD_RE.sub(" ", cleaned)
        cleaned = cleaned.replace("{", " ").replace("}", " ")
        cleaned = cleaned.replace("~", " ")

    return cleaned


def _strip_markdown(text: str) -> tuple[str, str]:
    """Return (prose_without_syntax, text_without_frontmatter_and_code)."""
    no_front = MD_FRONTMATTER_RE.sub("", text)
    no_front = MD_HTML_COMMENT_RE.sub(" ", no_front)
    no_front = MD_OBSIDIAN_COMMENT_RE.sub(" ", no_front)
    no_code = MD_CODE_FENCE_RE.sub(" ", no_front)

    cleaned = MD_DISPLAY_MATH_RE.sub(" ", no_code)
    cleaned = MD_INLINE_MATH_RE.sub(" ", cleaned)
    cleaned = MD_OBSIDIAN_EMBED_RE.sub(" ", cleaned)
    cleaned = MD_IMAGE_RE.sub(r"\1", cleaned)
    cleaned = MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = MD_WIKILINK_RE.sub(lambda m: m.group(2) or m.group(1), cleaned)
    cleaned = MD_HEADING_RE.sub("", cleaned)
    cleaned = re.sub(r"[*_`~>|]", " ", cleaned)
    return cleaned, no_code


def count_text_metrics(
    text: str,
    extension: str,
    *,
    strip_latex_commands: bool = True,
    strip_latex_math: bool = True,
) -> Dict[str, int]:
    """Count all TrackBear-compatible metrics for a given document text.

    Note: `time` is accumulated by the watcher engine rather than document content.
    """
    ext = extension.lower()
    raw_non_empty_lines = sum(1 for line in text.splitlines() if line.strip())

    if ext == ".tex":
        cleaned = _strip_tex(
            text,
            strip_commands=strip_latex_commands,
            strip_math=strip_latex_math,
        )
        uncommented = TEX_SKIP_ENV_RE.sub(" ", text)
        uncommented = TEX_COMMENT_LINE_RE.sub(r"\1", uncommented)
        chapters = len(TEX_CHAPTER_RE.findall(uncommented))
        scenes = len(TEX_SECTION_RE.findall(uncommented))
    elif ext in {".md", ".markdown"}:
        cleaned, no_code = _strip_markdown(text)
        chapters = len(MD_CHAPTER_RE.findall(no_code))
        scenes = len(MD_SCENE_RE.findall(no_code))
    else:
        cleaned = text
        chapters = 0
        scenes = 0

    words = len(WORD_RE.findall(cleaned))
    pages = words // 250 if words > 0 else 0

    return {
        "word": words,
        "line": raw_non_empty_lines,
        "page": pages,
        "chapter": chapters,
        "scene": scenes,
    }


def count_file_metrics(
    file_path: str | Path,
    *,
    strip_latex_commands: bool = True,
    strip_latex_math: bool = True,
) -> Optional[Dict[str, int]]:
    """Read a file safely and compute its metrics.

    Returns None on read failure so callers never confuse locked/unreadable files with empty ones (H1).
    """
    path = Path(file_path)
    text = read_text_smart(path)
    if text is None:
        return None
    return count_text_metrics(
        text,
        path.suffix,
        strip_latex_commands=strip_latex_commands,
        strip_latex_math=strip_latex_math,
    )
