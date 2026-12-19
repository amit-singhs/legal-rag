import unittest
from unittest.mock import patch
from legal_rag.core import answer

class FakeRetriever:
    def search(self,question):
        return [{"id":"a","title":"Test Act","heading":"Example","matched_passage":"Exact evidence",
                 "text":"Exact original provision text"}]

class AnswerTests(unittest.TestCase):
    @patch("legal_rag.core.mimoe_chat",return_value='{"status":"match","ids":["a"],"message":"Relevant"}')
    def test_exact_text(self,model):
        result=answer(FakeRetriever(),"question")
        self.assertEqual(result["provisions"][0]["text"],"Exact original provision text")
    @patch("legal_rag.core.mimoe_chat",return_value='{"status":"match","ids":["invented"],"message":"Example"}')
    def test_invented_id(self,model):
        self.assertEqual(answer(FakeRetriever(),"question")["status"],"unavailable")
    @patch("legal_rag.core.mimoe_chat",return_value='{"status":"no_match","ids":[],"message":"other"}')
    def test_no_match(self,model):
        self.assertEqual(answer(FakeRetriever(),"question")["provisions"],[])

class MeshTests(unittest.TestCase):
    @patch("legal_rag.mesh.discover",return_value=[{"id":"peer-a","url":"http://192.168.1.42:8083/mimik-ai/openai/v1","name":"Workstation","local":False}])
    def test_select_discovered_peer(self,discovery):
        from legal_rag.mesh import resolve
        self.assertEqual(resolve("peer-a")["url"],"http://192.168.1.42:8083/mimik-ai/openai/v1")
        with self.assertRaises(ValueError):
            resolve("unknown")

class InferenceRequestTests(unittest.TestCase):
    @patch("legal_rag.core.httpx.Client")
    def test_mimoe_top_level_thinking_flag(self,client):
        from legal_rag.core import mimoe_chat
        http=client.return_value.__enter__.return_value
        http.post.return_value.json.return_value={"choices":[{"message":{"content":"READY"}}]}
        self.assertEqual(mimoe_chat([{"role":"user","content":"test"}]),"READY")
        body=http.post.call_args.kwargs["json"]
        self.assertIs(body["enable_thinking"],False)
        self.assertNotIn("chat_template_kwargs",body)


class MCPHostTests(unittest.IsolatedAsyncioTestCase):
    async def test_studio_bare_host_and_standard_host(self):
        from legal_rag.tools import lan_transport_security
        from mcp.server.transport_security import TransportSecurityMiddleware
        from starlette.requests import Request

        middleware = TransportSecurityMiddleware(lan_transport_security("192.168.1.5", 8766))
        for host in ("192.168.1.5", "192.168.1.5:8766", "localhost:8766", "untrusted.example"):
            request = Request({"type": "http", "method": "POST", "path": "/mcp",
                               "headers": [(b"host", host.encode()),
                                           (b"content-type", b"application/json")]})
            response = await middleware.validate_request(request, is_post=True)
            if host == "untrusted.example":
                self.assertEqual(response.status_code, 421)
            else:
                self.assertIsNone(response)


class CorpusCatalogTests(unittest.TestCase):
    def test_inventory_and_missing_named_provision(self):
        import json
        import sqlite3
        import tempfile
        from pathlib import Path
        from legal_rag.catalog import Catalog
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "text.sqlite3"
            def record(source, label):
                return json.dumps(dict(source=source,title=source,source_url="https://example.invalid",
                    sha256=source,kind="section",label=label,id=source+label,text="Original text",
                    hierarchy=["Section "+label]))
            with sqlite3.connect(path) as conn:
                conn.execute("CREATE TABLE provisions(id TEXT PRIMARY KEY,data TEXT)")
                conn.execute("INSERT INTO provisions VALUES(?,?)",("one",record("Example Act, 2000.pdf","1")))
            catalog=Catalog(path)
            self.assertEqual(len(catalog.documents()),1)
            self.assertEqual(catalog.lookup("Example Act, 2000","1")["provisions"][0]["text"],"Original text")
            for document,section in (("Unknown Act, 1999","1"),("Example Act, 2000","900")):
                result=catalog.lookup(document,section)
                self.assertEqual(result["status"],"not_in_corpus")
                self.assertTrue(result["terminal"])
                self.assertEqual(result["provisions"],[])
            class ExactOnly:
                def __init__(self):
                    self.catalog=catalog
                def search(self,question):
                    raise AssertionError("Named absent statute should not reach hybrid search")
            self.assertEqual(answer(ExactOnly(),"Section 1 of Unknown Act, 1999")["status"],"not_in_corpus")
            with sqlite3.connect(path) as conn:
                conn.execute("INSERT INTO provisions VALUES(?,?)",("two",record("Example Rules, 2001.pdf","2")))
            self.assertEqual(len(catalog.documents()),2)
