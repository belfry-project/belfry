import pytest
from django.conf import settings as django_settings

_MISSING = object()


class _SettingsProxy:
    """Assign settings the way awx does (the registry wrapper): `settings.X = value`, undone at the end of the test.

    The pytest-django `settings` fixture replaces the awx settings wrapper, which breaks the request middleware.
    """

    def __init__(self):
        object.__setattr__(self, '_saved', {})

    def __setattr__(self, name, value):
        if name not in self._saved:
            self._saved[name] = getattr(django_settings, name, _MISSING)
        setattr(django_settings, name, value)

    def __getattr__(self, name):
        return getattr(django_settings, name)

    def restore(self):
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
