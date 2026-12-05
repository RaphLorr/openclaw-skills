import argparse
from datetime import date, datetime, time, timedelta, timezone
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys

TZ = timezone(timedelta(hours=8))


def request(args, endpoint, body, write=False):
    helper = Path(os.environ.get("OPENCLAW_HOME", "~/.openclaw")).expanduser() / "workspace/skills/wecom-api/scripts/wecom.py"
    cmd = [sys.executable, str(helper), "call", "POST",
           "/cgi-bin/externalcontact/" + endpoint, "--env", args.env,
           "--chat-id", args.chat_id, "--json-body", json.dumps(body)]
    if write:
        cmd.append("--allow-write")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    try:
        data, _ = json.JSONDecoder().raw_decode(proc.stdout.lstrip())
    except ValueError:
        raise RuntimeError(f"{endpoint}: no API result; helper exit={proc.returncode}") from None
    if proc.returncode or data.get("errcode") != 0:
        raise RuntimeError(f"{endpoint}: errcode={data.get('errcode')}; helper exit={proc.returncode}")
    return data


def get(call, cid):
    c = call("get_contact_way", {"config_id": cid})["contact_way"]
    if c["config_id"] != cid:
        raise ValueError("configuration ID mismatch")
    return c


def public(c):
    result = {k: c.get(k) for k in ("config_id", "state", "user", "party", "type", "scene", "skip_verify", "is_temp")}
    if isinstance(c.get("qr_code"), str) and c["qr_code"]:
        result["qr_fingerprint"] = hashlib.sha256(c["qr_code"].encode()).hexdigest()
    return result


def inventory(call, since, through):
    if since > through:
        raise ValueError("since is later than through")
    body = {"start_time": int(datetime.combine(since, time.min, TZ).timestamp()),
            "end_time": int(datetime.combine(through, time.max, TZ).timestamp()), "limit": 100}
    ids, seen = {}, set()
    while True:
        page = call("list_contact_way", body)
        for row in page["contact_way"]:
            ids[row["config_id"]] = None
        cursor = page.get("next_cursor")
        if not cursor:
            break
        if not isinstance(cursor, str) or cursor in seen:
            raise ValueError("invalid/repeated list cursor")
        seen.add(cursor)
        body["cursor"] = cursor
    rows, errors = [], []
    for cid in ids:
        try:
            config = get(call, cid)
            if config.get("scene") == 2:
                rows.append(public(config))
            elif config.get("scene") != 1:
                raise ValueError("unknown contact-way scene")
        except (RuntimeError, ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as e:
            errors.append({"config_id": cid, "error": str(e)})
    return {"rows": rows, "detail_errors": errors, "listed_count": len(ids), "complete": not errors}


def replace(args, call):
    c = get(call, args.config_id)
    users = list(dict.fromkeys(args.user))
    if any(not uid or any(ch.isspace() for ch in uid) for uid in users):
        raise ValueError("use nonempty employee userids, one per --user")
    if c.get("scene") != 2 or c.get("type") not in (1, 2) or c.get("is_temp") is not False or c.get("party") != []:
        raise ValueError("only ordinary QR configurations without department assignments are supported")
    if c["type"] == 1 and len(users) != 1:
        raise ValueError("single-user configuration requires exactly one employee")
    if not isinstance(c.get("user"), list) or not c.get("qr_code") or type(c.get("skip_verify")) is not bool:
        raise ValueError("incomplete current configuration")
    snapshot = [args.env, args.chat_id, c, users]
    token = hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    result = {"environment": args.env, "before": public(c), "proposed_user": users, "preview_token": token}
    if args.apply is None:
        return {**result, "status": "preview_only"}
    if args.apply != token:
        raise ValueError("preview no longer matches; preview and confirm again")
    if set(c["user"]) == set(users):
        return {**result, "status": "unchanged_no_write"}
    try:
        call("update_contact_way", {"config_id": args.config_id, "user": users}, write=True)
        after = get(call, args.config_id)
    except (RuntimeError, ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as e:
        return {**result, "status": "write_or_readback_unconfirmed", "error": str(e)}
    fields = ("state", "skip_verify", "type", "scene", "remark", "party", "is_temp", "qr_code")
    changed = [key for key in fields if after.get(key) != c.get(key)]
    after_users = after.get("user")
    ok = isinstance(after_users, list) and set(after_users) == set(users) and not changed
    return {**result, "status": "verified" if ok else "verification_mismatch",
            "after": public(after), "unexpected_changes": changed}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--chat-id", required=True)
    p.add_argument("--env", default="test", choices=["test", "prod"])
    sub = p.add_subparsers(dest="action", required=True)
    scan = sub.add_parser("list")
    scan.add_argument("--since", required=True, type=date.fromisoformat)
    scan.add_argument("--through", required=True, type=date.fromisoformat)
    sub.add_parser("get").add_argument("config_id")
    update = sub.add_parser("replace")
    update.add_argument("config_id")
    update.add_argument("--user", required=True, action="append")
    update.add_argument("--apply")
    a = p.parse_args()
    if a.env == "prod":
        p.error("生产运营权限入口尚未接入；当前命令行仅支持测试环境")
    if not re.fullmatch(r"(?:(?:openclaw-weixin|wechat):group:)?[0-9]+@chatroom", a.chat_id):
        p.error("请使用当前项目微信群的群 ID")
    def call(endpoint, body, write=False):
        return request(a, endpoint, body, write)
    try:
        if a.action == "list":
            data = inventory(call, a.since, a.through)
        elif a.action == "get":
            data = public(get(call, a.config_id))
        else:
            data = replace(a, call)
    except (RuntimeError, ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as e:
        print(str(e), file=sys.stderr)
        return 2
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 2 if data.get("complete") is False or data.get("status") in {
        "write_or_readback_unconfirmed", "verification_mismatch"} else 0


if __name__ == "__main__":
    sys.exit(main())
