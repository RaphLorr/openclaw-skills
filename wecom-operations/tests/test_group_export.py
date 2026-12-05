import csv
import os
from pathlib import Path
import runpy
import tempfile
import time
import unittest
from unittest.mock import patch


exporter = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/export_groups.py"))


class GroupExport(unittest.TestCase):
    def test_background_export_and_scoped_collection(self):
        ctx = {"corp":"corp","agent":"42","project":exporter["DEER_PROJECT"]}
        def call(method, path, *, body=None, query=None):
            if path.endswith("/list"):
                self.assertEqual(body["owner_filter"], {"userid_list":["owner"]})
                return {"group_chat_list":[{"chat_id":"group-a"}]}
            if "/groupchat/" in path:
                return {"group_chat": {"name":"Sample","owner":"owner","chat_id":"group-a","create_time":1700000000,
                                       "member_list":[{"type":2,"userid":"external"}]}}
            self.assertEqual(query, {"external_userid":"external"})
            return {"external_contact":{"external_userid":"external","name":"Customer"}, "follow_user":[]}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,OPENCLAW_HOME=tmp):
            job = exporter["production_export"](call, "1@chatroom", "prod", {"owners":["owner"]}, None, context=ctx)
            inputs = {"jobId":job["jobId"]}
            def status(group):
                return exporter["production_status"](call, group, "prod", inputs, None, context=ctx)
            with self.assertRaises(ValueError):
                status("2@chatroom")
            for _ in range(250):
                state = status("1@chatroom")
                if state["status"] not in ("running","starting"):
                    break
                time.sleep(.02)
            self.assertEqual(state["status"], "complete")
            for file, headers in zip(state["files"], (exporter["FIELDS"], exporter["MEMBER_FIELDS"])):
                with open(file,encoding="utf-8-sig",newline="") as f:
                    reader = csv.DictReader(f)
                    self.assertEqual(reader.fieldnames, headers)
                    self.assertEqual(next(reader)["chat_id"], "group-a")
            with self.assertRaises(ValueError):
                exporter["job_root"]("1@chatroom","prod",{**ctx,"project":"other"})
