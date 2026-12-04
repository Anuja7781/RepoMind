from starlette.responses import JSONResponse


MAX_REQUEST_BODY_BYTES = 2 * 1024 * 1024
MAX_ANALYSIS_TRANSFER_BODY_BYTES = 16 * 1024 * 1024
MAX_IMPACT_REQUEST_BODY_BYTES = 8 * 1024 * 1024
REQUEST_BODY_LIMITS = {
    "/analyze": 16 * 1024,
    "/analysis-results": MAX_ANALYSIS_TRANSFER_BODY_BYTES,
    "/analysis-results/retrieve": 16 * 1024,
    "/report/pdf": 8 * 1024 * 1024,
    "/impact/entities/list": MAX_IMPACT_REQUEST_BODY_BYTES,
    "/impact/analyze": MAX_IMPACT_REQUEST_BODY_BYTES,
    "/impact/simulate": MAX_IMPACT_REQUEST_BODY_BYTES,
}


class RequestBodyTooLarge(Exception):
    pass


class RequestSizeLimitMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return

        max_body_bytes = REQUEST_BODY_LIMITS.get(
            scope["path"],
            MAX_REQUEST_BODY_BYTES,
        )
        headers = dict(scope.get("headers", []))
        content_length = headers.get(b"content-length")
        if content_length is not None:
            try:
                declared_length = int(content_length)
            except ValueError:
                await self._send_error(scope, receive, send, 400, "Invalid Content-Length header.")
                return
            if declared_length < 0:
                await self._send_error(scope, receive, send, 400, "Invalid Content-Length header.")
                return
            if declared_length > max_body_bytes:
                await self._send_error(scope, receive, send, 413, "Request body exceeds the endpoint size limit.")
                return

        received_bytes = 0
        response_started = False

        async def limited_receive():
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > max_body_bytes:
                    raise RequestBodyTooLarge
            return message

        async def tracked_send(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except RequestBodyTooLarge:
            if not response_started:
                await self._send_error(
                    scope,
                    receive,
                    send,
                    413,
                    "Request body exceeds the endpoint size limit.",
                )

    @staticmethod
    async def _send_error(scope, receive, send, status_code: int, detail: str) -> None:
        response = JSONResponse(
            status_code=status_code,
            content={"detail": detail},
        )
        await response(scope, receive, send)
