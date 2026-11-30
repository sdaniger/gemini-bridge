import json, os, pathlib, tempfile, unittest

from mcp.server.mcpserver.exceptions import ToolError
from starlette.testclient import TestClient

ROOTS = {"1": tempfile.mkdtemp(), "2": tempfile.mkdtemp()}
os.environ["SLOTS"] = str(pathlib.Path(tempfile.mkdtemp()) / "slots.json")
pathlib.Path(os.environ["SLOTS"]).write_text(json.dumps(ROOTS))
import server  # noqa: E402

R1 = pathlib.Path(ROOTS["1"]).resolve()


class T(unittest.TestCase):
    def test_safe_rejects_escape(self):
        self.assertEqual(server.safe("x/y.py"), R1 / "x/y.py")
        for bad in ["../evil", "/etc/passwd", ".git/config", "a/../../b"]:
            with self.assertRaises(ToolError):
                server.safe(bad)

    def test_edit_requires_unique_match(self):
        server.write_file("a.txt", "foo\nfoo\nbar\n")
        with self.assertRaises(ToolError):
            server.edit_file("a.txt", "foo", "x")
        server.edit_file("a.txt", "bar", "baz")
        self.assertEqual((R1 / "a.txt").read_text(), "foo\nfoo\nbaz\n")

    def test_each_tab_url_uses_its_own_folder(self):
        for slot, d in ROOTS.items():
            (pathlib.Path(d) / f"only{slot}.txt").write_text("")
        tok = server.token()
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_files", "arguments": {}}}
        headers = {"accept": "application/json, text/event-stream"}
        with TestClient(server.asgi()) as c:
            # 同じ接続でタブ 2 → タブ 1（従来 URL）→ 未設定タブ 9 の順に呼び、前の値が残らないことも確かめる
            two = c.post(f"/{tok}/2/mcp", json=call, headers=headers).text
            one = c.post(f"/{tok}/mcp", json=call, headers=headers).text
            nine = c.post(f"/{tok}/9/mcp", json=call, headers=headers).text
        self.assertIn("only2.txt", two)
        self.assertNotIn("only1.txt", two)
        self.assertIn("only1.txt", one)
        self.assertNotIn("only2.txt", one)
        self.assertIn("タブ 9", nine)


if __name__ == "__main__":
    unittest.main()
