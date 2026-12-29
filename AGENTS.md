# Blog workflow

Keep each post folder under `blogs/<slug>/`. The workflow accepts either the slug or its `blogs/<slug>` path.

Use the fixed workflow for blog requests. From Codex chat, call `start_blog_workflow` and `resume_blog_workflow` when the local MCP tools are available. Otherwise, invoke the corresponding subcommand of `blog_workflow.py`. The [README](README.md) explains what the user can ask for and what the workflow does.

| What the user wants | Workflow action |
|---|---|
| Prepare a post | Start `prepare` with the post folder and any supplied manifest fields. Use preview mode unless the user requests staging. |
| Draft homepage copy, propose visuals, or review prose | Start `copy`, `visuals`, or `polish`. Return the suggestions for review. |
| Draft a LinkedIn post | Start `linkedin` for the post alone. Preparation includes the same draft. |
| Draft an Instagram caption | Start `instagram` for the caption alone. Preparation includes the same caption. |
| Apply approved visual ideas | Resume the saved run with the IDs the user approved. |
| Get a full trial report | Start `trial` with the original post as the folder. The workflow creates a fresh trial and returns homepage copy, visual ideas, LinkedIn copy, and an Instagram caption in one report. It reports blockers alongside completed results. |
| Preview a trial article | Start `trial` or resume a saved trial with `article_only=true` in the desktop tool or `--article-only` in the CLI. This renders and checks the trial article at desktop and mobile widths. All trials leave the homepage and Git index untouched. |

Worker roles, models, and reasoning settings live in `blog_workflow_roles/*.yaml`. The runner builds the editorial brief, dispatches workers, and validates their handoffs. Update `blog-style.json` when the user approves a reusable preference or animation precedent.

## Repository rules

- Keep the finished draft, user-supplied copy, and custom article content intact. A polish request returns a separate wording diff for review.
- Preserve existing Markdown source labels and exact URLs. For sources that still need a title, check the exact reference or a reliable listing of it. Report any reference you cannot verify. Keep `Post Image.png` for the user's thumbnail.
- Keep temporary files, run state, and standalone previews outside the repository. Use a fresh trial slug if the intended trial folder contains a copy of the original article HTML.
- Report rendering, structural checks, visual checks, and staging separately. Complete any pending visual inspection at desktop and mobile widths, including crop, legibility, controls, and reduced motion where applicable. Report specific blockers.
- Follow [ANIMATION_GUIDE.md](ANIMATION_GUIDE.md) and use the workflow approval path for animations. Use the shared `blog-animation` panel and `assets/blog-animation.css` for custom animation markup so typography, sizing, colors, and controls follow the article theme.
- Open the screenshots listed in the review report to inspect the rendered pages. Headless review opens its own Chromium instance. For a rendered post that still needs review, run `python -B blog_workflow_review.py <post-folder>`. If the local sandbox denies browser startup or profile access, retry the review-only command with execution approval. This leaves the rendered files and Git index intact.
- The user controls commits, pushes, and publication.
