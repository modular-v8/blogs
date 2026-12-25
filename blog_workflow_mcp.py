"""MCP stdio adapter for the fixed local blog workflow."""
from contextlib import redirect_stdout
from io import StringIO
import re
from mcp.server.fastmcp import FastMCP
import blog_workflow as workflow

mcp = FastMCP("blog-workflow")

@mcp.tool()
def start_blog_workflow(folder: str, intent: str = "prepare", no_stage: bool = True, original: str = "",
                        inputs: dict | None = None) -> str:
    """Start a preparation, copy, visual proposal, LinkedIn, or draft-polish run with optional manifest inputs."""
    if intent not in {"prepare", "copy", "visuals", "polish", "linkedin"}:
        raise ValueError("intent must be prepare, copy, visuals, polish, or linkedin")
    class Args: pass
    args=Args(); args.folder=folder; args.intent=intent; args.no_stage=no_stage; args.trial=bool(original); args.original=original or None; args.inputs=inputs
    capture=StringIO()
    with workflow.state.locked(), redirect_stdout(capture):
        workflow.start(args)
    return capture.getvalue()

@mcp.tool()
def resume_blog_workflow(run_id: str, approve: list[str] | None = None) -> str:
    """Resume a saved workflow and record explicit visual proposal approvals."""
    if not isinstance(run_id,str) or not re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]{6}",run_id): raise ValueError("Invalid run ID.")
    class Args: pass
    args=Args(); args.run_id=run_id; args.approve=approve or []
    capture=StringIO()
    with workflow.state.locked(), redirect_stdout(capture):
        workflow.resume(args)
    return capture.getvalue()

if __name__ == "__main__": mcp.run()
