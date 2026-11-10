"""Bound request bytes before Starlette's multipart parser allocates a spool file."""
from starlette.responses import JSONResponse

class UploadLimitMiddleware:
    def __init__(self, app, max_bytes):
        self.app, self.max_bytes = app, max_bytes

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or scope.get('method') != 'POST' or not (
            scope.get('path', '').startswith('/api/v1/ingestion/') or scope.get('path', '').startswith('/api/v1/webhooks/')):
            return await self.app(scope, receive, send)
        # Allow fixed multipart overhead; actual file bytes are checked again by the service.
        limit = self.max_bytes + 65536
        size = 0
        exceeded = False
        started = False
        async def bounded_receive():
            nonlocal size, exceeded
            message = await receive()
            size += len(message.get('body', b''))
            if size > limit:
                exceeded = True
                # Multipart parser sees a disconnect and closes any temporary spool files.
                return {'type': 'http.disconnect'}
            return message
        async def guarded_send(message):
            nonlocal started
            if not exceeded:
                started = started or message['type'] == 'http.response.start'
                await send(message)
        try:
            await self.app(scope, bounded_receive, guarded_send)
        except Exception:
            if not exceeded:
                raise
        if exceeded and not started:
            await JSONResponse(status_code=413, content={'error': {'code': 'upload_too_large',
                'message': 'Request exceeds configured upload size limit.'}})(scope, receive, send)
