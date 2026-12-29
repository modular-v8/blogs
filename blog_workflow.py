"""Fixed-sequence blog workflow CLI for preparation, proposals, and review."""
import argparse, json, re, sys
from contextlib import redirect_stdout
from io import StringIO
from html.parser import HTMLParser
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import blog_workflow_state as state
import blog_workflow_workers as workers
import blog_context
from blog_trial import create_trial
from blog_workflow_review import review
from md_to_blog import ROOT, MissingSourceTitles, blocks

CARD = ("title", "description", "cta")
def brief(draft, kind, excludes=()):
    slug = draft.parent.name
    excluded = {slug, blog_context.TRIAL.sub("", slug), *excludes}
    style = json.loads((ROOT / "blog-style.json").read_text(encoding="utf-8-sig"))
    catalog = blog_context.load_catalog(blog_context.default_cache())
    return blog_context.make_brief(catalog, style, draft.read_text(encoding="utf-8-sig"), excluded, kind)
def linkedin_post(folder, original):
    draft = folder / "Draft.md"
    excluded = {folder.name, blog_context.TRIAL.sub("", folder.name), original}
    editorial = brief(draft, "copy", excluded)
    evidence = json.loads((ROOT / "linkedin-context.json").read_text(encoding="utf-8"))
    pairs = [pair for pair in evidence["pairs"] if pair["slug"] not in excluded]
    ranked = [example["post"] for example in editorial["examples"]]
    pairs.sort(key=lambda pair: ranked.index(pair["slug"]) if pair["slug"] in ranked else len(ranked))
    result = workers.run_role("linkedin", {
        "draft": draft.read_text(encoding="utf-8-sig"),
        "editorial": editorial,
        "pairs": pairs[:4],
        "antipatterns": (ROOT / "antipatterns.md").read_text(encoding="utf-8-sig"),
    })
    post = result["post"].strip()
    if not post:
        raise ValueError("LinkedIn role returned an empty post.")
    return post


def instagram_caption(folder, original):
    draft = folder / "Draft.md"
    excluded = {folder.name, blog_context.TRIAL.sub("", folder.name), original}
    result = workers.run_role("instagram", {
        "draft": draft.read_text(encoding="utf-8-sig"),
        "editorial": brief(draft, "copy", excluded),
        "antipatterns": (ROOT / "antipatterns.md").read_text(encoding="utf-8-sig"),
    })
    caption = result["caption"].strip()
    if not caption:
        raise ValueError("Instagram role returned an empty caption.")
    return caption


def card_from_config(folder):
    path = folder / "publish.json"
    if not path.exists(): return {}, {}
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    card = config.get("card", {})
    return config, {k: card[k] for k in CARD if isinstance(card.get(k), str) and card[k].strip()}
def save_config(folder, config):
    path = folder / "publish.json"
    path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
def validate_card(card):
    if any(not isinstance(card.get(k), str) or not card[k].strip() for k in CARD): raise ValueError("Editor result must contain nonempty title, description, and cta.")
    if not isinstance(card.get("pattern"), str) or not card["pattern"].strip(): raise ValueError("Editor must name the pattern behind its choice.")
    for value in (card["title"], card["description"], card["cta"]):
        if len(value) > 180: raise ValueError("Card field exceeds the 180 character limit.")
    return {k: card[k] for k in CARD}
def get_card(folder, record, force=False, excludes=(), persist=True):
    config, known = card_from_config(folder)
    if force:
        known = {}
    known.update(record.get("inputs", {}).get("card", {}))
    if len(known) == 3:
        record["steps"]["copy"] = {"status": "skipped", "reason": "All card fields already supplied", "result": known}
        return known
    draft = (folder / "Draft.md").read_text(encoding="utf-8-sig")
    passages = copy_passages(draft)
    if not passages:
        raise ValueError("The draft has no passages to ground homepage copy.")
    context = {"draft_passages": passages, "examples": brief(folder / "Draft.md", "copy", excludes),
               "author_supplied": known}
    roles = ("writer_engineering", "writer_author")
    failures = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = {pool.submit(workers.run_role, role, context): role for role in roles
                   if record["steps"].get(role, {}).get("status") != "success"}
        for future in as_completed(pending):
            role = pending[future]
            try:
                result = future.result()
                result = validate_worker_card(result, role, passages)
            except Exception as exc:
                record["steps"][role] = {"status": "failed", "reason": str(exc)}
                state.save(record)
                failures.append(f"Worker {role} failed: {exc}")
                continue
            record["steps"][role] = {"status": "success", "result": result}
            state.save(record)
    if failures:
        raise RuntimeError("\n".join(failures))
    editor = workers.run_role("editor", {**context, "options": [record["steps"][role]["result"] for role in roles]})
    editor = validate_worker_card(editor, "editor", passages)
    selected = validate_card(editor)
    for key, value in known.items(): selected[key] = value
    if persist:
        config.setdefault("card", {}).update(selected)
        save_config(folder, config)
    record["steps"]["copy"] = {"status": "success", "result": selected, "pattern": editor["pattern"],
                               "evidence_id": editor["evidence_id"], "evidence": editor["evidence"]}
    state.save(record)
    return selected
def copy_passages(draft):
    body = re.split(r"^#{2,3}[ \t]+Sources[ \t]*#*[ \t]*$", draft, maxsplit=1, flags=re.I | re.M)[0]
    blocks = [block.strip() for block in re.split(r"\n[ \t]*\n", body) if block.strip()]
    return {f"D{number}": block for number, block in enumerate(blocks, 1)}


def validate_worker_card(result, role, passages):
    for key in CARD:
        if not isinstance(result.get(key), str) or not result[key].strip():
            raise ValueError(f"Worker {role} output missing {key}.")
    evidence_id = result.get("evidence_id")
    if not isinstance(evidence_id, str) or evidence_id not in passages:
        raise ValueError(f"Worker {role} did not select a valid draft passage ID.")
    return {**result, "evidence": passages[evidence_id]}
def eligible_sections(draft):
    sections = []
    in_intro = True
    for level, heading in blocks(draft):
        if level not in {"h2", "h3"}:
            continue
        if heading.casefold() == "sources":
            break
        if level == "h2":
            in_intro = heading.casefold() in {"intro", "introduction"}
        if not in_intro:
            sections.append(heading)
    if len(set(sections)) != len(sections):
        raise ValueError("Give each visual section and subsection a unique heading.")
    return sections
def animation_guide():
    return (ROOT / "ANIMATION_GUIDE.md").read_text(encoding="utf-8").strip()


def get_visual(folder, record):
    if "visual" in record["steps"] and record["steps"]["visual"].get("status")=="success": return record["steps"]["visual"]["result"]
    draft=(folder/"Draft.md").read_text(encoding="utf-8-sig")
    assets=[]
    if (folder/"assets").exists(): assets=[f"assets/{p.name}" for p in (folder/"assets").iterdir() if p.is_file() and p.name.casefold()!="post image.png"]
    guide = animation_guide()
    excludes = [record["original"]] if record.get("original") else []
    context={"draft":draft,"sections":eligible_sections(draft),"assets":assets,"animation_guide":guide,"brief":brief(folder/"Draft.md","visual",excludes)}
    result=workers.run_role("visual",context)
    proposals=result.get("proposals") if isinstance(result,dict) else None
    if not isinstance(proposals,list): raise ValueError("Visual worker must return proposals array.")
    expected=set(context["sections"]); covered={x.get("section") for x in proposals if isinstance(x,dict)}
    if covered != expected or len(proposals)!=2*len(expected): raise ValueError("Visual output must contain exactly two proposals for every eligible section.")
    for section in expected:
        items=[x for x in proposals if x.get("section")==section]
        if {x.get("type") for x in items}!={"Image","Animation"}: raise ValueError(f"Visual section {section!r} needs one Image and one Animation proposal.")
        for item in items:
            if not all(isinstance(item.get(k), str) and item[k].strip() for k in ("placement","purpose")) or "preferred" not in item: raise ValueError(f"Incomplete visual proposal in {section!r}.")
            if item["type"]=="Animation" and (not (item.get("states") or item.get("controls")) or not item.get("still_fallback")): raise ValueError(f"Animation proposal in {section!r} needs states/controls and a still fallback.")
    by_section = {(item["section"], item["type"]): item for item in proposals}
    proposals = [by_section[section, kind] for section in context["sections"] for kind in ("Image", "Animation")]
    record["steps"]["visual"]={"status":"success","result":proposals}
    state.save(record)
    return proposals
def report(record, card=None, proposals=None):
    print(f"Run: {record['id']}  Post: {record['slug']}  Intent: {record['intent']}")
    if card:
        print("Card:")
        for key in CARD: print(f"  {key}: {card[key]}")
    if proposals:
        print("Visual proposals (approval required by ID):")
        for i, proposal in enumerate(proposals, 1):
            proposal_id = f"P{i}"
            approval = record.get("steps", {}).get("implementation", {}).get(proposal_id, {})
            print(f"  {proposal_id} [{proposal['section']} / {proposal['type']}] {proposal['title']}")
            for key in ("description", "placement", "purpose", "preferred", "states", "controls",
                        "still_fallback", "assets", "references", "precedent"):
                value = proposal.get(key)
                if value:
                    print(f"    {key.replace('_', ' ').capitalize()}: {', '.join(value) if isinstance(value, list) else value}")
            if approval:
                print(f"    Implementation: {approval['status']} {approval.get('reason', '')}")
    steps = record["steps"]
    rendered = steps.get("render", {})
    browser = steps.get("review", {})
    staged = steps.get("staging", {})
    report_only = record["intent"] == "trial" and not record.get("render_trial") and not record["approvals"]
    default_review = "skipped" if report_only else "pending"
    print(f"Rendered: {rendered.get('status', default_review)}")
    print(f"Structurally checked: {'passed' if rendered.get('status') == 'success' else default_review}")
    print(f"Visually checked: {browser.get('status', default_review)} {browser.get('reason', '')}")
    for check in browser.get("checks", []):
        print(f"  {check['page']} {check['width']} px: {check.get('loaded', 0)}/{check.get('images', 0)} images. Evidence: {check['evidence']}")
    print(f"Staged: {staged.get('status', 'skipped' if record['mode']=='preview' else 'pending')} {staged.get('reason', '')}")
    if rendered.get("details"):
        print(rendered["details"])
    if staged.get("details"):
        print(staged["details"])
    if record.get("unused_assets"):
        print("Supplied images available for review: " + ", ".join(record["unused_assets"]))
    if record.get("failure"):
        print(f"Workflow blocked at {record['failure']['step']}: {record['failure']['reason']}")
    for step, reason in record.get("trial_failures", {}).items():
        print(f"Trial step blocked ({step}): {reason}")
    if "linkedin" in steps:
        print("LinkedIn draft:")
        print(steps["linkedin"]["post"])
    if "instagram" in steps:
        print("Instagram caption:")
        print(steps["instagram"]["caption"])
    if "polish" in steps:
        polish = steps["polish"]
        if "draft_path" in polish:
            print(f"Proposed draft for review: {polish['draft_path']}")
        else:
            print("Proposed draft changes:")
            print(polish.get("diff") or "No wording changes proposed.")


class SourceTitle(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inside = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.inside = True

    def handle_endtag(self, tag):
        if tag == "title":
            self.inside = False

    def handle_data(self, data):
        if self.inside:
            self.parts.append(data)


def checked_title(url):
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None
    try:
        request = Request(url, headers={"User-Agent": "Mozilla/5.0 (Blog source verification)"})
        with urlopen(request, timeout=6) as page:
            if page.headers.get_content_type() not in {"text/html", "application/xhtml+xml"}:
                return None
            parser = SourceTitle()
            parser.feed(page.read(262144).decode(page.headers.get_content_charset() or "utf-8", errors="replace"))
    except (OSError, ValueError, LookupError):
        return None
    title = " ".join(" ".join(parser.parts).split())
    if not title or any(marker in title.casefold() for marker in ("access denied", "just a moment", "page not found")):
        return None
    return title


def render_and_review(folder, record, markup=None):
    import prepare_blog
    article_only = bool(record.get("article_only") or record.get("original") or
                        blog_context.TRIAL.search(folder.name))

    def render(no_stage):
        output = StringIO()
        options = {} if markup is None else {"workflow_html": markup}
        with redirect_stdout(output):
            prepare_blog.prepare(folder, no_stage=no_stage, article_only=article_only, **options)
        return "\n".join(line for line in output.getvalue().splitlines() if not line.startswith(
            ("Rendered:", "Structurally checked:", "Visually checked:", "Staged:")))

    config, _ = card_from_config(folder)
    if not article_only and not any(image.get("at") == "hero" for image in config.get("images", [])
               if Path(image.get("file", "")).name.casefold() != "post image.png"):
        candidates = sorted(p.name for p in (folder / "assets").glob("*") if p.is_file()
                            and p.name.casefold() != "post image.png")
        raise ValueError("Provide the hero image, its alt text and source in publish.json. Supplied files: "
                         + (", ".join(candidates) or "none"))
    try:
        details = render(True)
    except MissingSourceTitles as error:
        with ThreadPoolExecutor(max_workers=4) as pool:
            titles = dict(zip(error.urls, pool.map(checked_title, error.urls)))
        config.setdefault("source_titles", {}).update({url: title for url, title in titles.items() if title})
        save_config(folder, config)
        record["fingerprint"] = state.fingerprint(workflow_inputs(folder))
        state.save(record)
        details = render(True)
    record["steps"]["render"] = {"status": "success", "details": details}
    chosen = {item["file"] for item in config.get("images", [])}
    record["unused_assets"] = sorted(p.name for p in (folder / "assets").glob("*")
                                      if p.is_file() and p.name.casefold() != "post image.png"
                                      and p.suffix.casefold() in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".svg"}
                                      and f"assets/{p.name}" not in chosen)
    paths = [folder / "index.html", *workflow_inputs(folder)]
    if not article_only:
        paths.append(ROOT / "index.html")
    rendered_fingerprint = state.fingerprint(paths)
    browser = review(ROOT, folder.name, state.state_root() / "evidence" / record["id"],
                     article_only=article_only)
    record["steps"]["review"] = browser
    if record["mode"] == "preview" or article_only:
        record["steps"]["staging"] = {"status": "skipped"}
    elif browser["status"] in {"blocked", "failed"}:
        record["steps"]["staging"] = {"status": "pending", "reason": "Browser checks need attention."}
    elif state.fingerprint(paths) != rendered_fingerprint:
        record["steps"]["staging"] = {"status": "pending", "reason": "Files changed during review."}
    else:
        try:
            details = render(False)
            record["steps"]["staging"] = {"status": "complete", "details": details}
        except (OSError, ValueError) as error:
            record["steps"]["staging"] = {"status": "blocked", "reason": str(error)}
    record["fingerprint"] = state.fingerprint(workflow_inputs(folder))
    state.save(record)
def workflow_inputs(folder):
    paths=[folder/"Draft.md",folder/"spec.md",folder/"publish.json",ROOT/"blog-style.json",ROOT/"index.template.html"]
    paths.append(ROOT / "ANIMATION_GUIDE.md")
    paths.extend([ROOT / "linkedin-context.json", ROOT / "antipatterns.md"])
    paths.extend(workers.role_files())
    if (folder/"assets").is_dir(): paths.extend(p for p in (folder/"assets").iterdir() if p.is_file())
    return paths
def start(args):
    supplied = Path(args.folder)
    folder = ((ROOT / "blogs" / supplied) if len(supplied.parts) == 1 else (ROOT / supplied)).resolve()
    if folder.parent!=ROOT/"blogs" or not (folder/"Draft.md").is_file(): raise ValueError("Post folder must contain Draft.md directly under blogs/.")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", folder.name):
        raise ValueError("Choose a post folder with a lowercase URL slug.")
    original = args.original
    requested_preview = getattr(args, "article_only", False)
    if args.intent == "trial" and original:
        raise ValueError("Pass the original post as the folder for the trial action.")
    article_only = bool(requested_preview or original or args.intent == "trial" or blog_context.TRIAL.search(folder.name))
    mode = "preview" if args.no_stage or article_only else "normal"
    if args.trial and not args.original: raise ValueError("--trial requires --original SLUG.")
    if original and folder.name == original:
        raise ValueError("A trial must use a separate slug.")
    inputs = getattr(args, "inputs", None)
    if inputs and args.intent not in {"prepare", "copy", "trial"}:
        raise ValueError("Manifest inputs require a preparation, copy, or trial request.")
    if inputs and (not isinstance(inputs, dict) or set(inputs) - {"card", "article_title", "images", "source_titles"}):
        raise ValueError("Manifest inputs accept card, article_title, images, and source_titles.")
    if inputs and any(not isinstance(inputs[key], expected) for key, expected in
                      (("card", dict), ("article_title", str), ("images", list), ("source_titles", dict))
                      if key in inputs):
        raise ValueError("Manifest inputs require a card object, article-title string, image array and source-title object.")
    if inputs and any(key not in CARD or not isinstance(value, str) or not value.strip()
                      for key, value in inputs.get("card", {}).items()):
        raise ValueError("Card inputs must be nonempty title, description, or cta text.")
    if args.intent == "trial":
        original = folder.name
        folder = create_trial(folder)
    files=workflow_inputs(folder)
    record=state.new_record(folder.name,args.intent,mode,state.fingerprint(files)); record["original"]=original
    record["inputs"] = inputs or {}
    record["article_only"] = article_only
    record["render_trial"] = requested_preview and args.intent == "trial"
    state.save(record)
    advance(folder, record)


def merge_manifest(folder, inputs):
    config, _ = card_from_config(folder)
    config.update({key: value for key, value in inputs.items() if key not in {"card", "source_titles"}})
    for key in ("card", "source_titles"):
        if key in inputs:
            config.setdefault(key, {}).update(inputs[key])
    config.setdefault("images", [])
    save_config(folder, config)


def advance_trial(folder, record):
    steps = record["steps"]
    original = record.get("original")
    failures = {}

    def attempt(name, action):
        try:
            action()
        except (OSError, ValueError, RuntimeError, TypeError, KeyError) as error:
            failures[name] = str(error)

    if "copy" not in steps:
        attempt("copy", lambda: get_card(folder, record, force=True, excludes=[original] if original else (),
                                         persist=False))
    if "visual" not in steps:
        attempt("visual proposals", lambda: get_visual(folder, record))
    if "linkedin" not in steps:
        def draft_linkedin():
            steps["linkedin"] = {"status": "success", "post": linkedin_post(folder, original)}
        attempt("linkedin", draft_linkedin)
    if "instagram" not in steps:
        def draft_instagram():
            steps["instagram"] = {"status": "success", "caption": instagram_caption(folder, original)}
        attempt("instagram", draft_instagram)
    if record["render_trial"] or record["approvals"]:
        def render_trial():
            if "trial_manifest" not in steps:
                merge_manifest(folder, record["inputs"])
                steps["trial_manifest"] = {"status": "success"}
                record["fingerprint"] = state.fingerprint(workflow_inputs(folder))
                state.save(record)
            proposals = steps.get("visual", {}).get("result", [])
            markup = implement_approved(folder, record, proposals, record["approvals"]) if record["approvals"] else None
            render_and_review(folder, record, markup)
        attempt("render and review", render_trial)
    record["trial_failures"] = failures
    record["status"] = "blocked" if failures else "ready"
    record["fingerprint"] = state.fingerprint(workflow_inputs(folder))
    state.save(record)
    report(record, steps.get("copy", {}).get("result"), steps.get("visual", {}).get("result"))


def advance(folder, record):
    """Resume unfinished steps and retain a report even when a step fails."""
    intent = record["intent"]
    if intent == "trial":
        advance_trial(folder, record)
        return
    original = record.get("original")
    steps = record["steps"]
    card = steps.get("copy", {}).get("result")
    proposals = steps.get("visual", {}).get("result")
    record.pop("failure", None)
    step = "copy"
    try:
        if intent in {"prepare", "copy"} and card is None:
            inputs = record.get("inputs", {})
            if intent == "prepare" and (inputs or record.get("article_only")):
                merge_manifest(folder, inputs)
            card = get_card(folder, record, force=bool(original), excludes=[original] if original else [],
                            persist=intent == "prepare")
        if intent == "polish" and "polish" not in steps:
            step = "polish"
            changed_path = folder / "Draft_changed.md"
            if changed_path.exists():
                raise ValueError(f"{changed_path} already exists; move or rename it before starting another polish run.")
            original_text = (folder / "Draft.md").read_text(encoding="utf-8-sig")
            spec = folder / "spec.md"
            result = workers.run_role("polish", {"draft": original_text,
                                                "post_spec": spec.read_text(encoding="utf-8-sig") if spec.is_file() else ""})
            if not result["draft"].strip():
                raise ValueError("Polish role returned an empty draft.")
            with changed_path.open("x", encoding="utf-8", newline="") as output:
                output.write(result["draft"])
            steps["polish"] = {"status": "success", "draft_path": str(changed_path)}
        if intent in {"prepare", "linkedin"} and "linkedin" not in steps:
            step = "linkedin"
            steps["linkedin"] = {"status": "success", "post": linkedin_post(folder, original)}
            state.save(record)
        if intent in {"prepare", "instagram"} and "instagram" not in steps:
            step = "instagram"
            steps["instagram"] = {"status": "success", "caption": instagram_caption(folder, original)}
            state.save(record)
        step = "visual proposals"
        if intent in {"prepare", "visuals"} and proposals is None:
            proposals = get_visual(folder, record)
        step = "approved visuals"
        markup = implement_approved(folder, record, proposals, record["approvals"]) if record["approvals"] else None
        step = "render and review"
        if intent == "prepare" or record["approvals"]:
            render_and_review(folder, record, markup)
        record["status"] = "ready"
    except (OSError, ValueError, RuntimeError, TypeError, KeyError) as error:
        record["status"] = "blocked"
        record["failure"] = {"step": step, "reason": str(error)}
    finally:
        record["fingerprint"] = state.fingerprint(workflow_inputs(folder))
        state.save(record)
    report(record, card, proposals)
class FragmentCheck(HTMLParser):
    VOID={"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}
    PAINT = re.compile(r"(?:none|currentColor|inherit|transparent|var\(--diagram-(?:ink|muted|surface|accent|part|highlight)\)|url\(#[\w-]+\))", re.I)

    def __init__(self):
        super().__init__()
        self.stack = []
        self.errors = []
        self.roots = []

    def handle_starttag(self,tag,attrs):
        values=dict(attrs)
        if not self.stack:
            self.roots.append(tag)
        if tag in {"script","style","iframe","object","embed","base","form","link","font","foreignobject"}:
            self.errors.append(f"forbidden element <{tag}>")
        if any(name.startswith("on") for name in values): self.errors.append(f"event handler on <{tag}>")
        if "src" in values: self.errors.append(f"external or local src attribute on <{tag}>")
        if any(name.startswith("font-") or name in {"style", "font", "bgcolor", "background", "color"}
               for name in values):
            self.errors.append(f"use the shared animation styles for <{tag}>")
        for name in ("fill", "stroke", "stop-color", "flood-color"):
            if name in values and not self.PAINT.fullmatch(values[name] or ""):
                self.errors.append(f"use a shared diagram color for {name} on <{tag}>")
        if any(value and not value.startswith("#") for name, value in attrs if name in {"href", "xlink:href"}):
            self.errors.append("nonlocal link or asset")
        if tag not in self.VOID: self.stack.append(tag)
    def handle_endtag(self,tag):
        if tag in self.VOID: return
        if not self.stack or self.stack[-1]!=tag: self.errors.append(f"unbalanced </{tag}>")
        else: self.stack.pop()


def animation_markup(proposal_id, fragment):
    checker = FragmentCheck()
    checker.feed(fragment)
    checker.close()
    if checker.errors or checker.stack or checker.roots != ["figure"]:
        issues = checker.errors or checker.stack or ["expected one outer figure"]
        raise ValueError(f"Approved animation {proposal_id} failed the shared figure format: {'; '.join(issues)}")
    markup = re.sub(r"""\sxmlns=(["'])http://www\.w3\.org/(?:2000/svg|1999/xlink)\1""", "", fragment)
    if re.search(r"(?:url\s*\((?!#[\w-]+\))|@import|https?://|javascript:|data:)", markup, re.I):
        raise ValueError(f"Approved animation {proposal_id} contains an unsupported URL or import.")
    return f'<div class="blog-animation">\n{fragment}\n</div>'

def implement_approved(folder, record, proposals, approved):
    draft=(folder/"Draft.md").read_text(encoding="utf-8-sig")
    guide = animation_guide()
    chunks=[]
    for proposal_id in approved:
        proposal=proposals[int(proposal_id[1:])-1]
        previous = record["steps"].get("implementation", {}).get(proposal_id, {})
        section_slug = f"{record['id'].split('-')[-1].upper()}{proposal_id}"
        if previous.get("status") == "success":
            if previous.get("html"):
                markup = animation_markup(proposal_id, previous["html"])
                chunks.append(f"<!-- workflow-visual {section_slug} START -->\n{markup}\n<!-- workflow-visual {section_slug} END -->")
            continue
        if proposal["type"]=="Image":
            config,_=card_from_config(folder)
            asset=next((x for x in proposal.get("assets",[]) if isinstance(x,str) and (folder/x).is_file() and (folder/x).resolve().parent==(folder/"assets").resolve()),None)
            source_entry = next((item for item in config.get("images", []) if item.get("file") == asset), None)
            if source_entry:
                sources = source_entry.get("sources", [source_entry.get("source")])
            else:
                sources = proposal.get("references", [])
            if not asset:
                reason="No supplied asset named by this approved proposal exists in the post assets folder."
            elif not sources or any(src!="original" and src not in config.get("source_titles",{}) for src in sources):
                reason="The approved image needs an explicit source mapping and checked title before it can enter the manifest."
            else:
                images = config.setdefault("images", [])
                if not any(item.get("file") == asset and item.get("at") == proposal["section"] for item in images):
                    images.append({"file":asset,"at":proposal["section"],"alt":proposal["description"][:180],"caption":proposal["purpose"],"sources":sources})
                    save_config(folder,config)
                    record["fingerprint"] = state.fingerprint(workflow_inputs(folder))
                record["steps"].setdefault("implementation",{})[proposal_id]={"status":"success","result":"Added approved supplied image to publish.json"}
                state.save(record)
                continue
            record["steps"].setdefault("implementation",{})[proposal_id]={"status":"blocked","reason":reason}
            state.save(record)
            continue
        role_input={"draft":draft,"section":proposal["section"],"approved_proposal":proposal,"animation_guide":guide}
        try: result=workers.run_role("implementer",role_input)
        except Exception as exc:
            record["steps"].setdefault("implementation",{})[proposal_id]={"status":"failed","reason":str(exc)}; state.save(record); raise
        fragment=result["html"]
        markup = animation_markup(proposal_id, fragment)
        chunks.append(f"<!-- workflow-visual {section_slug} START -->\n{markup}\n<!-- workflow-visual {section_slug} END -->")
        record["steps"].setdefault("implementation",{})[proposal_id]={"status":"success","summary":result["summary"],"html":fragment}
        state.save(record)
    return "\n".join(chunks)

def resume(args):
    if not re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]{6}",args.run_id): raise ValueError("Invalid run ID.")
    record=state.load(args.run_id)
    if record.get("version")!=1: raise ValueError("Unsupported workflow record version.")
    folder=ROOT/"blogs"/record["slug"]
    if folder.parent!=ROOT/"blogs" or not (folder/"Draft.md").is_file(): raise ValueError("Saved post folder is missing or invalid.")
    if state.fingerprint(workflow_inputs(folder))!=record["fingerprint"]: raise ValueError("Draft, assets, editorial preferences, or role settings changed since this run. Review affected results before reusing them.")
    proposals=record.get("steps",{}).get("visual",{}).get("result",[])
    known={f"P{i}":p for i,p in enumerate(proposals,1)}
    unknown=set(args.approve)-set(known)
    if unknown: raise ValueError("Unknown proposal IDs: "+", ".join(sorted(unknown)))
    if getattr(args, "article_only", False):
        if record["intent"] != "trial":
            raise ValueError("Use article-only resume with a saved trial report.")
        record["render_trial"] = True
    record["approvals"]=sorted(set(record.get("approvals",[]))|set(args.approve)); state.save(record)
    advance(folder, record)
def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser=argparse.ArgumentParser(description=__doc__); sub=parser.add_subparsers(dest="command",required=True)
    for intent in ("prepare", "copy", "visuals", "polish", "linkedin", "instagram", "trial"):
        command = sub.add_parser(intent)
        command.add_argument("folder")
        if intent == "trial":
            command.set_defaults(no_stage=True, trial=False, original=None)
        else:
            command.add_argument("--no-stage", action="store_true")
            command.add_argument("--trial", action="store_true")
            command.add_argument("--original")
        command.add_argument("--inputs", type=json.loads)
        if intent in {"prepare", "trial"}:
            command.add_argument("--article-only", action="store_true",
                                 help="Render and review only the article. Trial otherwise returns a report.")
        command.set_defaults(func=start, intent=intent)
    p=sub.add_parser("resume"); p.add_argument("run_id"); p.add_argument("--approve",action="append",default=[])
    p.add_argument("--article-only", action="store_true", help="Render the article from a saved trial report.")
    p.set_defaults(func=resume)
    args=parser.parse_args()
    try:
        with state.locked():
            args.func(args)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError) as exc: parser.exit(1,f"Workflow stopped: {exc}\n")
if __name__=="__main__": main()
