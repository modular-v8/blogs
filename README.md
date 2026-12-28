# Blogs

Hand-written interactive automotive blog pages. The site uses plain HTML, CSS, and vanilla JavaScript and is deployed with GitHub Pages. The homepage shows posts newest first. [Live site](https://modular-v8.github.io/blogs/)

## Before you start

Put each post in `blogs/<post-slug>/`, with the finished `Draft.md` and your selected images in its `assets/` subfolder. Tell Codex which image is the hero and provide the credits. If an image is yours, say so. `Post Image.png` is reserved for your thumbnail. A slug such as `my-new-post` is enough to identify the folder in workflow commands.

Use a `#` title, introductory paragraphs, and `##` section headings. Put one reference per line under **Sources**. A Markdown reference such as `[Publisher - Article title](https://example.org/article)` keeps its label. For a bare URL, Codex checks the source and uses a readable title.

## What you can ask Codex

| Prompt | What you get |
|---|---|
| “Prepare `my-new-post` for review.” | An article preview, homepage card, and review report. Staging is skipped by default. |
| “Draft the homepage card for `my-new-post`.” | Just the headline, description, and link text in chat. |
| “Suggest images and animations for `my-new-post`.” | One still and one animation idea for each `##` section and each `###` subsection after the introduction, excluding Sources. |
| “Polish the draft for `my-new-post`.” | A `Draft_changed.md` file for you to review alongside the original. |
| “Approve P2 from run `<run-id>`.” | Codex resumes that run and applies the idea you selected. |
| “Run a trial of `<original-slug>` and give me the full report.” | A fresh trial folder and one report with suggested homepage copy, visual ideas, a LinkedIn draft, and an Instagram caption. |
| “Draft an Instagram caption for `my-new-post`.” | An editable caption based on the finalized draft and the published @_carsome_ blog companion posts. |
| “Preview the article from trial `<run-id>`.” | A desktop and mobile review of the trial article. The homepage and Git index are untouched. You can also ask for this preview when you start the trial. |
| “Prepare `my-new-post` for review and stage the changes.” | A review report with the scoped staged changes and proposed commit message, or the reason staging is blocked. |

## What happens behind the scenes

1. **Read the post.** Codex uses the finished draft, any post spec, existing homepage wording, and the assets and credits you supplied. The workflow records rendering inputs in a local `publish.json`.
2. **Draft missing copy and propose visuals.** Two writers independently draft homepage options, then an editor selects or refines one. Approved wording carries forward on routine reruns. The visual role proposes a still and an animation for each eligible section and subsection. The workflow uses a small set of relevant examples from earlier posts. The trial and its original are excluded from trial examples.
3. **Render when requested.** Normal preparation builds the article and updates its homepage card. A trial copies the original draft and assets to a new folder. It returns a report by default and renders only the article when you ask for a preview. The renderer keeps source labels, links image credits, and preserves protected custom content. The report includes a run ID so Codex can resume it later.
4. **Check and report.** Codex checks the article structure, image paths, credit links, and homepage card, then checks the two pages at desktop and mobile widths. The report lists rendering, structural checks, visual checks, and staging separately, with any outstanding checks or blockers. You decide when to commit and push.

## Source code

```text
.
├── assets/                   Shared site styles and scripts
├── blogs/                    Published posts and local drafts
├── blog_workflow.py          Runs the workflow and reports results
├── blog_workflow_mcp.py      Optional chat entry point
├── blog_workflow_workers.py  Runs workers and validates their output
├── blog_workflow_schemas/    JSON output contracts for worker roles
├── blog_workflow_state.py    Saves runs for approval and resume
├── blog_workflow_review.py   Browser checks and screenshots
├── blog_trial.py              Fresh trial folders and image credit reuse
├── blog_workflow_roles/
│   ├── writer_engineering.yaml  Homepage copy from an engineering detail
│   ├── writer_author.yaml       Homepage copy from the draft's voice
│   ├── editor.yaml              Selects the homepage card
│   ├── visual.yaml              Proposes stills and animations
│   ├── implementer.yaml         Builds approved animation markup
│   └── polish.yaml              Proposes wording edits
├── blog_context.py           Selects examples from published posts
├── blog-style.json           Stores editorial preferences and precedents
├── prepare_blog.py           Renders, validates, and stages post changes
├── md_to_blog.py             Converts Markdown into article HTML
└── index.template.html       Article template and animation guide
```

Each role's YAML file holds its model, reasoning effort, and instructions. The runner controls when each role is called. The workflow uses Python, Git, and the signed-in Codex CLI.

Preparation also returns an editable LinkedIn draft in the run report. To generate only the post, run `python -B blog_workflow.py linkedin <slug> --no-stage` or start the desktop workflow with intent `linkedin`. Keep `antipatterns.md` and `linkedin-context.json` in the repository root as local, Git-ignored inputs. The worker uses them alongside the finalized draft and the copy brief from `blog_context.py`. Add published examples to the JSON file's `pairs` array with `slug`, `post_url`, `text`, and `adaptation` fields. The current article and its trial original are excluded. The saved run retains the text for review.
