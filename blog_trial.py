"""Create local trial folders and reuse verifiable image credits from the original."""
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
from urllib.parse import unquote, urlsplit

from md_to_blog import blocks


class PublishedFigures(HTMLParser):
    def __init__(self):
        super().__init__()
        self.heading = "hero"
        self.title = ""
        self.heading_tag = None
        self.heading_text = []
        self.figure = None
        self.figures = []
        self.in_caption = False
        self.source_id = None
        self.source_link = None
        self.sources = {}

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag in {"h1", "h2", "h3"}:
            self.heading_tag = tag
            self.heading_text = []
        elif tag == "figure":
            self.figure = {"at": self.heading, "credits": []}
        elif tag == "img" and self.figure is not None and "file" not in self.figure:
            self.figure.update(file=unquote(values.get("src") or ""), alt=values.get("alt") or "")
        elif tag == "figcaption":
            self.in_caption = True
        elif tag == "li":
            self.source_id = values.get("id")
        elif tag == "a":
            href = values.get("href") or ""
            if self.figure is not None and self.in_caption and href.startswith("#"):
                self.figure["credits"].append(unquote(href[1:]))
            if self.source_id and urlsplit(href).scheme in {"http", "https"}:
                self.source_link = (href, [])

    def handle_endtag(self, tag):
        if tag == self.heading_tag:
            heading = " ".join("".join(self.heading_text).split())
            if tag == "h1":
                self.title = heading
            else:
                self.heading = heading
            self.heading_tag = None
        elif tag == "figure" and self.figure is not None:
            self.figures.append(self.figure)
            self.figure = None
        elif tag == "figcaption":
            self.in_caption = False
        elif tag == "a" and self.source_link is not None:
            url, text = self.source_link
            title = " ".join("".join(text).split())
            self.sources.setdefault(self.source_id, (url, title))
            self.source_link = None
        elif tag == "li":
            self.source_id = None

    def handle_data(self, data):
        if self.heading_tag:
            self.heading_text.append(data)
        if self.source_link:
            self.source_link[1].append(data)


def trial_manifest(original):
    path = original / "publish.json"
    if path.is_file():
        config = json.loads(path.read_text(encoding="utf-8-sig"))
        return {key: config[key] for key in ("article_title", "images", "source_titles") if key in config}

    config = {"images": [], "source_titles": {}}
    article = original / "index.html"
    if not article.is_file():
        return config

    headings = {text for tag, text in blocks((original / "Draft.md").read_text(encoding="utf-8-sig"))
                if tag in {"h2", "h3"} and text.casefold() != "sources"}
    parsed = PublishedFigures()
    parsed.feed(article.read_text(encoding="utf-8-sig"))
    parsed.close()
    if parsed.title:
        config["article_title"] = parsed.title
    for figure in parsed.figures:
        file = Path(figure.get("file", ""))
        if file.parent != Path("assets") or file.name.casefold() == "post image.png" or not figure.get("alt"):
            continue
        path = original / file
        if not path.is_file() or path.is_symlink() or figure["at"] not in headings | {"hero"}:
            continue
        credits = figure.pop("credits")
        if not credits or any(credit not in parsed.sources for credit in credits):
            continue
        if figure["at"] == "hero" and any(item["at"] == "hero" for item in config["images"]):
            continue
        sources = [parsed.sources[credit] for credit in credits]
        config["source_titles"].update({url: title for url, title in sources if title})
        config["images"].append({**figure, "file": file.as_posix(), "sources": [url for url, _ in sources]})
    return config


def create_trial(original):
    if re.search(r"-trial(?:-\d+)?$", original.name):
        raise ValueError("Choose the original post, rather than a trial folder.")
    config = trial_manifest(original)
    number = 1
    while True:
        suffix = "-trial" if number == 1 else f"-trial-{number}"
        trial = original.with_name(original.name + suffix)
        try:
            trial.mkdir()
        except FileExistsError:
            number += 1
        else:
            break

    shutil.copyfile(original / "Draft.md", trial / "Draft.md")
    if (original / "assets").is_dir():
        def skip_links(directory, names):
            return [name for name in names if (Path(directory) / name).is_symlink()]
        shutil.copytree(original / "assets", trial / "assets", ignore=skip_links)
    (trial / "publish.json").write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return trial
