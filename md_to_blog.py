#!/usr/bin/env python3
"""Render a simple blog Markdown draft into the site's HTML template.

Usage: python md_to_blog.py path/to/Draft.md [--output path/to/index.html]
The draft starts with a # title; its first paragraphs become the hero intro,
and subsequent ## headings become article sections. ### headings stay inside
their parent section. A final Sources section becomes a linked source list.
"""
from __future__ import annotations

import argparse
from datetime import date
import html
import re
import sys
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parent
TEMPLATE = ROOT / "index.template.html"


class MissingSourceTitles(ValueError):
    def __init__(self, urls):
        self.urls = sorted(urls)
        super().__init__("Add checked source titles to publish.json for:\n  " + "\n  ".join(self.urls))


def inline(text: str) -> str:
    """Escape text and support links, bold, and emphasis without raw HTML."""
    tokens: list[str] = []

    def stash(value: str) -> str:
        tokens.append(value)
        return f"\x00{len(tokens) - 1}\x00"

    text = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)",
                  lambda m: stash(f'<a href="{html.escape(m.group(2), quote=True)}">{html.escape(m.group(1))}</a>'), text)
    text = html.escape(text, quote=False)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    for i, value in enumerate(tokens):
        text = text.replace(f"\x00{i}\x00", value)
    return text


def blocks(source: str) -> list[tuple[str, str]]:
    """Parse headings and paragraphs; blank lines delimit paragraphs."""
    result: list[tuple[str, str]] = []
    paragraph: list[str] = []
    in_sources = False

    def flush() -> None:
        if paragraph:
            result.append(("p", " ".join(s.strip() for s in paragraph)))
            paragraph.clear()

    for line in source.splitlines():
        match = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if match:
            flush()
            if len(match.group(1)) in (2, 3) and match.group(2).casefold() == "sources":
                in_sources = True
            result.append(("h" + str(len(match.group(1))), match.group(2).strip()))
        elif not line.strip():
            flush()
        elif in_sources:
            result.append(("p", line.strip()))
        elif re.match(r"^\s*[-*+]\s+", line):
            flush()
            result.append(("li", re.sub(r"^\s*[-*+]\s+", "", line)))
        else:
            paragraph.append(line)
    flush()
    return result


def source_item(text: str, source_titles=None, missing_titles=None) -> str:
    text = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", text).strip()
    m = re.match(r"\[([^\]]+)\]\((<https?://[^\s>]+>|https?://(?:[^\s()]|\([^\s()]*\))+)\)(.*)", text)
    if m:
        label, url, tail = m.groups()
        url = url.removeprefix("<").removesuffix(">")
        label_html = inline(label)
    else:
        m = re.match(r"(?:<(https?://[^\s>]+)>|(https?://\S+))(.*)", text)
        if not m:
            return f"<li>{inline(text)}</li>"
        enclosed_url, bare_url, tail = m.groups()
        url = enclosed_url or bare_url
        title = source_titles.get(url) if source_titles is not None else None
        if not title and missing_titles is not None:
            missing_titles.add(url)
        label_html = html.escape(title or url)
    return (f'<li><a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener">'
            f'{label_html}</a>{inline(tail)}</li>')


def render_article(draft: Path, template_path: Path = TEMPLATE, *, figures=(),
                   published=None, article_title=None, source_titles=None) -> tuple[str, int]:
    parsed = blocks(draft.read_text(encoding="utf-8-sig"))
    if parsed and parsed[0][0] == "h1":
        title = parsed.pop(0)[1]
    elif article_title:
        title = article_title
    else:
        raise ValueError("Supply a # Title or an article_title in publish.json.")

    intro, sections, sources = [], [], []
    missing_titles = set() if source_titles is not None else None
    current = None
    in_sources = False
    words = []
    for tag, text in parsed:
        if tag in ("h2", "h3") and text.casefold() == "sources":
            in_sources = True
        elif in_sources:
            if tag not in ("p", "li"):
                raise ValueError("Sources must be the final section.")
            sources.append(source_item(text, source_titles, missing_titles))
        elif tag == "h2":
            current = []
            sections.append((text, current))
            words.append(text)
        elif current is None and tag == "p":
            intro.append(text)
            words.append(text)
        elif current is not None and tag in ("p", "h3", "li"):
            current.append((tag, text))
            words.append(text)
        else:
            raise ValueError(f"Unsupported heading or block near {text!r}.")
    if not intro or not sections:
        raise ValueError("Supply an introduction followed by at least one ## section.")

    def figure_html(fig):
        refs = []
        credits = []
        image_sources = fig["sources"] if "sources" in fig else [fig["source"]]
        for src in image_sources:
            if src == "original":
                credits.append("Original image by Bhavya Parekh.")
                continue
            href = html.escape(src, quote=True)
            index = next((i for i, item in enumerate(sources) if f'href="{href}"' in item), None)
            if index is None:
                index = len(sources)
                sources.append(source_item(src, source_titles, missing_titles))
            number = index + 1
            refs.append(f'<a href="#source-{number}">[{number}]</a>')
        if refs:
            label = "Image sources" if len(refs) > 1 else "Image source"
            credits.append(f'{label}: ' + ", ".join(refs))
        lazy = "" if fig["at"] == "hero" else ' loading="lazy"'
        return (f'<figure><div class="frame"><img src="{html.escape(fig["url"])}" '
                f'alt="{html.escape(fig["alt"])}"{lazy}></div>'
                f'<figcaption class="figure__src label" data-reading-time-exclude>'
                f'{html.escape(fig.get("caption", ""))} {" ".join(credits)}</figcaption></figure>')

    images = {}
    headings = [heading for heading, _ in sections]
    headings.extend(text for _, content in sections for tag, text in content if tag == "h3")
    for fig in figures:
        at = fig["at"]
        if at != "hero" and headings.count(at) != 1:
            raise ValueError(f'Image placement {at!r} must match one ## or ### heading.')
        images.setdefault(at, []).append(figure_html(fig))
    if missing_titles:
        raise MissingSourceTitles(missing_titles)

    section_html = []
    for heading, content in sections:
        body = []
        listing = False
        subsection = None
        for tag, text in content:
            if listing and tag != "li":
                body.append("</ul>")
            if tag == "h3":
                body.extend(images.get(subsection, []))
                subsection = text
            if tag == "li" and not listing:
                body.append("<ul>")
            listing = tag == "li"
            body.append(f"<{tag}>{inline(text)}</{tag}>")
        if listing:
            body.append("</ul>")
        body.extend(images.get(subsection, []))
        section_html.append(f'<section class="section"><h2>{inline(heading)}</h2>'
                            '<div class="prose">' + "\n".join(body) + '</div>'
                            + "\n".join(images.get(heading, [])) + '</section>')

    sources_html = ""
    if sources:
        items = [item.replace("<li>", f'<li id="source-{i}">', 1)
                 for i, item in enumerate(sources, 1)]
        sources_html = ('<section class="section sources" data-reading-time-exclude>'
                        '<h2>Sources</h2><ol>\n' + "\n".join(items) + '\n</ol></section>')
    day = published or date.today()
    suffix = "th" if 11 <= day.day <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(day.day % 10, "th")
    date_html = (f'<time datetime="{day.isoformat()}"><span class="reading-time__duration">'
                 f'{day:%B} {day.day}{suffix}</span>, {day.year}</time>')
    template = template_path.read_text(encoding="utf-8")
    template = re.sub(r"<!-- ANIMATION GUIDE\b.*?-->", "", template, flags=re.S)
    date_slot = "<!-- ARTICLE_DATE -->"
    if date_slot not in template:
        date_slot = 'Publication date: <span class="reading-time__duration">Month Day, Year</span>'
    slots = {
        "Sample Blog Title": html.escape(title),
        "A sample introduction to an automotive engineering story.":
            html.escape(html.unescape(re.sub("<[^>]+>", "", inline(intro[0])))[:200]),
        date_slot: date_html,
        "<!-- ARTICLE_INTRO -->": "\n".join(f"<p>{inline(p)}</p>" for p in intro),
        "<!-- ARTICLE_HERO -->": "\n".join(images.get("hero", [])),
        "<!-- ARTICLE_SECTIONS -->": "\n".join(section_html),
        "<!-- ARTICLE_SOURCES -->": sources_html,
    }
    for slot in slots:
        if slot not in template:
            raise ValueError(f"Missing template slot: {slot}")
    rendered = re.sub("|".join(map(re.escape, slots)), lambda m: slots[m[0]], template)
    plain = html.unescape(re.sub("<[^>]+>", "", inline(" ".join(words))))
    return rendered, len(re.findall(r"\w+(?:['’-]\w+)*", plain))


def render(draft: Path, output: Path, template_path: Path = TEMPLATE) -> None:
    rendered, _ = render_article(draft, template_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(rendered, encoding="utf-8", newline="\n")


class StructureCheck(HTMLParser):
    """Small regression check for document structure and balanced tags."""
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.errors: list[str] = []
        self.h1 = 0
        self.h2 = 0
        self.html = self.head = self.body = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "html": self.html = True
        if tag == "head": self.head = True
        if tag == "body": self.body = True
        if tag == "h1": self.h1 += 1
        if tag == "h2": self.h2 += 1
        if tag not in self.VOID: self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in self.VOID: return
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"Unexpected closing </{tag}> (open: {self.stack[-1] if self.stack else 'none'}).")
            return
        self.stack.pop()


def check(path: Path) -> list[str]:
    return check_html(path.read_text(encoding="utf-8"))


def check_html(source: str) -> list[str]:
    parser = StructureCheck()
    parser.feed(source)
    parser.close()
    errors = parser.errors[:]
    if parser.stack: errors.append("Unclosed tags: " + ", ".join(parser.stack[-8:]))
    if not (parser.html and parser.head and parser.body): errors.append("Missing html, head, or body element.")
    if parser.h1 != 1: errors.append(f"Expected exactly one h1; found {parser.h1}.")
    if parser.h2 < 1: errors.append("Expected at least one h2 section heading.")
    if "Sample Blog Title" in source or "Sample Section Heading" in source:
        errors.append("Template placeholder text remains in generated article.")
    if "<title>" not in source or 'name="description"' not in source:
        errors.append("Title or description metadata is missing.")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", type=Path, help="Markdown draft path")
    parser.add_argument("--output", "-o", type=Path, help="HTML output (default: draft's folder/index.html)")
    parser.add_argument("--template", type=Path, default=TEMPLATE, help="HTML template path")
    args = parser.parse_args()
    draft = args.draft.resolve()
    output = args.output.resolve() if args.output else draft.parent / "index.html"
    try:
        render(draft, output, args.template.resolve())
        errors = check(output)
        if errors:
            print(f"Created {output}, but regression checks failed:", file=sys.stderr)
            for error in errors: print(f"  - {error}", file=sys.stderr)
            return 1
        print(f"Created and checked {output}")
        return 0
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
