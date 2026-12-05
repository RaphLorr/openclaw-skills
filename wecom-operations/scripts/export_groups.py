import argparse
import csv
import hashlib
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from uuid import uuid4
import runpy

DEER_PROJECT = "chanel-fsn-wecom-clienteling"

FIELDS = ["owner_userid", "group_name", "external_member_count",
          "internal_member_count", "total_member_count", "chat_id", "created_at", "collected_at"]
MEMBER_FIELDS = ["chat_id", "external_user_id", "wechat_nickname", "follow_userids",
                 "lookup_status", "fa_userids", "fa_names", "collected_at"]

BEIJING = timezone(timedelta(hours=8))

def collect(call, owners):
    groups, rows, external_members, issues = {}, [], [], []
    complete = True
    for start in range(0, max(1, len(owners)), 100):
        cursor, seen = "", set()
        while True:
            body = {"limit": 1000, "status_filter": 0}
            if owners:
                body["owner_filter"] = {"userid_list": owners[start:start+100]}
            if cursor:
                body["cursor"] = cursor
            try:
                result = call("list", body)
                page = result["group_chat_list"]
                if not isinstance(page, list):
                    raise ValueError()
                for group in page:
                    gid = group["chat_id"]
                    if not isinstance(gid, str) or not gid:
                        raise ValueError()
                    groups[gid] = None
                cursor = result.get("next_cursor") or ""
                if not isinstance(cursor, str) or cursor in seen:
                    raise ValueError()
            except (RuntimeError, ValueError, KeyError, TypeError) as e:
                issues.append({"stage": "list", "error": str(e) or "invalid response"})
                complete = False
                break
            if not cursor:
                break
            seen.add(cursor)
        if not complete:
            break

    for gid in groups:
        try:
            group = call("get", {"chat_id": gid, "need_name": 1})["group_chat"]
            owner, name, members = group["owner"], group["name"], group["member_list"]
            if not isinstance(owner, str) or not owner or not isinstance(name, str) or not isinstance(members, list):
                raise ValueError()
            if group.get("chat_id", gid) != gid:
                raise ValueError("detail chat_id does not match requested group")
            collected_at = datetime.now(BEIJING).isoformat(timespec="seconds")
            created_at = ""
            timestamp = group.get("create_time")
            try:
                if type(timestamp) is not int or timestamp <= 0:
                    raise ValueError()
                created_at = datetime.fromtimestamp(timestamp, BEIJING).isoformat(timespec="seconds")
            except (ValueError, OverflowError, OSError):
                issues.append({"stage": "create_time", "chat_id": gid, "error": "missing or invalid creation time"})
            identity = [gid, created_at, collected_at]
            types = [m.get("type") if isinstance(m, dict) else None for m in members]
            if any(type(t) is not int or t not in (1, 2) for t in types):
                rows.append([owner, name, "", "", len(types), *identity])
                issues.append({"stage": "classification", "chat_id": gid, "error": "unknown member type"})
            else:
                rows.append([owner, name, types.count(2), types.count(1), len(types), *identity])
            seen_members = set()
            for member, kind in zip(members, types):
                if type(kind) is not int or kind != 2:
                    continue
                external_user_id = member.get("userid")
                if not isinstance(external_user_id, str) or not external_user_id.strip():
                    issues.append({"stage": "member_id", "chat_id": gid, "error": "missing external member userid"})
                    continue
                if external_user_id in seen_members:
                    issues.append({"stage": "member_id", "chat_id": gid, "error": "duplicate external member userid"})
                    continue
                seen_members.add(external_user_id)
                member_name = member.get("name")
                external_members.append((gid, external_user_id, member_name if isinstance(member_name, str) else "",
                                         collected_at))
        except (RuntimeError, ValueError, KeyError, TypeError) as e:
            issues.append({"stage": "get", "chat_id": gid, "error": str(e) or "invalid response"})
    return rows, external_members, issues, len(groups)


def contact_details(call, external_user_id):
    """Return the nickname and all follow users visible to this application."""
    params = {"external_userid": external_user_id}
    followers = {}
    name = ""
    seen_cursors = set()
    pages = 0
    while True:
        try:
            result = call(params)
            contact = result["external_contact"]
            if contact["external_userid"] != external_user_id:
                raise ValueError("contact identity does not match requested ID")
            if not name and isinstance(contact.get("name"), str):
                name = contact["name"]
            follow_users = result.get("follow_user", [])
            if not isinstance(follow_users, list):
                raise ValueError("invalid follow_user list")
            for row in follow_users:
                if not isinstance(row, dict) or not isinstance(row.get("userid"), str) or not row["userid"].strip():
                    raise ValueError("missing follow user userid")
                followers[row["userid"]] = None
            pages += 1
            cursor = result.get("next_cursor") or ""
            if not isinstance(cursor, str) or cursor in seen_cursors:
                raise ValueError("invalid or repeated next_cursor")
            if not cursor:
                return name, tuple(followers), "ok", ""
            seen_cursors.add(cursor)
            params = {"external_userid": external_user_id, "cursor": cursor}
        except (RuntimeError, ValueError, KeyError, TypeError) as exc:
            return name, tuple(followers), "partial" if pages else "unavailable", str(exc) or "invalid response"


def employee_index(path):
    index = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not {"wecom_userid", "employee_name", "role"} <= set(reader.fieldnames or ()):
            raise ValueError("employees.csv requires wecom_userid, employee_name and role")
        for row in reader:
            uid = (row["wecom_userid"] or "").strip()
            if uid:
                identity = ((row["role"] or "").strip().upper(), (row["employee_name"] or "").strip())
                if uid in index and index[uid] != identity:
                    index[uid] = None
                elif uid not in index:
                    index[uid] = identity
    return index


def member_rows(members, call, employees=None):
    cached, rows, issues = {}, [], []
    for chat_id, external_user_id, group_name, collected_at in members:
        if external_user_id not in cached:
            cached[external_user_id] = contact_details(call, external_user_id)
        nickname, followers, status, error = cached[external_user_id]
        if error:
            issues.append({"stage": "contact", "chat_id": chat_id, "status": status, "error": error})
        fas = [] if employees is None else [
            (uid, employees[uid][1]) for uid in followers if employees.get(uid) and employees[uid][0] == "FA"
        ]
        rows.append([chat_id, external_user_id, nickname or group_name, " | ".join(followers), status,
                     " | ".join(uid for uid, _ in fas), " | ".join(name or uid for uid, name in fas), collected_at])
    return rows, issues, len(cached)

def main():
    parser = argparse.ArgumentParser(description="Export visible DEER WeCom customer groups (read-only)")
    parser.add_argument("--chat-id", required=True, help="Actual authorized conversation ID")
    parser.add_argument("--env", choices=["test"], required=True, help="生产导出请在项目群通过企微运营工具执行")
    parser.add_argument("--owner", action="append", default=[])
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--employees-csv", type=Path, help="Optional DEER employee CSV for FA role and name matching")
    args = parser.parse_args()
    helper = Path(os.environ.get("OPENCLAW_HOME", "~/.openclaw")).expanduser() / "workspace/skills/wecom-api/scripts/wecom.py"
    if not helper.is_file():
        parser.error("Installed wecom-api helper not found")
    api = runpy.run_path(str(helper))
    project, _ = api["find_project"](api["read_json"](api["CONTEXT_MAP"], "群项目绑定"), chat_id=args.chat_id)
    if project["id"] != DEER_PROJECT or not re.fullmatch(r"(?:(?:wechat|openclaw-weixin):group:)?\d+@chatroom", args.chat_id):
        parser.error("仅适用于正式绑定的 DEER 微信群")
    _, corp, agent, _, _ = api["resolve_env"](project, "test")
    prod = project["wecom"]["environments"].get("prod") or {}
    if (corp, agent) == (str(prod.get("corpid", "")).strip(), str(prod.get("agentid", "")).strip()):
        parser.error("测试配置指向生产应用，已停止")
    try:
        employees = employee_index(args.employees_csv) if args.employees_csv else None
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    args.output.mkdir(parents=True, mode=0o700, exist_ok=False)
    calls = {"list": 0, "get": 0, "contact": 0}

    def request(counter, method, path, options):
        calls[counter] += 1
        cmd = [sys.executable, str(helper), "call", method, path,
               "--chat-id", args.chat_id, "--env", args.env, *options]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if proc.returncode:
                code = re.search(r"errcode=(-?\d+)", proc.stderr)
                raise RuntimeError(f"wecom errcode={code[1]}" if code else f"wecom.py exit={proc.returncode}")
            data, _ = json.JSONDecoder().raw_decode(proc.stdout.lstrip())
            if not isinstance(data, dict):
                raise ValueError()
        except (OSError, subprocess.TimeoutExpired, ValueError) as e:
            raise RuntimeError(f"wecom.py: {type(e).__name__}") from None
        if data.get("errcode") != 0:
            code = data.get("errcode")
            raise RuntimeError(f"wecom errcode={code}" if type(code) is int else "missing wecom errcode")
        return data

    def call(endpoint, body):
        return request(endpoint, "POST", "/cgi-bin/externalcontact/groupchat/" + endpoint,
                       ["--json-body", json.dumps(body)])

    def lookup_contact(params):
        options = [option for key, value in params.items() for option in ("--param", f"{key}={value}")]
        return request("contact", "GET", "/cgi-bin/externalcontact/get", options)

    summary = export(call, lookup_contact, list(dict.fromkeys(args.owner)), employees, args.output, args.env, calls)
    print(f"groups={summary['rows']} external_members={summary['external_member_rows']} issues={len(summary['issues'])} calls={sum(calls.values())}")
    return 0 if summary["complete"] else 2


def export(call, lookup_contact, owners, employees, output, env, calls):
    rows, members, group_issues, scanned = collect(call, owners)
    details, contact_issues, contacts_queried = member_rows(members, lookup_contact, employees)
    issues = [*group_issues, *contact_issues]
    for name, fields, data in (("groups.csv", FIELDS, rows), ("group_external_members.csv", MEMBER_FIELDS, details)):
        with (output / name).open("x", encoding="utf-8-sig", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(fields)
            writer.writerows(data)
    summary = {"environment_requested": env, "scope": "application-visible customer groups",
               "owner_filter_count": len(owners), "complete": not issues, "groups_listed": scanned,
               "rows": len(rows), "external_member_rows": len(details), "unique_contacts_queried": contacts_queried,
               "group_export_complete": not group_issues, "contact_lookup_complete": not contact_issues,
               "fa_matching_enabled": employees is not None, "calls": calls, "issues": issues}
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def job_root(group, env, context):
    if context["project"] != DEER_PROJECT or env != "prod":
        raise ValueError("请在 DEER 项目群使用")
    scope = json.dumps([group, context["project"], env, context["corp"], context["agent"]])
    return Path(os.environ.get("OPENCLAW_HOME") or Path.home() / ".openclaw") / "media/outbound/group-exports" / hashlib.sha256(scope.encode()).hexdigest()


def record(directory, **state):
    tmp = directory / "status.tmp"
    tmp.write_text(json.dumps(state), encoding="utf-8")
    tmp.replace(directory / "status.json")


def production_export(call, group, env, inputs, token, *, context):
    root = job_root(group, env, context)
    owners = inputs.get("owners", [])
    if not isinstance(owners, list) or not all(isinstance(u, str) and u.strip() for u in owners):
        raise ValueError("owners 须为群主 userid 列表")
    employees = None
    if inputs.get("matchFA") is True:
        home = Path(os.environ.get("OPENCLAW_HOME") or Path.home() / ".openclaw")
        employees = employee_index(home / "data/wecom-operations/group-exports" / root.name / "employees.csv")
    directory = root / uuid4().hex
    directory.mkdir(parents=True, mode=0o700)
    # The gateway worker has a 120-second deadline. Only the authorized read
    # callbacks and fixed export directory are inherited by this batch job.
    pid = os.fork()
    if pid:
        return {"jobId": directory.name, "status": "started"}
    try:
        os.setsid()
        with open(os.devnull, "r+b") as sink:
            for fd in (0, 1, 2):
                os.dup2(sink.fileno(), fd)
        os.closerange(3, os.sysconf("SC_OPEN_MAX"))
        record(directory, status="running", pid=os.getpid())
        counts = {"list": 0, "get": 0, "contact": 0}
        def groups(action, body):
            counts[action] += 1
            return call("POST", "/cgi-bin/externalcontact/groupchat/" + action, body=body)
        def contacts(params):
            counts["contact"] += 1
            return call("GET", "/cgi-bin/externalcontact/get", query=params)
        summary = export(groups, contacts, list(dict.fromkeys(owners)), employees, directory, env, counts)
        record(directory, status="complete" if summary["complete"] else "partial",
               groups=summary["rows"], members=summary["external_member_rows"], issues=len(summary["issues"]))
    except BaseException:
        record(directory, status="failed")
    finally:
        os._exit(0)


def production_status(call, group, env, inputs, token, *, context):
    job = inputs["jobId"]
    if not isinstance(job, str) or not re.fullmatch("[0-9a-f]{32}", job):
        raise ValueError("无效的导出任务编号")
    directory = job_root(group, env, context) / job
    if not directory.is_dir():
        raise ValueError("当前群没有这个任务")
    statefile = directory / "status.json"
    state = json.loads(statefile.read_text()) if statefile.exists() else {"status":"starting"}
    pid = state.pop("pid", None)
    if pid and not Path(f"/proc/{pid}").exists() and sys.platform.startswith("linux"):
        state = json.loads(statefile.read_text())
        if state.pop("pid", None):
            state = {"status":"interrupted"}
    if state["status"] in ("complete", "partial"):
        state["files"] = [str(directory / f) for f in ("groups.csv", "group_external_members.csv", "summary.json")]
    return state

if __name__ == "__main__":
    sys.exit(main())
