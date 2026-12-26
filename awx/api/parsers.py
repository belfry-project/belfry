# Python
from collections import OrderedDict
import json
import re

# Django
from django.conf import settings
from django.utils.encoding import smart_str
from django.utils.translation import gettext_lazy as _

# Django REST Framework
from rest_framework import parsers
from rest_framework.exceptions import ParseError


# A NUL character cannot be stored in PostgreSQL text or JSON, a lone surrogate cannot be written as UTF-8: both would end in an error 500.
UNSTORABLE_CHARACTERS = re.compile('[\x00\ud800-\udfff]')


def check_storable_text(node, path=''):
    """Raise ParseError, naming the field, when a text in the request holds a character that cannot be stored."""
    if isinstance(node, str):
        if UNSTORABLE_CHARACTERS.search(node):
            raise ParseError(
                _("The field '%(field)s' has a NUL character or a lone surrogate (an invalid half of a character), which cannot be stored.")
                % {'field': path or _('(request)')}
            )
    elif isinstance(node, dict):
        for key, value in node.items():
            if UNSTORABLE_CHARACTERS.search(key):
                raise ParseError(
                    _('The name of a field in %(path)s has a NUL character or a lone surrogate, which cannot be stored.') % {'path': path or _('the request')}
                )
            check_storable_text(value, '%s.%s' % (path, key) if path else key)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            check_storable_text(value, '%s[%d]' % (path, index))


class JSONParser(parsers.JSONParser):
    """
    Parses JSON-serialized data, preserving order of dictionary keys.
    """

    def parse(self, stream, media_type=None, parser_context=None):
        """
        Parses the incoming bytestream as JSON and returns the resulting data.
        """
        parser_context = parser_context or {}
        encoding = parser_context.get('encoding', settings.DEFAULT_CHARSET)

        try:
            data = smart_str(stream.read(), encoding=encoding)
            if not data:
                return {}
            obj = json.loads(data, object_pairs_hook=OrderedDict)
            if not isinstance(obj, dict) and obj is not None:
                raise ParseError(_('JSON parse error - not a JSON object'))
            return obj
        except ValueError as exc:
            raise ParseError(_('JSON parse error - %s\nPossible cause: trailing comma.' % str(exc)))
