from unittest import mock

import pytest
from django.conf import settings as django_settings

from awx.conf.settings import SettingsWrapper


class _SettingsProxy:
    """Assign settings for one test: `settings.X = value`, undone at the end of the test.

    The value is held in memory and answered by the settings object of awx itself, for every setting, registered or not. Nothing is
    written to the settings registry: no database row, no cache entry and no in-memory cache of it (the registry caches values in
    two places, and a value that is still cached from an earlier test, or a change that is not visible yet, made the result depend on
    the order the tests ran in). The pytest-django `settings` fixture is not used: it replaces the awx settings wrapper, which breaks
    the request middleware.
    """

    def __init__(self):
        object.__setattr__(self, '_values', {})
        object.__setattr__(self, '_patch', None)

    def __setattr__(self, name, value):
        if self._patch is None:
            original = SettingsWrapper.__getattr__
            values = self._values

            def lookup(wrapper, key):
                return values[key] if key in values else original(wrapper, key)

            object.__setattr__(self, '_patch', mock.patch.object(SettingsWrapper, '__getattr__', lookup))
            self._patch.start()
        self._values[name] = value
        django_settings.__dict__.pop(name, None)  # django.conf.settings keeps what it has read

    def __getattr__(self, name):
        if name in self._values:
            return self._values[name]
        return getattr(django_settings, name)

    def restore(self):
        if self._patch is not None:
            self._patch.stop()
            object.__setattr__(self, '_patch', None)
        for name in self._values:
            django_settings.__dict__.pop(name, None)
        self._values.clear()


@pytest.fixture
def settings():
    proxy = _SettingsProxy()
    yield proxy
    proxy.restore()
