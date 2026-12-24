"""Build a bounded editorial brief from shared preferences and existing blog posts."""
import argparse
from collections import Counter
import hashlib
from html.parser import HTMLParser
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
TRIAL = re.compile(r"-trial(?:-\d+)?$")
FIELDS = {"post__title": "title", "post__dek": "description", "post__cta": "cta"}
STOP = set("a an and are as at be but by for from had has have how in is it its of on or that the their this to used was were what when where which who why will with would you".split())


def compact(text, limit):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rsplit(" ", 1)[0] + "…"


class Examples(HTMLParser):
    def __init__(self):
        super().__init__()
        self.cards = {}
        self.headings = []
        self.figures = []
        self.card = None
        self.heading = "Introduction"
        self.figure = None
        self.capture = None

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        classes = values.get("class", "").split()
        if tag == "a" and "post" in classes:
            match = re.fullmatch(r"(?:\./)?blogs/([a-z0-9-]+)/(?:index\.html)?", values.get("href", ""))
            if match:
                self.card = match[1]
                self.cards[self.card] = {}
        field = next((FIELDS[c] for c in classes if c in FIELDS), None)
        if self.card and field:
            self.capture = (tag, field, [])
        elif tag in ("h1", "h2"):
            self.capture = (tag, "heading", [])
        elif tag == "figure":
            self.figure = {"section": compact(self.heading, 90)}
        elif tag == "img" and self.figure is not None and values.get("alt"):
            self.figure.setdefault("image", compact(values["alt"], 135))
        elif tag == "figcaption" and self.figure is not None:
            self.capture = (tag, "caption", [])

    def handle_endtag(self, tag):
        if self.capture and self.capture[0] == tag:
            _, field, text = self.capture
            self.capture = None
            value = compact("".join(text), 195)
            if field == "heading":
                self.heading = value
                self.headings.append(value)
            elif field == "caption" and self.figure is not None:
                self.figure[field] = value
            elif self.card:
                self.cards[self.card][field] = value
        if tag == "a":
            self.card = None
        if tag == "figure" and self.figure is not None:
            if "image" in self.figure:
                self.figures.append(self.figure)
            self.figure = None

    def handle_data(self, data):
        if self.capture:
            self.capture[2].append(data)


def read_examples(path):
    parser = Examples()
    parser.feed(path.read_text(encoding="utf-8-sig"))
    parser.close()
    return parser


def default_cache():
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache")
    key = hashlib.sha256(os.fsencode(ROOT)).hexdigest()[:16]
    return local / "BlogEditorial" / key / "catalog.json"


def load_catalog(cache):
    try:
        previous = json.loads(cache.read_text(encoding="utf-8"))
        if previous.get("version") != 1:
            previous = {}
    except (OSError, ValueError, AttributeError):
        previous = {}
    catalog = {"version": 1, "posts": {}}

    def extract(path, old, collect):
        info = path.stat()
        stamp = [info.st_mtime_ns, info.st_size]
        if old.get("stamp") == stamp:
            return old
        return {"stamp": stamp, **collect(read_examples(path))}

    catalog["home"] = extract(ROOT / "index.html", previous.get("home", {}),
                              lambda html: {"cards": html.cards})
    for slug, card in catalog["home"]["cards"].items():
        article = ROOT / "blogs" / slug / "index.html"
        if TRIAL.search(slug) or not article.is_file() or not all(k in card for k in FIELDS.values()):
            continue
        old = previous.get("posts", {}).get(slug, {})
        catalog["posts"][slug] = extract(
            article, old, lambda html: {"headings": html.headings, "figures": html.figures}
        )
    if catalog != previous:
        pending = None
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=cache.parent,
                                             delete=False) as handle:
                pending = Path(handle.name)
                json.dump(catalog, handle, ensure_ascii=False)
            pending.replace(cache)
        except OSError as error:
            print(f"Using the fresh brief, but could not save the catalog at {cache}: {error}",
                  file=sys.stderr)
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)
    return catalog


def terms(text):
    return set(re.findall(r"\b[\w-]{2,}\b", text.casefold())) - STOP


def make_brief(catalog, style, draft, excluded, kind):
    posts = {slug: post for slug, post in catalog["posts"].items() if slug not in excluded}
    cards = catalog["home"]["cards"]
    subjects = {}
    for slug, post in posts.items():
        figure_text = [value for figure in post["figures"] for value in figure.values()]
        subjects[slug] = terms(" ".join([slug.replace("-", " "), *cards[slug].values(),
                                        *post["headings"], *figure_text]))
    frequencies = Counter(word for words in subjects.values() for word in words)
    query = terms(re.split(r"(?im)^#{2,3}\s+sources\s*$", draft, maxsplit=1)[0])

    def score(words):
        return sum(math.log1p(len(posts) / frequencies[word]) for word in sorted(query & words)
                   if frequencies[word])

    ranked = sorted(posts, key=lambda slug: score(subjects[slug]), reverse=True)
    brief = {"rules": style[kind]}
    if kind == "copy":
        brief["examples"] = [{"post": slug, **cards[slug]} for slug in ranked[:4]]
    else:
        stills = []
        for slug in ranked:
            figures = [f for f in posts[slug]["figures"] if f["section"] in posts[slug]["headings"][1:]]
            if figures:
                chosen = max(figures, key=lambda fig: score(terms(" ".join(fig.values()))))
                stills.append({"post": slug, **chosen})
            if len(stills) == 2:
                break
        brief["images"] = stills
        brief["animations"] = [{"post": slug, **style["animation_examples"][slug]}
                               for slug in ranked if slug in style["animation_examples"]][:2]
    return brief


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", type=Path)
    parser.add_argument("--kind", choices=("copy", "visual"), required=True)
    parser.add_argument("--exclude", action="append", default=[], metavar="SLUG")
    parser.add_argument("--cache", type=Path, default=default_cache())
    args = parser.parse_args()
    try:
        draft = args.draft.resolve()
        cache = args.cache.resolve()
        if cache.is_relative_to(ROOT):
            raise ValueError("Keep the editorial cache outside the repository.")
        slug = draft.parent.name
        excluded = {slug, TRIAL.sub("", slug), *args.exclude}
        style = json.loads((ROOT / "blog-style.json").read_text(encoding="utf-8"))
        catalog = load_catalog(cache)
        brief = make_brief(catalog, style, draft.read_text(encoding="utf-8-sig"), excluded, args.kind)
        print(json.dumps(brief, ensure_ascii=True, indent=2))
    except (OSError, ValueError) as error:
        parser.exit(1, f"Could not build editorial context: {error}\n")


if __name__ == "__main__":
    main()
