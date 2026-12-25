"""Unit tests for LaTeX, Markdown, and plain-text metric counters."""

from tracker.counters import count_text_metrics


def test_markdown_strips_frontmatter_and_syntax():
    md = """---
title: Research Notes
tags: [thesis, draft]
---
# Literature Review
<!-- ignore this comment -->
Here is **bold** text with a [link](https://example.com) and a [[WikiPage|note]].

## Method
```python
def ignored():
    return 42
```
Final sentence here.
"""
    metrics = count_text_metrics(md, ".md")
    assert metrics["chapter"] == 1
    assert metrics["scene"] == 1
    # Literature Review (2) + Here is bold text with a link and a note (10) + Method (1) + Final sentence here (3) = 16
    assert metrics["word"] == 16


def test_latex_strips_preamble_comments_commands_and_math():
    tex = r"""
\documentclass{article}
\usepackage{amsmath}
\begin{document}
\chapter{Introduction}
% This commented sentence should not be counted at all.
This thesis investigates \textbf{automated} tracking \cite{smith2024} as shown in Equation~\ref{eq:one}.
\begin{equation}
E = mc^2 + \sum_{i=1}^{n} x_i
\end{equation}
\section{Motivation}
We also ignore inline math $a + b = c$ cleanly.
\end{document}
"""
    metrics = count_text_metrics(tex, ".tex", strip_latex_commands=True, strip_latex_math=True)
    assert metrics["chapter"] == 1
    assert metrics["scene"] == 1
    # "Introduction" + "This thesis investigates automated tracking as shown in Equation." + "Motivation" + "We also ignore inline math cleanly."
    assert metrics["word"] == 1 + 9 + 1 + 6


def test_plain_text_counts_words_and_lines():
    txt = "First line of text.\n\nSecond line here."
    metrics = count_text_metrics(txt, ".txt")
    assert metrics["word"] == 7
    assert metrics["line"] == 2
    assert metrics["chapter"] == 0
    assert metrics["scene"] == 0
