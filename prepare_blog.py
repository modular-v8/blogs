"""Prepare one blog post, its homepage card and a scoped Git index for review."""
import argparse
from datetime import date
import hashlib
from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import quote, unquote, urlsplit

sys.dont_write_bytecode = True
from md_to_blog import ROOT, check_html, render_article


def git(*args, data=None):
    run = subprocess.run(["git", "-C", str(ROOT), *args], input=data, capture_output=True)
    if run.returncode:
        raise ValueError(run.stderr.decode(errors="replace").strip() or f"git {args[0]} failed")
    return run.stdout


def required(obj, key):
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing text for {key} in publish.json.")
    return value.strip()


THUMBNAIL = "post image.png"


def image_sources(entry, filename):
    if "sources" in entry and "source" in entry:
        raise ValueError(f"Use either 'sources' or 'source' for {filename}.")
    sources = entry.get("sources", [entry.get("source")])
    if not isinstance(sources, list) or not sources:
        raise ValueError(f"Supply a nonempty sources array for {filename}.")
    for source in sources:
        if source == "original":
            continue
        if isinstance(source, str) and not re.search(r"\s", source):
            url = urlsplit(source)
            if url.scheme in ("https", "http") and url.hostname:
                continue
        raise ValueError(f"Supply a source URL or 'original' for {filename}.")
    return list(dict.fromkeys(sources))


def load_inputs(folder, *, article_only=False):
    config = json.loads((folder / "publish.json").read_text(encoding="utf-8-sig"))
    source_titles = config.get("source_titles", {})
    if not isinstance(source_titles, dict) or any(
            not isinstance(title, str) or not title.strip() for title in source_titles.values()):
        raise ValueError("Expected source_titles to map URLs to nonempty titles in publish.json.")
    card = {} if article_only else {k: required(config["card"], k) for k in ("title", "description", "cta")}
    figures = []
    for entry in config["images"]:
        filename = required(entry, "file")
        path = folder / filename
        if path.name.casefold() == THUMBNAIL:
            print(f"Excluded thumbnail: {filename}")
            continue
        fig = {k: required(entry, k) for k in ("alt", "at")}
        if (path.resolve().parent != folder / "assets" or path.is_symlink() or not path.is_file()
                or path.name not in {p.name for p in path.parent.iterdir()}
                or filename != f"assets/{path.name}"):
            raise ValueError(f"Expected an exact filename in {folder.name}/assets: {filename}")
        if path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".svg"}:
            raise ValueError(f"Unsupported image extension: {path.name}")
        fig.update(url=quote(filename), caption=entry.get("caption", ""),
                   sources=image_sources(entry, path.name))
        figures.append(fig)
    heroes = sum(f["at"] == "hero" for f in figures)
    if heroes > 1 or (not article_only and heroes == 0):
        raise ValueError("Choose one hero image from the article images.")
    return config, card, figures


def update_home(page, slug, card):
    grid = '<div class="posts__grid">'
    if page.count(grid) != 1:
        raise ValueError("Expected one homepage posts grid.")
    pattern = rf'<a class="post" href="blogs/{re.escape(slug)}/">.*?</a>'
    matches = list(re.finditer(pattern, page, re.S))
    if len(matches) > 1:
        raise ValueError(f"Duplicate homepage cards for {slug}.")
    if matches:
        found = matches[0]
        return page[:found.start()] + card + page[found.end():]
    return page.replace(grid, grid + "\n      " + card)


CUSTOM = re.compile(r"(<!-- CUSTOM START -->)(.*?)(<!-- CUSTOM END -->)", re.S)
STAMP = re.compile(r"<!-- prepared-blog ([0-9a-f]{64}) -->\n")


def digest(page):
    return hashlib.sha256(CUSTOM.sub(r"\1\3", page).encode()).hexdigest()


def prepare_article(folder, config, figures, workflow_html=""):
    target = folder / "index.html"
    published = None
    custom = ""
    if target.exists():
        existing = target.read_text(encoding="utf-8")
        stamp = STAMP.match(existing)
        if not stamp or digest(existing[stamp.end():]) != stamp[1] or len(CUSTOM.findall(existing)) != 1:
            raise ValueError(f"{target} contains hand-authored HTML. Preserved it; use a new post folder or explicitly migrate the page.")
        custom = CUSTOM.search(existing)[2]
        published = date.fromisoformat(re.search(r'<time datetime="([^"]+)">', existing)[1])
    for visual_id in re.findall(r"<!-- workflow-visual ([A-Z0-9]+) START -->", workflow_html):
        custom = re.sub(rf"<!-- workflow-visual {visual_id} START -->.*?<!-- workflow-visual {visual_id} END -->\n?",
                        "", custom, flags=re.S)
    custom += workflow_html
    rendered, count = render_article(folder / "Draft.md", published=published, figures=figures,
                                     article_title=config.get("article_title"),
                                     source_titles=config.get("source_titles", {}))
    animation_styles = "../../assets/blog-animation.css"
    if "blog-animation" in custom and animation_styles not in rendered:
        rendered = rendered.replace("</head>", f'  <link rel="stylesheet" href="{animation_styles}">\n</head>', 1)
    rendered = rendered.replace("  </main>", "    <!-- CUSTOM START -->" + custom + "<!-- CUSTOM END -->\n  </main>", 1)
    return f"<!-- prepared-blog {digest(rendered)} -->\n{rendered}", count


def write_if_changed(path, data):
    if path.exists() and path.read_bytes() == data:
        return
    path.write_bytes(data)


class ArticleLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.anchors = set()
        self.files = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if "id" in values:
            if values["id"] in self.ids:
                raise ValueError(f"Duplicate article ID {values['id']}")
            self.ids.add(values["id"])
        href = values.get("href", "")
        if href.startswith("#"):
            self.anchors.add(unquote(href[1:]))
        if tag == "img" and not values.get("alt", "").strip():
            raise ValueError("Article image needs alt text.")
        resource = href if tag == "link" else values.get("src")
        if resource:
            url = urlsplit(resource)
            if not url.scheme and not url.netloc:
                self.files.append(unquote(url.path))


def article_assets(folder, article):
    links = ArticleLinks()
    links.feed(article)
    if links.anchors - links.ids:
        raise ValueError(f"Broken article anchors: {sorted(links.anchors - links.ids)}")
    local = []
    for name in links.files:
        if Path(name).name.casefold() == THUMBNAIL:
            raise ValueError(f"Remove the post thumbnail from article resources: {name}")
        path = (folder / name).resolve()
        if not path.is_file() or not path.is_relative_to(ROOT):
            raise ValueError(f"Missing or invalid article resource: {name}")
        if name != Path(name).as_posix() or any(
                p.name not in {child.name for child in p.parent.iterdir()}
                for p in (path, *path.parents) if p != ROOT and p.is_relative_to(ROOT)):
            raise ValueError(f"Incorrect resource path casing: {name}")
        if path.is_relative_to(folder / "assets"):
            local.append(path)
        elif not path.is_relative_to(ROOT / "assets"):
            raise ValueError(f"Place article resources in the post's assets folder: {name}")
    return local


def prepare(folder, *, no_stage=False, workflow_html="", article_only=False):
    if folder.parent != ROOT / "blogs" or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", folder.name):
        raise ValueError("Choose a post folder under blogs/ with a lowercase URL slug.")
    article_only = article_only or bool(re.search(r"-trial(?:-\d+)?$", folder.name))
    target = folder / "index.html"
    if target.is_symlink():
        raise ValueError("Expected a regular article output file.")
    config, card, figures = load_inputs(folder, article_only=article_only)
    article, count = prepare_article(folder, config, figures, workflow_html)
    errors = check_html(article)
    if errors:
        raise ValueError("\n".join(errors))
    assets = article_assets(folder, article)
    if article_only:
        write_if_changed(target, article.encode())
        print(f"Article: {target.as_uri()}\nBody: {count} words")
        print("Rendered: Article only")
        print("Structurally checked: Article HTML, local resources, and credit anchors")
        print("Visually checked: Pending browser review (desktop and mobile)")
        print("Staged: Skipped (article-only preview)")
        return
    hero = next(f for f in figures if f["at"] == "hero")
    slug = folder.name
    markup = (f'<a class="post" href="blogs/{slug}/">\n        <div>\n'
              f'          <h2 class="post__title">{escape(card["title"])}</h2>\n'
              f'          <p class="post__dek">{escape(card["description"])}</p>\n'
              f'          <span class="post__cta">{escape(card["cta"].removesuffix("→").rstrip())} →</span>\n'
              f'        </div>\n        <div class="post__art"><img src="blogs/{slug}/{hero["url"]}" '
              f'alt="{escape(hero["alt"])}"></div>\n      </a>')
    home = ROOT / "index.html"
    if home.is_symlink():
        raise ValueError("Expected regular HTML output files.")
    working_home = home.read_bytes()
    def insert_card(raw):
        text = raw.decode("utf-8")
        newline = "\r\n" if "\r\n" in text else "\n"
        return update_home(text.replace("\r\n", "\n"), slug, markup).replace("\n", newline).encode()

    new_home = insert_card(working_home)
    if no_stage:
        write_if_changed(target, article.encode())
        write_if_changed(home, new_home)
        report(target, home, count, "Skipped (--no-stage)")
        return

    indexed_home = git("show", ":index.html")
    staged_home = insert_card(indexed_home)
    payloads = {home: staged_home, target: article.encode()}
    for path in assets:
        payloads[path] = path.read_bytes()
    paths = [p.relative_to(ROOT).as_posix() for p in payloads]
    if git("ls-files", "-u"):
        raise ValueError("Resolve the current Git merge conflicts before preparing a post.")
    staged = git("diff", "--cached", "--name-only", "-z").decode().split("\0")
    unrelated = [name for name in staged if name and name not in paths]
    if "index.html" in staged and insert_card(git("show", "HEAD:index.html")) != staged_home:
        unrelated.append("other staged homepage edits")
    if unrelated:
        raise ValueError("The index already includes other work: " + ", ".join(unrelated)
                         + ". Finish that staging session first.")
    # Use one index transaction. Render the card separately against the indexed
    # homepage so neighboring working-tree edits cannot enter the commit.
    records = bytearray()
    for path, name in zip(payloads, paths):
        existing = git("ls-files", "--stage", "--", name).decode()
        if existing and existing.split()[0] not in ("100644", "100755"):
            raise ValueError(f"Expected a regular file in the index at {name}.")
        if not existing:
            ignored = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", "--", name])
            if ignored.returncode != 1:
                raise ValueError(f"Cannot stage ignored path {name}.")
        oid = git("hash-object", "-w", "--path", name, "--stdin", data=payloads[path]).decode().strip()
        mode = existing.split()[0] if existing else "100644"
        records.extend(f"{mode} {oid}\t{name}\0".encode())
    write_if_changed(target, article.encode())
    write_if_changed(home, new_home)
    git("update-index", "-z", "--index-info", data=records)
    status = git("diff", "--cached", "--name-status").decode().strip()
    report(target, home, count, "Yes" if status else "No changes")
    if status:
        action = "Update" if git("ls-tree", "HEAD", "--", paths[1]) else "Add"
        changed = git("diff", "--cached", "--name-only", "-z").decode().split("\0")
        topic = config.get("article_title") or slug.replace("-", " ")
        scope = "article and homepage listing" if "index.html" in changed else "post"
        print(f"\n{status}\n\nSuggested commit message:\n{action} {topic} {scope}")


def report(article, homepage, count, staging):
    print(f"Article: {article.as_uri()}\nHomepage: {homepage.as_uri()}\nBody: {count} words")
    print("Rendered: Article and homepage card")
    print("Structurally checked: Article HTML, local resources, credit anchors, and homepage card")
    print("Visually checked: Pending browser review (desktop and mobile)")
    print(f"Staged: {staging}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--no-stage", action="store_true",
                        help="Render and check both pages without accessing the Git index.")
    parser.add_argument("--article-only", action="store_true",
                        help="Render a local article preview without updating the homepage or staging.")
    args = parser.parse_args()
    try:
        prepare(args.folder.resolve(), no_stage=args.no_stage, article_only=args.article_only)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(1, f"Could not prepare post: {exc}\n")


if __name__ == "__main__":
    main()
