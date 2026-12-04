"""ASGI middleware: request-size limit + defensive response headers (framework independent)."""


class SecurityMiddleware:
    """Pure ASGI middleware: rejects oversized bodies (413) and adds defensive response headers.

    The size check uses Content-Length, and also counts streamed bytes for chunked uploads, so a
    client cannot bypass it by omitting the header.
    """

    HEADERS = [
        (b"x-content-type-options", b"nosniff"),
        (b"x-frame-options", b"DENY"),
        (b"referrer-policy", b"no-referrer"),
        (b"cache-control", b"no-store"),
    ]

    def __init__(self, app, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        too_large = False
        for name, value in scope["headers"]:
            if name == b"content-length":
                try:
                    too_large = int(value) > self.max_bytes
                except ValueError:
                    too_large = True
        if too_large:
            await self._reject(send)
            return

        received = 0
        rejected = False

        async def limited_receive():
            nonlocal received, rejected
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    rejected = True
                    return {"type": "http.disconnect"}
            return message

        started = False

        async def send_with_headers(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                if rejected:
                    await self._reject(send)
                    return
                headers = list(message.get("headers", []))
                present = {k for k, _ in headers}
                headers += [h for h in self.HEADERS if h[0] not in present]
                message = {**message, "headers": headers}
            elif rejected:
                return
            await send(message)

        try:
            await self.app(scope, limited_receive, send_with_headers)
        except Exception:
            if rejected and not started:  # the app choked on the truncated body: answer 413, not 500
                await self._reject(send)
                return
            raise
        if rejected and not started:
            await self._reject(send)

    async def _reject(self, send):
        body = b'{"detail":"Request body too large"}'
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                            *self.HEADERS],
            }
        )
        await send({"type": "http.response.body", "body": body})
