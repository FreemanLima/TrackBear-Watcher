"""Unit tests for LaTeX, Markdown, plain-text, and encoding metric counters."""

from pathlib import Path

from tracker.counters import count_file_metrics, count_text_metrics


def test_markdown_strips_frontmatter_comments_math_embeds_and_syntax():
    md = """---
title: Research Notes
tags: [thesis, draft]
---
# Literature Review
<!-- ignore this comment -->
%% ignore obsidian comment %%
![[diagram.png]]
Here is **bold** text with a [link](https://example.com) and a [[WikiPage|note]].

## Method
$$E = mc^2$$
```python
# This hash is code, NOT a chapter!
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
    assert metrics["word"] == 17


def test_latex_escaped_dollar_does_not_hide_paragraph():
    """H8: One \\$ must never swallow text up to the next inline $."""
    tex = r"Price is \$5. " + ("word " * 100) + r"Let $x$ be."
    metrics = count_text_metrics(tex, ".tex")
    # "Price is 5." (3) + 100x "word" + "Let be." (2) = 105
    assert metrics["word"] == 105


def test_latex_biblatex_href_endnote_skip_envs_alignat_and_linebreak_comment():
    assert count_text_metrics(r"text \parencite{a} \textcite{b} \autocite{c}", ".tex")["word"] == 1
    assert count_text_metrics(r"text \cite[see][p. 5]{smith}", ".tex")["word"] == 1
    assert count_text_metrics(r"\href{https://example.com}{click here}", ".tex")["word"] == 2
    assert count_text_metrics(r"\endnote{Hello world}", ".tex")["word"] == 2
    assert count_text_metrics("\\begin{tikzpicture}\n\\draw (0,0) -- (1,1) node {abc def};\n\\end{tikzpicture}", ".tex")["word"] == 0
    assert count_text_metrics("\\begin{lstlisting}\nfor i in range(10): print(i)\n\\end{lstlisting}", ".tex")["word"] == 0
    assert count_text_metrics("\\begin{alignat}{2}\na &= b \\\\\nc &= d\n\\end{alignat}", ".tex")["word"] == 0
    assert count_text_metrics("Hello\\\\% comment after linebreak\n", ".tex")["word"] == 1


def test_encodings_utf8_bom_utf16_and_latin1(tmp_path: Path):
    f_latin = tmp_path / "latin.txt"
    f_latin.write_bytes("ação não coração".encode("cp1252"))
    assert count_file_metrics(f_latin)["word"] == 3

    f_utf16 = tmp_path / "utf16.txt"
    f_utf16.write_bytes("one two three".encode("utf-16"))
    assert count_file_metrics(f_utf16)["word"] == 3

    f_bom = tmp_path / "bom.txt"
    f_bom.write_bytes("alpha beta gamma".encode("utf-8-sig"))
    assert count_file_metrics(f_bom)["word"] == 3


def test_missing_file_returns_none():
    """H1: unreadable/missing files must return None, never zeros."""
    assert count_file_metrics("does_not_exist_12345.tex") is None


def test_plain_text_counts_words_and_lines():
    txt = "First line of text.\n\nSecond line here."
    metrics = count_text_metrics(txt, ".txt")
    assert metrics["word"] == 7
    assert metrics["line"] == 2
    assert metrics["chapter"] == 0
    assert metrics["scene"] == 0


def test_r12_latex_linebreak_math_and_markdown_two_prices():
    # LaTeX: \\$x$ should keep the linebreak spacing cleanly
    assert count_text_metrics(r"alpha beta\\$x$ gamma delta epsilon", ".tex")["word"] == 5
    # Markdown: two prices on one line must NOT swallow the words between them
    md = "The coffee costs $5 and the sandwich costs $10 today."
    assert count_text_metrics(md, ".md")["word"] == 10


def test_latex_accents_do_not_split_words():
    assert count_text_metrics(r"caf\'e a\c{c}\~ao sa\'{\i}da", ".tex")["word"] == 3


