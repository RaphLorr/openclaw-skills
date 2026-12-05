import json
import runpy
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1]


class ProductionOperations(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "wecom-operations"
        shutil.copytree(SOURCE / "scripts", self.root / "scripts")
        shutil.copy(SOURCE / "operations.json", self.root)
        self.dispatch = runpy.run_path(str(self.root / "scripts/production.py"))["dispatch"]
        api = runpy.run_path(str(SOURCE.parent / "wecom-api/scripts/wecom.py"))
        self.app = {"corpid": "corp", "agentid": "1"}
        project = {"id": "project", "wecom": {"environments": {"prod": self.app}}}
        context = {"contexts": [{"chat_id": "1@chatroom", "project_ids": ["project"]}], "projects": [project]}
        api.update(read_json=lambda *_: context, api_call=self.api_call)
        load = runpy.run_path
        loader = patch.object(runpy, "run_path", side_effect=lambda p: api if Path(p).name == "wecom.py" else load(p))
        loader.start()
        self.addCleanup(loader.stop)
        self.config = dict(config_id="qr", scene=2, type=2, is_temp=False, party=[], user=["A"],
                           state="channel", skip_verify=False, qr_code="same")
        self.writes = []

    def api_call(self, corp, agent, method, endpoint, **options):
        if options["allow_write"]:
            self.writes.append(endpoint)
        if endpoint.endswith("update_contact_way"):
            self.config["user"] = options["payload"]["user"]
        return {"errcode": 0, "contact_way": self.config.copy()}

    def test_existing_preview_and_readback(self):
        request = {"operation": "contact-way.replace", "inputs": {"configId": "qr", "users": ["B"]}}
        preview = self.dispatch("1@chatroom", "start", request)
        approved = dict(request, token=preview["preview_token"])
        self.app["agentid"] = "other"
        with self.assertRaises(ValueError):
            self.dispatch("1@chatroom", "confirm", approved)
        self.app["agentid"] = "1"
        self.assertEqual(self.writes, [])
        result = self.dispatch("1@chatroom", "confirm", approved)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(self.config["user"], ["B"])
        self.assertEqual(len(self.writes), 1)

    def test_multi_member_preview_accepts_omitted_temporary_flag(self):
        self.config.pop("is_temp")
        request = {"operation": "contact-way.replace", "inputs": {"configId": "qr", "users": ["B"]}}
        preview = self.dispatch("1@chatroom", "start", request)
        self.assertEqual(self.writes, [])
        result = self.dispatch("1@chatroom", "confirm", dict(request, token=preview["preview_token"]))
        self.assertEqual(result["status"], "verified")
        for value in (True, None):
            self.config["is_temp"] = value
            with self.assertRaises(ValueError):
                self.dispatch("1@chatroom", "start", request)
        self.config.pop("is_temp")
        self.config["type"] = 1
        with self.assertRaises(ValueError):
            self.dispatch("1@chatroom", "start", request)
        self.assertEqual(len(self.writes), 1)

    def test_add_only_a_skill_handler_and_catalog_entry(self):
        endpoint = "/cgi-bin/example/change"
        catalog_path = self.root / "operations.json"
        catalog = json.loads(catalog_path.read_text())
        catalog["example.change"] = dict(script="example.py", handler="change",
                                         reads=[], writes=["POST " + endpoint])
        catalog_path.write_text(json.dumps(catalog))
        (self.root / "scripts/example.py").write_text(
            'def change(call, group, env, inputs, token):\n'
            '    if inputs.get("early") or token:\n'
            '        call("POST", "/cgi-bin/example/change", body=inputs)\n'
            '        return {"message": "done"}\n'
            '    return {"preview_token": "snapshot"}\n')
        request = {"operation": "example.change", "inputs": {"title": "example"}}
        with self.assertRaises(ValueError):
            self.dispatch("1@chatroom", "start", dict(request, inputs={"early": True}, token="forged"))
        preview = self.dispatch("1@chatroom", "start", request)
        approved = dict(request, token=preview["preview_token"])
        with self.assertRaises(ValueError):
            self.dispatch("1@chatroom", "confirm", dict(approved, inputs={"title": "changed"}))
        self.assertEqual(self.writes, [])
        self.assertEqual(self.dispatch("1@chatroom", "confirm", approved), {"message": "done"})
        self.assertEqual(self.writes, [endpoint])
