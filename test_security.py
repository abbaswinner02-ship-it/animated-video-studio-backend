import asyncio
import unittest

from backend.security import BearerTokenMiddleware


class DummyApp:
    async def __call__(self, scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


class BearerMiddlewareTests(unittest.TestCase):
    def invoke(self, headers=(), path="/mcp", method="POST"):
        messages = []
        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}
        async def send(message):
            messages.append(message)
        scope = {"type": "http", "path": path, "method": method, "headers": list(headers)}
        app = BearerTokenMiddleware(DummyApp(), "test-secret")
        asyncio.run(app(scope, receive, send))
        return messages

    def test_rejects_missing_token(self):
        messages = self.invoke()
        self.assertEqual(messages[0]["status"], 401)
        self.assertIn((b"www-authenticate", b"Bearer"), messages[0]["headers"])

    def test_rejects_wrong_token(self):
        messages = self.invoke([(b"authorization", b"Bearer wrong")])
        self.assertEqual(messages[0]["status"], 401)

    def test_accepts_exact_bearer_token(self):
        messages = self.invoke([(b"authorization", b"Bearer test-secret")])
        self.assertEqual(messages[0]["status"], 200)

    def test_rejects_duplicate_authorization_headers(self):
        messages = self.invoke([
            (b"authorization", b"Bearer test-secret"),
            (b"authorization", b"Bearer test-secret"),
        ])
        self.assertEqual(messages[0]["status"], 401)

    def test_allows_only_health_get_without_token(self):
        self.assertEqual(self.invoke(path="/health", method="GET")[0]["status"], 200)
        self.assertEqual(self.invoke(path="/health", method="POST")[0]["status"], 401)

    def test_rejects_empty_server_token(self):
        with self.assertRaises(ValueError):
            BearerTokenMiddleware(DummyApp(), " ")


if __name__ == "__main__":
    unittest.main()
