"""Smart metric counters for LaTeX (.tex), Markdown (.md), and plain text files."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict

# Word token matching letters/digits including Unicode accented characters
WORD_RE = re.compile(r"\b[\w'-]+\b", re.UNICODE)

# Markdown patterns
MD_FRONTMATTER_RE = re.compile(r"\A---\s*\n.*?\n---\s*(?:\n|\Z)", re.DOTALL)
MD_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
MD_CODE_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
MD_WIKILINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")
MD_HEADING_RE = re.compile(r"^#{1,6}\s+", re.MULTILINE)
MD_CHAPTER_RE = re.compile(r"^#\s+\S", re.MULTILINE)
MD_SCENE_RE = re.compile(r"^#{2,3}\s+\S", re.MULTILINE)

# LaTeX patterns
TEX_DOC_BODY_RE = re.compile(r"\\begin\{document\}(.*?)(?:\\end\{document\}|\Z)", re.DOTALL)
TEX_MATH_ENV_RE = re.compile(
    r"\\begin\{(equation\*?|align\*?|gather\*?|multline\*?|eqnarray\*?|displaymath)\}.*?\\end\{\1\}",
    re.DOTALL,
)
TEX_DISPLAY_MATH_RE = re.compile(r"\\\[.*?\\\]|\$\$.*?\$\$", re.DOTALL)
TEX_INLINE_MATH_RE = re.compile(r"\$(?:\\.|[^$\\])+\$|\\\(.*?\\\)", re.DOTALL)
TEX_IGNORE_CMD_WITH_ARG_RE = re.compile(
    r"\\(?:cite[a-zA-Z]*|ref|eqref|autoref|cref|Cref|pageref|label|url|href|includegraphics|"
    r"bibliography|bibliographystyle|input|include|usepackage|documentclass|begin|end|"
    r"pagestyle|thispagestyle|vspace|hspace|setlength|addtolength|newcommand|renewcommand)"
    r"(?:\[[^\]]*\])?(?:\{[^}]*\})*",
)
TEX_CHAPTER_RE = re.compile(r"\\chapter\*?\s*(?:\[[^\]]*\])?\{")
TEX_SECTION_RE = re.compile(r"\\section\*?\s*(?:\[[^\]]*\])?\{")
TEX_FORMATTING_CMD_RE = re.compile(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?")
TEX_COMMENT_LINE_RE = re.compile(r"(?<!\\)%.*$", re.MULTILINE)


def _strip_tex(text: str, strip_commands: bool = True, strip_math: bool = True) -> str:
    # Remove unescaped comments first
    cleaned = TEX_COMMENT_LINE_RE.sub("", text)

    # Focus on document body when present
    match = TEX_DOC_BODY_RE.search(cleaned)
    if match:
        cleaned = match.group(1)

    if strip_math:
        cleaned = TEX_MATH_ENV_RE.sub(" ", cleaned)
        cleaned = TEX_DISPLAY_MATH_RE.sub(" ", cleaned)
        cleaned = TEX_INLINE_MATH_RE.sub(" ", cleaned)

    if strip_commands:
        cleaned = TEX_IGNORE_CMD_WITH_ARG_RE.sub(" ", cleaned)
        cleaned = TEX_FORMATTING_CMD_RE.sub(" ", cleaned)
        cleaned = cleaned.replace("{", " ").replace("}", " ")
        cleaned = cleaned.replace("~", " ")

    return cleaned


def _strip_markdown(text: str) -> str:
    cleaned = MD_FRONTMATTER_RE.sub("", text)
    cleaned = MD_HTML_COMMENT_RE.sub(" ", cleaned)
    cleaned = MD_CODE_FENCE_RE.sub(" ", cleaned)
    cleaned = MD_IMAGE_RE.sub(r"\1", cleaned)
    cleaned = MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = MD_WIKILINK_RE.sub(lambda m: m.group(2) or m.group(1), cleaned)
    cleaned = MD_HEADING_RE.sub("", cleaned)
    # Strip emphasis / inline code markers
    cleaned = re.sub(r"[*_`~>|]", " ", cleaned)
    return cleaned


def count_text_metrics(
    text: str,
    extension: str,
    *,
    strip_latex_commands: bool = True,
    strip_latex_math: bool = True,
) -> Dict[str, int]:
    """Count all TrackBear-compatible metrics for a given document text.

    Note: `time` is handled by the watcher engine rather than document content.
    """
    ext = extension.lower()

    raw_non_empty_lines = sum(1 for line in text.splitlines() if line.strip())

    if ext == ".tex":
        cleaned = _strip_tex(
            text,
            strip_commands=strip_latex_commands,
            strip_math=strip_latex_math,
        )
        # Count chapters/sections ignoring comments
        uncommented = TEX_COMMENT_LINE_RE.sub("", text)
        chapters = len(TEX_CHAPTER_RE.findall(uncommented))
        scenes = len(TEX_SECTION_RE.findall(uncommented))
    elif ext in {".md", ".markdown"}:
        cleaned = _strip_markdown(text)
        no_front = MD_FRONTMATTER_RE.sub("", text)
        chapters = len(MD_CHAPTER_RE.findall(no_front))
        scenes = len(MD_SCENE_RE.findall(no_front))
    else:
        cleaned = text
        chapters = 0
        scenes = 0

    words = len(WORD_RE.findall(cleaned))
    # Approximate standard manuscript page count (~250 words/page)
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
) -> Dict[str, int]:
    """Read a file safely and compute its metrics."""
    path = Path(file_path)
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {"word": 0, "line": 0, "page": 0, "chapter": 0, "scene": 0}
    return count_text_metrics(
        text,
        path.suffix,
        strip_latex_commands=strip_latex_commands,
        strip_latex_math=strip_latex_math,
    )
