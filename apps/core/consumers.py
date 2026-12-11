import json
from urllib.parse import urlparse

from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings


def _origin_allowed(scope):
    headers = dict(scope.get('headers') or [])
    origin = headers.get(b'origin', b'').decode()
    host = urlparse(origin).hostname if origin else None
    if not host:
        return False
    allowed = list(settings.ALLOWED_HOSTS)
    if settings.DEBUG:
        allowed += ['localhost', '127.0.0.1']
    return any(a == '*' or host == a or (a.startswith('.') and host.endswith(a))
               for a in allowed)


class NotificationConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        user = self.scope.get('user')
        if not user or not user.is_authenticated or not _origin_allowed(self.scope):
            await self.close()
            return
        self.group = f'ntf_{user.id}'
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        if hasattr(self, 'group'):
            await self.channel_layer.group_discard(self.group, self.channel_name)

    async def notify(self, event):
        payload = {k: v for k, v in event.items() if k != 'type'}
        await self.send(text_data=json.dumps(payload, ensure_ascii=False))