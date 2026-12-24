"""Persistent workflow records outside the repository."""
import hashlib, json, os, re, tempfile
from pathlib import Path
from datetime import datetime, timezone
from contextlib import contextmanager

def state_root():
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache")
    return base / "BlogWorkflow" / hashlib.sha256(os.fsencode(Path(__file__).resolve().parent)).hexdigest()[:16]

def path_for(run_id):
    if not isinstance(run_id, str) or not re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]{6}", run_id):
        raise ValueError("Invalid run ID.")
    return state_root() / f"{run_id}.json"


@contextmanager
def locked():
    """Keep simultaneous requests from racing on the shared homepage and Git index."""
    root = state_root()
    root.mkdir(parents=True, exist_ok=True)
    with (root / "workflow.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise RuntimeError("Another blog workflow is already running.") from error
        else:
            import fcntl
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                raise RuntimeError("Another blog workflow is already running.") from error
        yield
def load(run_id): return json.loads(path_for(run_id).read_text(encoding="utf-8"))
def save(record):
    root = state_root(); root.mkdir(parents=True, exist_ok=True); path = path_for(record["id"])
    fd, name = tempfile.mkstemp(dir=root, prefix="pending-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle: json.dump(record, handle, ensure_ascii=False, indent=2)
        Path(name).replace(path)
    finally: Path(name).unlink(missing_ok=True)
    return path
def fingerprint(paths):
    digest = hashlib.sha256()
    for path in sorted(map(Path, paths), key=lambda p: str(p)):
        digest.update(str(path).encode())
        try: digest.update(path.read_bytes())
        except OSError: digest.update(b"<missing>")
    return digest.hexdigest()
def new_record(slug, intent, mode, inputs):
    return {"version": 1, "id": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + os.urandom(3).hex(), "slug": slug,
            "intent": intent, "mode": mode, "created": datetime.now(timezone.utc).isoformat(),
            "fingerprint": inputs, "steps": {}, "approvals": [], "status": "running"}
