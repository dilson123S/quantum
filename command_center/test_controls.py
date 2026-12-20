"""Test presentation controls against isolated accounts and a non-trading adapter."""
from contextlib import closing
from pathlib import Path
import tempfile,unittest
from unittest.mock import patch
from command_center import access

class Controls(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        mock=patch.object(access,"STORE",Path(temp.name)/"local.db");mock.start();self.addCleanup(mock.stop)
    def test_readonly(self):
        with self.assertRaises(PermissionError):access.prepare("","flatten")
    def test_operator(self):
        token=access.login(access.issue("operator"))
        with self.assertRaises(PermissionError):access.prepare(token,"shutdown")
        self.assertIn("nonce",access.prepare(token,"block"))
    def test_unique_confirmation(self):
        code=access.issue("owner");token=access.login(code)
        with self.assertRaises(PermissionError):access.login(code)
        ch=access.prepare(token,"flatten")
        with patch.object(access,"route",return_value={"result":"test receipt"}) as adapter:
            with self.assertRaises(PermissionError):access.execute(token,"flatten",ch["nonce"],"")
            self.assertEqual(access.execute(token,"flatten",ch["nonce"],ch["phrase"])["result"],"test receipt")
            with self.assertRaises(PermissionError):access.execute(token,"flatten",ch["nonce"],ch["phrase"])
            self.assertEqual(adapter.call_count,1)
    def test_unknown_account(self):
        token=access.login(access.issue("owner"));ch=access.prepare(token,"flatten")
        with patch.object(access,"account",side_effect=ValueError("test disconnection")):
            with self.assertRaises(ValueError):access.execute(token,"flatten",ch["nonce"],ch["phrase"])
        with closing(access.db()) as c:self.assertIn("unconfirmed",c.execute("select result from audit order by rowid desc limit 1").fetchone()[0])

if __name__=="__main__":unittest.main()
