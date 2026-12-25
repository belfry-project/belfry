import importlib
from types import SimpleNamespace

import pytest
from django.test import override_settings

from awx.api.urls import urls as api_urls


def _debug_patterns(urlpatterns):
    return [p for p in urlpatterns if str(p.pattern).startswith('^debug/')]


@pytest.fixture(autouse=True)
def restore_urls():
    yield
    importlib.reload(api_urls)


@pytest.mark.parametrize('development, count', [(False, 0), (True, 1)])
def test_debug_views_are_only_mounted_in_development(development, count):
    with override_settings(DYNACONF=SimpleNamespace(is_development_mode=development)):
        module = importlib.reload(api_urls)
    assert len(_debug_patterns(module.urlpatterns)) == count
