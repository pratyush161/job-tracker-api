import asyncio
import importlib.util
import pathlib

_spec = importlib.util.spec_from_file_location(
    "_sm", pathlib.Path(__file__).resolve().parents[2] / "app/core/security_middleware.py"
)
sm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sm)


async def _echo(scope, receive, send):
    body = b""
    while True:
        msg = await receive()
        if msg["type"] == "http.disconnect":
            raise RuntimeError("client disconnected")
        body += msg["body"]
        if not msg.get("more_body"):
            break
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
    await send({"type": "http.response.body", "body": body})


def _run(headers, chunks, app=_echo, max_bytes=100):
    sent, queue = [], list(chunks)

    async def receive():
        if queue:
            body = queue.pop(0)
            return {"type": "http.request", "body": body, "more_body": bool(queue)}
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    asyncio.run(sm.SecurityMiddleware(app, max_bytes=max_bytes)({"type": "http", "headers": headers}, receive, send))
    return sent


def test_declared_oversized_body_gets_413():
    sent = _run([(b"content-length", b"500")], [b"x" * 500])
    assert sent[0]["status"] == 413


def test_chunked_oversized_body_without_content_length_gets_413():
    sent = _run([], [b"x" * 60, b"x" * 60])
    assert sent[0]["status"] == 413 and b"too large" in sent[-1]["body"]


def test_garbage_content_length_is_rejected():
    assert _run([(b"content-length", b"abc")], [b"x"])[0]["status"] == 413


def test_normal_request_passes_and_gets_security_headers():
    sent = _run([(b"content-length", b"50")], [b"x" * 50])
    headers = dict(sent[0]["headers"])
    assert sent[0]["status"] == 200 and sent[1]["body"] == b"x" * 50
    assert headers[b"x-content-type-options"] == b"nosniff" and headers[b"x-frame-options"] == b"DENY"


def test_app_headers_are_not_overridden():
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": [(b"cache-control", b"max-age=5")]})
        await send({"type": "http.response.body", "body": b""})

    headers = dict(_run([], [b""], app=app)[0]["headers"])
    assert headers[b"cache-control"] == b"max-age=5"


def test_non_http_scopes_are_passed_through():
    called = []

    async def app(scope, receive, send):
        called.append(scope["type"])

    asyncio.run(sm.SecurityMiddleware(app, max_bytes=1)({"type": "lifespan"}, None, None))
    assert called == ["lifespan"]
