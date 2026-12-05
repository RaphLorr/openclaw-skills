import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location("wecom", Path(__file__).parents[1] / "scripts/wecom.py")
wecom = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wecom)


class ContactWayAccess(unittest.TestCase):
    def test_production_and_alias_use_the_operator_entry_point(self):
        app = {"corpid": "sample", "agentid": "1"}
        project = {"id": "a", "wecom": {"environments": {"prod": app, "alias": app}}}
        with patch.object(wecom, "read_json"), patch.object(wecom, "find_project", return_value=(project, "bound")), patch.object(wecom, "api_call") as upstream:
            for env in ["prod", "alias"]:
                for action in ["list", "get", "update"]:
                    args = SimpleNamespace(project=None, chat_id="1@chatroom", unbound=False,
                                           env=env, path=f"/cgi-bin/externalcontact/{action}_contact_way")
                    with self.subTest(env=env, action=action), self.assertRaisesRegex(wecom.WecomError, "企微运营工具"):
                        wecom.cmd_call(args)
            upstream.assert_not_called()
