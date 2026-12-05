"""Create, locate and deliver scoped contact-way QR archives."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import sqlite3
import subprocess
import tempfile
import urllib.parse
import urllib.request
import zipfile


TZ = timezone(timedelta(hours=8))
BASE = "/cgi-bin/externalcontact/"
ENV_LABEL = {"test": "测试", "prod": "生产"}


def home():
    return Path(os.environ.get("OPENCLAW_HOME") or Path.home() / ".openclaw")


def scope_key(group, env, inputs, context):
    group = re.sub(r"^(?:wechat|openclaw-weixin):group:", "", group)
    if not re.fullmatch(r"[0-9]+@chatroom", group) or inputs.get("environment") != env:
        raise ValueError("请明确本次使用测试环境或生产环境，并在项目群中操作。")
    return json.dumps(["default", group, context["project"], context["corp"], context["agent"], env])


def ledger():
    directory = home() / "data/wecom-operations"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(directory / "contact-ways.sqlite")
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS codes(
        scope TEXT, request TEXT, created TEXT, config TEXT, snapshot TEXT, state TEXT, audience TEXT,
        PRIMARY KEY(scope,request), UNIQUE(scope,config))""")
    return db


def audience(call, users, parties):
    names = []
    for uid in users:
        member = call("GET", "/cgi-bin/user/get", query={"userid": uid})
        if member.get("userid") != uid:
            raise ValueError("员工身份核对失败")
        names.append(member.get("name") or uid)
    for pid in parties:
        department = call("GET", "/cgi-bin/department/get", query={"id": pid})["department"]
        if department.get("id") != pid:
            raise ValueError("部门身份核对失败")
        names.append(department["name"])
    return "、".join(names)


def download(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http","https") or not (parsed.hostname or "").endswith(".qpic.cn") or parsed.username or parsed.password or parsed.port:
        raise ValueError("无法验证二维码原图地址")
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    with opener.open(parsed._replace(scheme="https").geturl(), timeout=15) as response:
        data = response.read(5 * 1024 * 1024 + 1)
    if len(data) > 5 * 1024 * 1024:
        raise ValueError("原图超过大小限制")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return data, "png"
    if data.startswith(b"\xff\xd8\xff"):
        return data, "jpg"
    raise ValueError("未取得有效的二维码原图")


def send_zip(group, archive):
    subprocess.run(["openclaw", "message", "send", "--channel", "openclaw-weixin", "--account", "default",
                    "--target", group, "--media", str(archive)], capture_output=True, check=True, timeout=45)


def deliver(call, group, env, context, row, expected=None):
    cid = row["config"]
    details = call("POST", BASE+"get_contact_way", body={"config_id": cid})["contact_way"]
    if details.get("config_id") != cid or details.get("scene") != 2 or type(details.get("skip_verify")) is not bool:
        raise ValueError("读回配置不完整")
    users, parties = details.get("user") or [], details.get("party") or []
    if expected and (set(users) != set(expected.get("user", [])) or set(parties) != set(expected.get("party", []))
                     or (details.get("state") or "") != expected["state"] or details["skip_verify"] != expected["skip_verify"]
                     or details["type"] != expected["type"]):
        raise ValueError("读回与创建请求不一致")
    if not (users or parties):
        raise ValueError("读回缺少接待范围")
    names = audience(call, users, parties)
    state = details.get("state") or ""
    image, ext = download(details["qr_code"])
    label = ENV_LABEL[env]
    title = "联系我_" + "_".join(re.sub(r"[^\w-]", "_", value)[:24] for value in [names,label,state or "无渠道"])
    filename = title + "." + ext
    kind = "部门多人码" if parties and not users else ("单人码" if details["type"] == 1 else "多人码")
    reception = "接待范围" if users and parties else ("接待部门" if parties else "接待员工")
    verification = "扫码添加时无需验证" if details["skip_verify"] else "扫码添加时需要验证"
    text = (f"企业微信「联系我」二维码\n\n项目：{context['label']}\n环境：{label}环境（{env}）\n"
            f"创建时间：{row['created'][:16]}（北京时间）\n\n二维码类型：{kind}\n{reception}：{names}\n"
            f"渠道标识（state）：{state or '未设置'}\n好友验证：{verification}\n\n"
            f"配置编号（config_id）：{cid}\n二维码原图：{filename}\n")
    out = home() / "media/outbound"
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=out) as temp:
        archive = Path(temp) / (title + ".zip")
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as package:
            package.writestr(filename, image)
            package.writestr("二维码信息.txt", text.encode("utf-8"))
        send_zip(group, archive)
    return {"configId": cid, "message": f"{label}环境二维码已按 ZIP 文件发送。"}


def create(call, group, env, inputs, token, *, context):
    scope = scope_key(group,env,inputs,context)
    users, parties = inputs.get("users", []), inputs.get("departments", [])
    if (not isinstance(users,list) or not isinstance(parties,list) or bool(users) == bool(parties)
        or not all(isinstance(x,str) and x.strip() == x and x for x in users)
        or not all(type(x) is int and x > 0 for x in parties)):
        raise ValueError("请提供已解析的员工列表或部门列表")
    users, parties = sorted(set(users)), sorted(set(parties))
    state, verify = inputs.get("state", ""), inputs.get("skipVerify", True)
    request = inputs.get("requestId")
    if (not isinstance(state,str) or len(state)>30 or any(ord(c)<32 for c in state)
        or type(verify) is not bool or not isinstance(request,str) or not request.strip() or len(request)>200):
        raise ValueError("渠道、验证设置或原始请求编号无效")
    names = audience(call, users, parties)
    body = {"scene":2, "type":1 if len(users)==1 else 2, "state":state, "skip_verify":verify}
    body["user" if users else "party"] = users or parties
    snapshot = hashlib.sha256(json.dumps([scope, request, body,names], sort_keys=True).encode()).hexdigest()
    if env == "prod" and token is None:
        return {"project":context["label"], "environment":env, "audience":names, "state":state,
                "skip_verify":verify, "preview_token":snapshot}
    if env == "prod" and token != snapshot:
        raise ValueError("接待范围已变化，请重新预览")
    with closing(ledger()) as db:
        with db:
            reserved = db.execute("INSERT OR IGNORE INTO codes VALUES(?,?,?,NULL,?,?,?)",
                (scope,request,datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"),snapshot,state,names)).rowcount
        if reserved:
            try:
                result = call("POST", BASE+"add_contact_way", body=body)
                cid = result["config_id"]
                if not isinstance(cid,str) or not cid:
                    raise ValueError("无配置编号")
                with db:
                    db.execute("UPDATE codes SET config=? WHERE scope=? AND request=?", (cid,scope,request))
            except Exception:
                return {"message":"创建结果待核查，请先按创建时间和渠道查询。不要重复建码。"}
        row = db.execute("SELECT * FROM codes WHERE scope=? AND request=?", (scope,request)).fetchone()
        if row["snapshot"] != snapshot or not row["config"]:
            return {"message":"本次请求已有记录，创建结果或参数需核查。"}
        if not reserved:
            return {"configId":row["config"],"message":"本次请求的二维码已登记。如需 ZIP，请补发原码。"}
        try:
            return deliver(call,group,env,context,row,body)
        except Exception:
            return {"configId":cid,"message":f"二维码已创建并登记。ZIP 交付尚未确认，可按配置编号 {cid} 补发。"}


def find(call, group, env, inputs, token, *, context):
    scope = scope_key(group,env,inputs,context)
    clauses, values = ["scope=?"], [scope]
    for field, column in (("state","state"),("since","created"),("through","created"),("audience","audience")):
        if field in inputs:
            clauses.append({"since":"substr(created,1,10)>=?", "through":"substr(created,1,10)<=?",
                            "audience":"instr(audience,?)>0"}.get(field, column+"=?"))
            values.append(inputs[field])
    with closing(ledger()) as db:
        rows = db.execute("SELECT created,state,audience,config AS configId FROM codes WHERE "
                          + " AND ".join(clauses) + " ORDER BY created DESC", values)
        return {"records":[dict(row) for row in rows]}


def resend(call, group, env, inputs, token, *, context):
    scope = scope_key(group,env,inputs,context)
    with closing(ledger()) as db:
        row = db.execute("SELECT * FROM codes WHERE scope=? AND config=?", (scope, inputs["configId"])).fetchone()
    if not row:
        raise ValueError("当前群和环境未登记此码")
    return deliver(call,group,env,context,row)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--env", required=True, choices=["test"])
    parser.add_argument("--chat-id", required=True)
    parser.add_argument("action", choices=["create","find","resend"])
    parser.add_argument("--inputs", required=True, type=json.loads)
    args = parser.parse_args()
    if not isinstance(args.inputs, dict) or args.inputs.get("environment", args.env) != args.env:
        parser.error("输入环境与命令环境不一致")
    args.inputs["environment"] = args.env
    run = runpy.run_path(str(Path(__file__).with_name("production.py")))["test_request"]
    try:
        print(json.dumps(run(args.chat_id, {"operation":"contact-way."+args.action, "inputs":args.inputs}), ensure_ascii=False))
    except Exception:
        parser.exit(2, "操作未完成，请核对环境、群绑定、参数和二维码台账。\n")
