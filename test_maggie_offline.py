import http.server
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from urllib import request
from unittest import mock

import maggie_offline as maggie
from maggie_core.memory import MemoryStore
from maggie_core.model_engine import HostedUnavailable, ModelEngine
from maggie_core.plugins import PluginManager
from maggie_core.book_studio import (
    create_book,
    publish_book,
    validate_book,
    valid_isbn13,
)
from maggie_core.bridge import BridgeKeys


class MaggieOfflineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.paths = (
            mock.patch.object(maggie, "KNOW", root / "knowledge"),
            mock.patch.object(maggie, "DATA", root / "local-data"),
            mock.patch.object(maggie, "OUT", root / "outputs"),
            mock.patch.object(maggie, "DB", root / "local-data" / "maggie.sqlite3"),
        )
        for patcher in self.paths:
            patcher.start()
        maggie.ensure()

    def tearDown(self):
        for patcher in reversed(self.paths):
            patcher.stop()
        self.temp.cleanup()

    def test_remember_persists_in_database_and_local_search(self):
        maggie.remember("Aster prefers accessible typography.")
        results = maggie.search("accessible typography")
        self.assertTrue(any(name == "saved memory" for name, _, _ in results))
        with sqlite3.connect(maggie.DB) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM memories").fetchone()[0], 1)

    def test_chat_uses_local_backend_and_persists_both_messages(self):
        with mock.patch.object(
            maggie,
            "local_api",
            side_effect=[
                {"models": [{"name": maggie.LOCAL_MODEL}]},
                {"message": {"content": "Hello from local mode."}},
            ],
        ):
            with mock.patch.object(maggie, "active_provider", "local"):
                answer = maggie.chat("Say hello", "test-session")
        self.assertEqual(answer, "Hello from local mode.")
        with sqlite3.connect(maggie.DB) as connection:
            roles = connection.execute(
                "SELECT role FROM messages WHERE session = ? ORDER BY id",
                ("test-session",),
            ).fetchall()
        self.assertEqual(roles, [("user",), ("assistant",)])

    def test_generated_website_is_responsive_and_escapes_content(self):
        page = maggie.website("<script>title</script>", "<script>alert(1)</script>")
        content = page.read_text(encoding="utf-8")
        self.assertIn('name="viewport"', content)
        self.assertIn("&lt;script&gt;title&lt;/script&gt;", content)
        self.assertNotIn("<script>alert(1)</script>", content)

    def test_hosted_endpoint_requires_https_outside_localhost(self):
        self.assertEqual(
            maggie.validate_api_url("https://provider.example/v1/chat/completions"),
            "https://provider.example/v1/chat/completions",
        )
        with self.assertRaises(ValueError):
            maggie.validate_api_url("http://provider.example/v1/chat/completions")

    def test_api_keys_are_stored_hashed_and_can_be_revoked(self):
        key_id, key = maggie.create_api_key("test client")
        self.assertTrue(maggie.valid_api_key(key))
        with sqlite3.connect(maggie.DB) as connection:
            stored_hash = connection.execute(
                "SELECT key_hash FROM api_keys WHERE id = ?", (key_id,)
            ).fetchone()[0]
        self.assertNotEqual(stored_hash, key)
        maggie.revoke_api_key(key_id)
        self.assertFalse(maggie.valid_api_key(key))

    def test_own_api_returns_openai_compatible_response(self):
        payload = {"messages": [{"role": "user", "content": "Hello"}]}
        with mock.patch.object(maggie, "generate", return_value="Hi"):
            result = maggie.api_completion(payload)
        self.assertEqual(result["object"], "chat.completion")
        self.assertEqual(result["choices"][0]["message"]["content"], "Hi")

    def test_api_endpoint_requires_maggie_key_and_serves_completion(self):
        _, key = maggie.create_api_key("integration")
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), maggie.MaggieHandler)
        server.lan_enabled = False
        server.password = ""
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
            body = json.dumps(
                {"messages": [{"role": "user", "content": "Hello"}]}
            ).encode()
            req = request.Request(
                url,
                data=body,
                headers={
                    "Authorization": "Bearer " + key,
                    "Content-Type": "application/json",
                },
            )
            with mock.patch.object(maggie, "generate", return_value="Hi"):
                with request.urlopen(req, timeout=5) as response:
                    result = json.load(response)
            self.assertEqual(result["choices"][0]["message"]["content"], "Hi")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_recovery_server_keeps_provider_and_local_files_controls_available(self):
        previous_recovery_mode = maggie.recovery_mode
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), maggie.MaggieHandler)
        server.lan_enabled = False
        server.password = ""
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            with request.urlopen(base + "/api/status", timeout=5) as response:
                status = json.load(response)
            self.assertEqual(status["active_provider"], "local")
            self.assertIn("local", [item["id"] for item in status["providers"]])

            body = json.dumps({"enabled": True}).encode()
            req = request.Request(
                base + "/api/recovery",
                data=body,
                headers={"Content-Type": "application/json"},
            )
            with request.urlopen(req, timeout=5) as response:
                recovery = json.load(response)
            self.assertTrue(recovery["recovery_mode"])

            with request.urlopen(base + "/api/files", timeout=5) as response:
                self.assertIn("files", json.load(response))
        finally:
            maggie.recovery_mode = previous_recovery_mode
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_hosted_network_failure_falls_back_to_local_model(self):
        engine = ModelEngine("remote-model", "https://provider.example/chat", "")
        local_engine = ModelEngine("qwen2.5:1.5b", "", "")
        with mock.patch.object(engine, "hosted", side_effect=HostedUnavailable("offline")):
            answer = engine.complete(
                [{"role": "user", "content": "hello"}],
                online=True,
                fallback_engine=local_engine,
                local_api=mock.Mock(
                    side_effect=[
                        {"models": [{"name": "qwen2.5:1.5b"}]},
                        {"message": {"content": "local answer"}},
                    ]
                ),
            )
        self.assertIn("answered locally", answer)
        self.assertIn("local answer", answer)

    def test_plugin_capabilities_are_denied_until_approved_and_remain_persistent(self):
        manager = PluginManager(maggie.DB)
        manager.ensure()
        self.assertFalse(manager.allowed("cloud_model", "network.ai"))
        manager.set_permission("cloud_model", "network.ai", True)
        self.assertTrue(manager.allowed("cloud_model", "network.ai"))
        self.assertTrue(PluginManager(maggie.DB).allowed("cloud_model", "network.ai"))

    def test_selected_memory_export_is_portable_and_deduplicated(self):
        memory_id = maggie.memory_store().remember("offline-first notes")
        payload = maggie.memory_store().export_memories([memory_id])
        target = MemoryStore(
            Path(maggie.DB).parent / "portable.sqlite3",
            Path(maggie.KNOW).parent / "portable-knowledge",
            Path(maggie.DATA).parent / "portable-data",
        )
        target.ensure([])
        self.assertEqual(target.import_memories(payload), 1)
        self.assertEqual(target.import_memories(payload), 0)

    def test_recovery_chat_keeps_history_without_calling_model(self):
        with mock.patch.object(maggie, "recovery_mode", True):
            with mock.patch.object(maggie, "generate") as generate:
                answer = maggie.chat("No model needed", "recovery-test")
        self.assertIn("recovery mode", answer)
        generate.assert_not_called()

    def test_book_studio_validates_isbn_and_exports_safe_html_and_onix(self):
        self.assertTrue(valid_isbn13("978-0-306-40615-7"))
        self.assertFalse(valid_isbn13("978-0-306-40615-8"))
        book = create_book(
            maggie.OUT,
            "Standards test",
            "A. Writer",
            "eng",
            "9780306406157",
        )
        self.assertEqual(validate_book(maggie.OUT, book.name), [])
        html_path = publish_book(maggie.OUT, book.name, "html")
        self.assertIn("viewport", html_path.read_text(encoding="utf-8"))
        onix_path = publish_book(maggie.OUT, book.name, "onix")
        self.assertIn(b'ONIXMessage', onix_path.read_bytes())

    def test_bridge_keys_are_scoped_revocable_and_audited(self):
        manager = BridgeKeys(maggie.DB)
        key_id, key = manager.create("ChatGPT research", ["status", "search"])
        self.assertEqual(manager.authenticate(key)["scopes"], {"status", "search"})
        self.assertIsNone(manager.authenticate(key + "wrong"))
        with self.assertRaises(ValueError):
            manager.create("too broad", ["shell.execute"])
        manager.log(key_id, "search")
        with sqlite3.connect(maggie.DB) as connection:
            row = connection.execute(
                "SELECT operation FROM bridge_activity WHERE key_id = ?", (key_id,)
            ).fetchone()
        self.assertEqual(row, ("search",))
        manager.revoke(key_id)
        self.assertIsNone(manager.authenticate(key))

    def test_bridge_status_and_local_search_require_separate_scoped_key(self):
        previous_recovery_mode = maggie.recovery_mode
        key_id, key = BridgeKeys(maggie.DB).create("bridge test", ["status", "search"])
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), maggie.MaggieHandler)
        server.lan_enabled = False
        server.password = ""
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            headers = {"Authorization": "Bearer " + key}
            status_req = request.Request(base + "/bridge/v1/status", headers=headers)
            with request.urlopen(status_req, timeout=5) as response:
                self.assertEqual(json.load(response)["service"], "Maggie Hybrid")
            body = json.dumps({"query": "local files", "limit": 2}).encode()
            search_req = request.Request(
                base + "/bridge/v1/search",
                data=body,
                headers={**headers, "Content-Type": "application/json"},
            )
            with request.urlopen(search_req, timeout=5) as response:
                self.assertIn("results", json.load(response))
            spec_req = request.Request(base + "/bridge/openapi.json")
            with request.urlopen(spec_req, timeout=5) as response:
                self.assertEqual(json.load(response)["openapi"], "3.1.0")
            BridgeKeys(maggie.DB).revoke(key_id)
        finally:
            maggie.recovery_mode = previous_recovery_mode
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
