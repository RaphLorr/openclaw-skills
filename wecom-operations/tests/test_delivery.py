import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile


spec = importlib.util.spec_from_file_location("delivery", Path(__file__).resolve().parents[1] / "scripts/contact_delivery.py")
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)


class DeliveryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.dict(os.environ, OPENCLAW_HOME=tmp.name))
        self.inputs = {"environment":"prod","requestId":"123","departments":[2],"state":"abc"}
        self.ctx = {"corp":"corp","agent":"app","project":"project","label":"DigiBridge"}
        self.count = 0
        self.sent = []
        self.image = b"original image bytes"
        self.enterContext(patch.object(d,"download", return_value=(self.image,"png")))
        self.enterContext(patch.object(d,"send_zip", side_effect=self.send))

    def call(self, method, path, **opts):
        if path.endswith("/department/get"):
            return {"department":{"id":2,"name":"DigiBridge"}}
        if path.endswith("/add_contact_way"):
            self.count += 1
            self.config = dict(opts["body"], config_id="cfg",qr_code="https://p.qpic.cn/sample")
            return {"config_id":"cfg"}
        if path.endswith("/get_contact_way"):
            return {"contact_way":self.config}
        self.fail(path)

    def send(self, group, file):
        with zipfile.ZipFile(file) as zip_file:
            self.assertEqual(set(zip_file.namelist()), {"联系我_DigiBridge_生产_abc.png","二维码信息.txt"})
            self.assertEqual(zip_file.read("联系我_DigiBridge_生产_abc.png"), self.image)
            text = zip_file.read("二维码信息.txt").decode()
            self.assertIn("配置编号（config_id）：cfg", text)
            self.assertIn("接待部门：DigiBridge", text)
            self.assertNotIn(group, text)
            self.assertNotIn("补发", text)
            self.sent.append(group)

    def test_preview_create_find_resend(self):
        def create(token=None):
            return d.create(self.call,"1@chatroom","prod",self.inputs,token,context=self.ctx)
        pending = create()
        self.assertEqual(self.count, 0)
        with self.assertRaises(ValueError):
            create("wrong")
        with patch.object(d,"send_zip",side_effect=TimeoutError):
            self.assertIn("尚未确认", create(pending["preview_token"])["message"])
        self.assertEqual(create(pending["preview_token"])["configId"],"cfg")
        self.assertEqual(self.count, 1)
        def find(group, env):
            return d.find(self.call,group,env,dict(environment=env,state="abc"),None,context=self.ctx)["records"]
        self.assertEqual(find("1@chatroom","prod")[0]["configId"],"cfg")
        self.assertEqual(find("2@chatroom","prod"),[])
        self.assertEqual(find("1@chatroom","test"),[])
        args = dict(environment="prod", configId="cfg")
        with self.assertRaises(ValueError):
            d.resend(self.call,"2@chatroom","prod",args,None,context=self.ctx)
        d.resend(self.call,"1@chatroom","prod",args,None,context=self.ctx)
        self.assertEqual(self.sent, ["1@chatroom"])
        self.assertEqual(self.count, 1)

    def test_explicit_environment_required(self):
        for env in [None, "test"]:
            with self.assertRaises(ValueError):
                d.create(self.call,"1@chatroom","prod",dict(self.inputs,environment=env),None,context=self.ctx)
        self.assertEqual(self.count,0)

    def test_explicit_test_request_can_create_without_confirmation(self):
        inputs = dict(self.inputs, environment="test")
        with patch.object(d, "send_zip") as send:
            result = d.create(self.call,"1@chatroom","test",inputs,None,context=self.ctx)
        self.assertEqual(result["configId"],"cfg")
        self.assertEqual(self.count,1)
        send.assert_called_once()
