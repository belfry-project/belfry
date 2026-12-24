from unittest import mock

import pytest
from django.conf import settings as django_settings

_MISSING = object()


class _Overlay:
    """Stands in for `settings` in the modules that read DISABLE_LOCAL_AUTH, so the value does not depend on the awx settings
    registry (database row, caches), whose state differs with the order tests ran in."""

    def __init__(self, values):
        self._values = values

    def __getattr__(self, name):
        if name in self._values:
            return self._values[name]
        return getattr(django_settings, name)


_OVERLAID = {'DISABLE_LOCAL_AUTH': ('awx.main.middleware.settings', 'awx.main.backends.settings', 'awx.external_auth.backend.settings')}


class _SettingsProxy:
    """Assign settings the way awx does (the registry wrapper): `settings.X = value`, undone at the end of the test.

    The pytest-django `settings` fixture replaces the awx settings wrapper, which breaks the request middleware.
    """

    def __init__(self):
        object.__setattr__(self, '_saved', {})
        object.__setattr__(self, '_overlay_values', {})
        object.__setattr__(self, '_patches', [])

    def __setattr__(self, name, value):
        if name in _OVERLAID:
            self._overlay_values[name] = value
            if not self._patches:
                for target in _OVERLAID[name]:
                    patcher = mock.patch(target, _Overlay(self._overlay_values))
                    patcher.start()
                    self._patches.append(patcher)
            return
        if name not in self._saved:
            self._saved[name] = getattr(django_settings, name, _MISSING)
        setattr(django_settings, name, value)

    def __getattr__(self, name):
        if name in self._overlay_values:
            return self._overlay_values[name]
        return getattr(django_settings, name)

    def restore(self):
        for patcher in reversed(self._patches):
            patcher.stop()
        self._patches.clear()
        self._overlay_values.clear()
        for name, value in self._saved.items():
            try:
                if value is _MISSING:
                    delattr(django_settings, name)
                else:
                    setattr(django_settings, name, value)
            except AttributeError:
                pass


@pytest.fixture
def settings():
    proxy = _SettingsProxy()
    yield proxy
    proxy.restore()
