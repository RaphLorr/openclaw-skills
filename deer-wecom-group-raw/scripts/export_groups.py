import argparse
import csv
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys

FIELDS = ["owner_userid", "group_name", "external_member_count",
          "internal_member_count", "total_member_count", "chat_id", "created_at", "collected_at"]

BEIJING = timezone(timedelta(hours=8))

def collect(call, owners):
    groups, rows, issues = {}, [], []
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
            group = call("get", {"chat_id": gid, "need_name": 0})["group_chat"]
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
                continue
            rows.append([owner, name, types.count(2), types.count(1), len(types), *identity])
        except (RuntimeError, ValueError, KeyError, TypeError) as e:
            issues.append({"stage": "get", "chat_id": gid, "error": str(e) or "invalid response"})
    return rows, issues, len(groups)

def main():
    parser = argparse.ArgumentParser(description="Export visible DEER WeCom customer groups (read-only)")
    parser.add_argument("--chat-id", required=True, help="Actual authorized conversation ID")
    parser.add_argument("--env", required=True)
    parser.add_argument("--owner", action="append", default=[])
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    helper = Path(os.environ.get("OPENCLAW_HOME", "~/.openclaw")).expanduser() / "workspace/skills/wecom-api/scripts/wecom.py"
    if not helper.is_file():
        parser.error("Installed wecom-api helper not found")
    args.output.mkdir(parents=True, mode=0o700, exist_ok=False)
    calls = {"list": 0, "get": 0}

    def call(endpoint, body):
        calls[endpoint] += 1
        cmd = [sys.executable, str(helper), "call", "POST",
               "/cgi-bin/externalcontact/groupchat/" + endpoint,
               "--chat-id", args.chat_id, "--env", args.env,
               "--json-body", json.dumps(body)]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            data, _ = json.JSONDecoder().raw_decode(proc.stdout.lstrip())
            if not isinstance(data, dict):
                raise ValueError()
        except (OSError, subprocess.TimeoutExpired, ValueError) as e:
            raise RuntimeError(f"wecom.py: {type(e).__name__}") from None
        if data.get("errcode") != 0:
            code = data.get("errcode")
            raise RuntimeError(f"wecom errcode={code}" if type(code) is int else "missing wecom errcode")
        if proc.returncode:
            raise RuntimeError(f"wecom.py exit={proc.returncode}")
        return data

    owners = list(dict.fromkeys(args.owner))
    rows, issues, scanned = collect(call, owners)
    with (args.output / "groups.csv").open("x", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(FIELDS)
        writer.writerows(rows)
    summary = {"environment_requested": args.env, "scope": "application-visible customer groups",
               "owner_filter_count": len(owners), "complete": not issues, "groups_listed": scanned,
               "rows": len(rows), "calls": calls, "issues": issues}
    (args.output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"rows={len(rows)} issues={len(issues)} calls={sum(calls.values())}")
    return 2 if issues else 0

if __name__ == "__main__":
    sys.exit(main())
