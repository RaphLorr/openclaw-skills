"""Production entry point called with a consumed gateway ticket."""
import hashlib
import json
import runpy
from pathlib import Path


def dispatch(group, phase, request):
    return _dispatch(group, phase, request, "prod")


def test_request(group, request):
    if request["operation"] not in ("contact-way.create", "contact-way.find", "contact-way.resend"):
        raise ValueError("unsupported test operation")
    return _dispatch(group, "test", request, "test")


def _dispatch(group, phase, request, environment):
    root = Path(__file__).resolve().parents[1]
    catalog = json.loads((root / "operations.json").read_text())
    name, inputs = request["operation"], request["inputs"]
    spec = catalog[name]
    if phase not in (("start", "confirm") if environment == "prod" else ("test",)) or not isinstance(inputs, dict):
        raise ValueError("invalid operation request")
    confirming = phase == "confirm"
    if confirming and not spec["writes"]:
        raise ValueError("read operation cannot be confirmed")
    api = runpy.run_path(str(root.parent / "wecom-api/scripts/wecom.py"))
    project, resolution = api["find_project"](api["read_json"](api["CONTEXT_MAP"], "项目上下文"), chat_id=group)
    if "projects" in spec and project["id"] not in spec["projects"]:
        raise ValueError("当前项目未启用此运营场景")
    env, corp, agent, _, egress = api["resolve_env"](project, environment)
    prod = project["wecom"]["environments"].get("prod") or {}
    if env == "test" and (corp, agent) == (str(prod.get("corpid", "")).strip(), str(prod.get("agentid", "")).strip()):
        raise ValueError("测试凭证指向生产应用，已停止。")
    identity = [group, project["id"], corp, agent, name, inputs, spec]
    binding = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    token = None
    if confirming:
        previous, token = request["token"].split(".", 1)
        if previous != binding or not token:
            raise ValueError("preview no longer matches")

    def call(method, path, *, body=None, query=None):
        endpoint = method + " " + path
        write = endpoint in spec["writes"]
        if (write and phase not in ("test", "confirm")) or (not write and endpoint not in spec["reads"] + spec.get("shared_reads", [])):
            raise ValueError("endpoint unavailable for this operation phase")
        try:
            return api["api_call"](corp, agent, method, path, params=query, payload=body, allow_write=write,
                                   resolution=resolution, chat_id=group, egress=egress)
        except api["WecomError"]:
            raise RuntimeError("企业微信请求失败") from None

    handler = runpy.run_path(str(root / "scripts" / spec["script"]))[spec["handler"]]
    kwargs = {}
    if spec.get("context"):
        kwargs["context"] = {"project": project["id"], "label": project.get("name") or project["id"],
                             "corp": corp, "agent": agent}
    result = handler(call, group, env, inputs, token, **kwargs)
    if spec["writes"] and phase == "start" and result.get("status") != "invalid_verification":
        snapshot = result.get("preview_token")
        if not isinstance(snapshot, str) or not snapshot:
            raise ValueError("missing preview snapshot")
        result["preview_token"] = binding + "." + snapshot
    else:
        result.pop("preview_token", None)
    return result
