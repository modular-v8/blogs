"""Codex CLI worker adapter with role-configured prompts and strict JSON output."""
import json, shutil, subprocess, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent
ROLES = ROOT / "blog_workflow_roles"


def role_files():
    return sorted(ROLES.glob("*.yaml"))


def settings():
    try:
        import yaml
    except ImportError as error:
        raise RuntimeError("Install PyYAML to load blog workflow roles.") from error

    roles = {}
    for path in role_files():
        try:
            config = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        except yaml.YAMLError as error:
            raise ValueError(f"Invalid role YAML in {path.name}: {error}") from error
        if not isinstance(config, dict):
            raise ValueError(f"{path.name} must contain a role mapping.")
        for field in ("model", "instructions"):
            if not isinstance(config.get(field), str) or not config[field].strip():
                raise ValueError(f"{path.name} needs nonempty {field} text.")
        effort = config.get("reasoning_effort")
        if effort is not None and (not isinstance(effort, str) or not effort.isascii()
                                   or not effort.isalpha()):
            raise ValueError(f"{path.name} needs a reasoning_effort name or no value.")
        roles[path.stem] = config
    return roles


def schema_for(role_id):
    text={"type":"string"}
    card_props={"title":text,"description":text,"cta":text,"evidence_id":text}
    if role_id in ("writer_engineering","writer_author"):
        return {"type":"object","required":list(card_props),"properties":card_props,"additionalProperties":False}
    if role_id=="editor":
        props={**card_props,"pattern":text}
        return {"type":"object","required":list(props),"properties":props,"additionalProperties":False}
    if role_id=="implementer":
        props={"html":text,"summary":text}
        return {"type":"object","required":list(props),"properties":props,"additionalProperties":False}
    if role_id == "linkedin":
        return {"type": "object", "required": ["post"], "additionalProperties": False,
                "properties": {"post": {"type": "string", "minLength": 1}}}
    if role_id=="polish":
        props={"draft":text}
        return {"type":"object","required":list(props),"properties":props,"additionalProperties":False}
    proposal_props={"section":text,"type":{"enum":["Image","Animation"]},"title":text,"description":text,"placement":text,"purpose":text,"preferred":text,"states":{"type":"array","items":text},"controls":{"type":"array","items":text},"still_fallback":text,"assets":{"type":"array","items":text},"references":{"type":"array","items":text},"precedent":text}
    proposal={"type":"object","required":list(proposal_props),"properties":proposal_props,"additionalProperties":False}
    return {"type":"object","required":["proposals"],"properties":{"proposals":{"type":"array","items":proposal}},"additionalProperties":False}
def validate(value, schema, where="result"):
    if schema.get("type")=="object":
        if not isinstance(value,dict): raise ValueError(f"{where} must be an object.")
        for key in schema.get("required",[]):
            if key not in value: raise ValueError(f"{where} missing {key}.")
        if schema.get("additionalProperties") is False:
            extra=set(value)-set(schema.get("properties",{}))
            if extra: raise ValueError(f"{where} has unexpected fields: {sorted(extra)}")
        for key, sub in schema.get("properties",{}).items():
            if key in value: validate(value[key],sub,f"{where}.{key}")
    elif schema.get("type")=="array":
        if not isinstance(value,list): raise ValueError(f"{where} must be an array.")
        for i,item in enumerate(value): validate(item,schema.get("items",{}),f"{where}[{i}]")
    elif schema.get("type")=="string":
        if not isinstance(value,str) or len(value)<schema.get("minLength",0): raise ValueError(f"{where} must be nonempty text.")
    elif "enum" in schema and value not in schema["enum"]: raise ValueError(f"{where} must be one of {schema['enum']}.")
def run_role(role_id, payload):
    roles=settings()
    if role_id not in roles: raise ValueError(f"Unknown worker role: {role_id}")
    exe=shutil.which("codex.exe") or shutil.which("codex") or shutil.which("codex.cmd")
    if not exe: raise RuntimeError(f"Worker {role_id} unavailable: codex CLI not found on PATH.")
    role=roles[role_id]
    prompt=role["instructions"]
    request=prompt+"\n\nReturn only JSON matching the response schema. Input follows:\n"+json.dumps(payload,ensure_ascii=False)
    schema=schema_for(role_id)
    with tempfile.TemporaryDirectory(prefix="blog-worker-") as temp:
        schema_file=Path(temp)/"schema.json"; result_file=Path(temp)/"result.json"
        schema_file.write_text(json.dumps(schema),encoding="utf-8")
        command=[exe,"exec","--ephemeral","--sandbox","read-only","--model",role["model"],"--output-schema",str(schema_file),"--output-last-message",str(result_file),"-"]
        effort=role.get("reasoning_effort")
        if effort: command[2:2]=["-c",f'model_reasoning_effort="{effort}"']
        try:
            result = subprocess.run(command, input=request, encoding="utf-8", errors="replace",
                                    capture_output=True, cwd=ROOT, timeout=300)
        except subprocess.TimeoutExpired as exc: raise RuntimeError(f"Worker {role_id} timed out after 300 seconds.") from exc
        if result.returncode:
            raise RuntimeError(f"Worker {role_id} failed ({result.returncode}): "
                               f"{result.stderr.strip() or result.stdout.strip()}")
        output=result_file.read_text(encoding="utf-8-sig").strip() if result_file.exists() else result.stdout.strip()
    try: data=json.loads(output)
    except ValueError as exc: raise ValueError(f"Worker {role_id} returned invalid JSON: {exc}") from exc
    validate(data,schema,f"Worker {role_id} output")
    return data
