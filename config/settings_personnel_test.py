"""Run personnel tests against current models while reception migrations lag behind."""
from .settings_test import *  # noqa: F403

DATABASES['default']['TEST'] = {'MIGRATE': False}
CHANNEL_LAYERS = {'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}}
CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}
LOGGING_CONFIG = None
