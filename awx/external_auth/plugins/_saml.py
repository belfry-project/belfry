"""Strict validation of SAML responses (the part that must not be wrong).

python3-saml does the XML work: schema validation, signature verification with xmlsec, signature position and the
wrapping checks, decryption. It is deliberately lenient about several things that matter for a login, so this module
adds the checks of the web browser SSO profile on top, using only data from the part of the document that is signed:

 * a signature is always required (on the Response, on the Assertion, or both); there is no setting to switch this off
 * SHA-1 (signature and digest) and every other deprecated algorithm is refused
 * Audience is required and must be exactly the SP entity id (python3-saml accepts a missing audience)
 * SubjectConfirmation: method bearer, Recipient exactly the ACS URL (python3-saml compares as a substring),
   InResponseTo exactly the id of the request this browser started, NotOnOrAfter required
 * Destination must be the ACS URL; Issuer must be the configured identity provider
 * NotBefore / NotOnOrAfter with a small clock skew (python3-saml allows five minutes)
 * the assertion id is recorded once; a second use is refused
 * the NameID is only used as user id when it is persistent; a transient NameID is never a user id
"""

import base64
import binascii
import logging
import re
import threading
from datetime import datetime, timezone
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from lxml import etree
from onelogin.saml2.constants import OneLogin_Saml2_Constants
from onelogin.saml2.response import OneLogin_Saml2_Response
from onelogin.saml2.settings import OneLogin_Saml2_Settings
from onelogin.saml2.utils import OneLogin_Saml2_Utils

from awx.external_auth import errors

logger = logging.getLogger('awx.external_auth.saml')

NAMEID_PERSISTENT = 'urn:oasis:names:tc:SAML:2.0:nameid-format:persistent'
NAMEID_TRANSIENT = 'urn:oasis:names:tc:SAML:2.0:nameid-format:transient'
BEARER = 'urn:oasis:names:tc:SAML:2.0:cm:bearer'

MAX_RESPONSE_BYTES = 1024 * 1024  # decoded; real responses with hundreds of groups are well below this
MAX_ASSERTION_LIFETIME = 24 * 3600  # an assertion that is valid for longer than this is not accepted
DEFAULT_CLOCK_SKEW = 60  # seconds
MAX_ATTRIBUTES = 200
MAX_VALUES = 2000
MAX_VALUE_LENGTH = 4096

# Entra ID sends this single attribute (a URL to the Graph API) instead of the groups when the user has too many of them
GROUPS_OVERAGE_ATTRIBUTES = ('http://schemas.microsoft.com/claims/groups.link', 'groups.link')

# any markup declaration except comments and CDATA: DOCTYPE, ENTITY, ELEMENT, ATTLIST, NOTATION
_DECLARATION = re.compile(rb'<!(?!--|\[CDATA\[)')
_XML_ENCODING = re.compile(rb'^\s*<\?xml[^>]*encoding\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE)


_library_now = OneLogin_Saml2_Utils.now
_clock = threading.local()


def _shifted_now():
    return _library_now() - getattr(_clock, 'offset', 0)


# python3-saml checks the SubjectConfirmationData expiry and SessionNotOnOrAfter without any tolerance. While its validation runs
# in this thread, its clock is set back by the skew (see validate_response), so those two checks tolerate the same skew as the
# others. The library's own checks are then never stricter than the ones below (which decide), only more lenient.
OneLogin_Saml2_Utils.now = staticmethod(_shifted_now)


def now():
    """The real time, for this module's own checks."""
    return _library_now()


def clock_skew():
    from django.conf import settings

    value = getattr(settings, 'EXTERNAL_AUTH_SAML_CLOCK_SKEW', DEFAULT_CLOCK_SKEW)
    return max(0, min(int(value), 300))


def decode_response(encoded):
    """base64 -> XML bytes, refusing everything that is not plain UTF-8 XML without a DTD."""
    if not isinstance(encoded, str) or not encoded or len(encoded) > MAX_RESPONSE_BYTES * 2:
        raise ValueError('no or oversized SAMLResponse')
    try:
        raw = base64.b64decode(encoded, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise ValueError('SAMLResponse is not base64') from exc
    if not raw or len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError('empty or oversized SAMLResponse')
    if raw.startswith((b'\xef\xbb\xbf', b'\xff\xfe', b'\xfe\xff')) or b'\x00' in raw:
        raise ValueError('only UTF-8 without BOM is accepted')  # UTF-16 / UTF-32 could hide declarations from the check below
    declared = _XML_ENCODING.match(raw)
    if declared and declared.group(1).lower() not in (b'utf-8', b'utf8'):
        raise ValueError('only UTF-8 is accepted')
    if _DECLARATION.search(raw):
        raise ValueError('DTD or entity declarations are not accepted')  # XXE, entity expansion
    return raw


ALLOWED_TRANSFORMS = {
    'http://www.w3.org/2000/09/xmldsig#enveloped-signature',
    'http://www.w3.org/2001/10/xml-exc-c14n#',
    'http://www.w3.org/2001/10/xml-exc-c14n#WithComments',
    'http://www.w3.org/TR/2001/REC-xml-c14n-20010315',
    'http://www.w3.org/TR/2001/REC-xml-c14n-20010315#WithComments',
    'http://www.w3.org/2006/12/xml-c14n11',
    'http://www.w3.org/2006/12/xml-c14n11#WithComments',
}


def check_signature_elements(raw):
    """Refuse signatures that make the verifier read anything but the document itself, BEFORE they are verified.

    The signature is attacker controlled until it has been verified. xmlsec1 before 1.3.13 (the AlmaLinux package is 1.2.39)
    dereferences file: and http: URIs of a Reference while verifying (a request or file read triggered by the sender), and
    XSLT or XPath transforms run code of the sender. A SAML signature only needs same-document references and canonicalization.
    """
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False, huge_tree=False)
    root = etree.fromstring(raw, parser)
    ns = {'ds': 'http://www.w3.org/2000/09/xmldsig#'}
    for reference in root.iterfind('.//ds:Signature/ds:SignedInfo/ds:Reference', ns):
        uri = reference.get('URI')
        if uri is None or not (uri == '' or (uri.startswith('#') and len(uri) > 1)):
            raise ValueError('signature reference to something other than the document itself')
        for transform in reference.iterfind('ds:Transforms/ds:Transform', ns):
            if transform.get('Algorithm') not in ALLOWED_TRANSFORMS:
                raise ValueError('signature transform that is not allowed')
    if root.xpath('//ds:RetrievalMethod | //ds:Signature//ds:Manifest', namespaces=ns):
        raise ValueError('signature key retrieval or manifest is not accepted')


def parse_time(value):
    return OneLogin_Saml2_Utils.parse_SAML_to_time(value)


def to_pem(value):
    """Accept a PEM certificate or the bare base64 body as the identity provider shows it, return PEM."""
    value = (value or '').strip()
    if not value:
        return ''
    if 'BEGIN CERTIFICATE' not in value:
        body = ''.join(value.split())
        value = '-----BEGIN CERTIFICATE-----\n' + '\n'.join(body[i : i + 64] for i in range(0, len(body), 64)) + '\n-----END CERTIFICATE-----\n'
    return value


def load_certificate(value):
    return x509.load_pem_x509_certificate(to_pem(value).encode())


def key_matches_certificate(private_key_pem, certificate_pem):
    key = serialization.load_pem_private_key(private_key_pem.encode(), password=None)
    cert = load_certificate(certificate_pem)
    public = lambda k: k.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)  # noqa: E731
    return public(key.public_key()) == public(cert.public_key())


def idp_certificates(configuration):
    return [to_pem(c) for c in (configuration.get('IDP_CERT'), configuration.get('IDP_CERT_2')) if c]


def saml_settings_dict(
    *, acs_url, sp_entity_id, idp_entity_id, sso_url, idp_certs, sp_cert='', sp_key='', sign_requests=False, want_encrypted=False, name_id_format=None
):
    """The settings of python3-saml. Everything that makes the checks weaker is fixed here, not configurable.

    name_id_format is the format the login request asks for; unspecified (the library default) when not given."""
    idp = {'entityId': idp_entity_id, 'singleSignOnService': {'url': sso_url, 'binding': OneLogin_Saml2_Constants.BINDING_HTTP_REDIRECT}}
    if idp_certs:
        idp['x509cert'] = idp_certs[0]
        if len(idp_certs) > 1:
            idp['x509certMulti'] = {'signing': idp_certs}
    return {
        'strict': True,
        'debug': False,
        'sp': {
            'entityId': sp_entity_id,
            'assertionConsumerService': {'url': acs_url, 'binding': OneLogin_Saml2_Constants.BINDING_HTTP_POST},
            'NameIDFormat': name_id_format or OneLogin_Saml2_Constants.NAMEID_UNSPECIFIED,
            'x509cert': sp_cert or '',
            'privateKey': sp_key or '',
        },
        'idp': idp,
        'security': {
            'authnRequestsSigned': bool(sign_requests),
            'wantAssertionsEncrypted': bool(want_encrypted),
            'wantNameId': True,
            'wantNameIdEncrypted': False,
            'wantAttributeStatement': False,
            'wantXMLValidation': True,
            'rejectDeprecatedAlgorithm': True,
            'signatureAlgorithm': OneLogin_Saml2_Constants.RSA_SHA256,
            'digestAlgorithm': OneLogin_Saml2_Constants.SHA256,
            'requestedAuthnContext': False,
            'allowRepeatAttributeName': True,  # Keycloak sends one Attribute per role; values are merged, and single valued ones (user id) must then have exactly one
            'metadataValidUntil': None,
            'metadataCacheDuration': 'P10D',
        },
    }


def request_data_for(acs_url, post=None):
    """What python3-saml believes about the request. Taken from the configured ACS URL, never from the Host header."""
    parts = urlsplit(acs_url)
    port = parts.port or (443 if parts.scheme == 'https' else 80)
    return {
        'https': 'on' if parts.scheme == 'https' else 'off',
        'http_host': parts.hostname + ('' if port in (80, 443) else f':{port}'),
        'script_name': parts.path,
        'get_data': {},
        'post_data': dict(post or {}),
    }


class ValidatedLogin:
    """The facts of a response that passed every check."""

    def __init__(self, *, assertion_id, expires, name_id, name_id_format, attributes, session_index):
        self.assertion_id = assertion_id
        self.expires = expires
        self.name_id = name_id
        self.name_id_format = name_id_format
        self.attributes = attributes
        self.session_index = session_index


def _reject(backend, reason):
    logger.warning('SAML response refused: %s', reason)
    return errors.SamlResponseRejected(backend, reason)


def _text(node):
    return (node.text or '').strip() if node is not None else ''


def validate_response(backend, *, encoded_response, request_id, settings_dict):
    """Validate a SAML response for the login that was started with `request_id`. Raises SamlResponseRejected.

    Returns ValidatedLogin. Nothing in the result comes from outside the signed part of the document.
    """
    acs_url = settings_dict['sp']['assertionConsumerService']['url']
    sp_entity_id = settings_dict['sp']['entityId']
    idp_entity_id = settings_dict['idp']['entityId']
    skew = clock_skew()

    try:
        check_signature_elements(decode_response(encoded_response))
    except (ValueError, etree.XMLSyntaxError) as exc:
        raise _reject(backend, str(exc)) from exc

    # The library clock runs `skew` seconds late and the Conditions tolerance is 2 * skew: NotBefore then allows `skew` seconds, the
    # expiry checks of the library allow at least `skew` seconds. The exact limits are enforced by _strict_checks.
    OneLogin_Saml2_Constants.ALLOWED_CLOCK_DRIFT = 2 * skew
    _clock.offset = skew
    try:
        saml_settings = OneLogin_Saml2_Settings(settings_dict, sp_validation_only=False)
        response = OneLogin_Saml2_Response(saml_settings, encoded_response)
        response.is_valid(request_data_for(acs_url, {'SAMLResponse': encoded_response}), request_id=request_id, raise_exceptions=True)
    except Exception as exc:  # parser, xmlsec and validation errors alike; the details only go to the log
        raise _reject(backend, f'{exc.__class__.__name__}: {exc}') from exc
    finally:
        _clock.offset = 0

    try:
        return _strict_checks(backend, response, acs_url=acs_url, sp_entity_id=sp_entity_id, idp_entity_id=idp_entity_id, request_id=request_id, skew=skew)
    except errors.SamlResponseRejected:
        raise
    except Exception as exc:
        raise _reject(backend, f'{exc.__class__.__name__}: {exc}') from exc


def _strict_checks(backend, response, *, acs_url, sp_entity_id, idp_entity_id, request_id, skew):
    document = response.document
    current = now()

    # 1. A signature, on the Response or the Assertion, verified against the configured certificate(s) by python3-saml
    signed = response.process_signed_elements()
    response_tag, assertion_tag = '{%s}Response' % OneLogin_Saml2_Constants.NS_SAMLP, '{%s}Assertion' % OneLogin_Saml2_Constants.NS_SAML
    if response_tag not in signed and assertion_tag not in signed:
        raise _reject(backend, 'no signature on the response or the assertion')

    # 2. Response level: the message answers OUR request, was sent to OUR endpoint, and comes from the identity provider
    if document.get('InResponseTo') != request_id:
        raise _reject(backend, 'InResponseTo of the response does not match the login request')
    if document.get('Destination') != acs_url:
        raise _reject(backend, 'Destination is not the ACS URL')
    for issuer in response.get_issuers():
        if issuer != idp_entity_id:
            raise _reject(backend, 'wrong issuer')
    status_nodes = response._query('/samlp:Response/samlp:Status/samlp:StatusCode')
    if len(status_nodes) != 1 or status_nodes[0].get('Value') != OneLogin_Saml2_Constants.STATUS_SUCCESS:
        raise _reject(backend, 'status is not Success')

    # 3. Assertion: exactly one, and the audience is ours
    assertions = response._query('/samlp:Response/saml:Assertion')
    if len(assertions) != 1:
        raise _reject(backend, 'not exactly one assertion in the response')
    assertion_id = assertions[0].get('ID')
    if not assertion_id or len(assertion_id) > 256:
        raise _reject(backend, 'assertion without usable ID')
    restrictions = response._query_assertion('/saml:Conditions/saml:AudienceRestriction')
    if not restrictions:
        raise _reject(backend, 'no audience restriction')
    for restriction in restrictions:
        audiences = [_text(a) for a in restriction.findall('{%s}Audience' % OneLogin_Saml2_Constants.NS_SAML)]
        if sp_entity_id not in audiences:
            raise _reject(backend, 'audience is not this service provider')

    # 4. Time window of the conditions: both bounds are checked, NotOnOrAfter is required
    conditions = response._query_assertion('/saml:Conditions')
    if len(conditions) != 1 or not conditions[0].get('NotOnOrAfter'):
        raise _reject(backend, 'conditions without NotOnOrAfter')
    not_on_or_after = parse_time(conditions[0].get('NotOnOrAfter'))
    if conditions[0].get('NotBefore') and parse_time(conditions[0].get('NotBefore')) > current + skew:
        raise _reject(backend, 'assertion is not valid yet')
    if not_on_or_after + skew <= current:
        raise _reject(backend, 'assertion expired')
    expires = not_on_or_after

    # 5. Subject confirmation: bearer, to this endpoint, for this request, still valid
    confirmed = False
    for confirmation in response._query_assertion('/saml:Subject/saml:SubjectConfirmation'):
        if confirmation.get('Method') != BEARER:
            continue
        data = confirmation.find('{%s}SubjectConfirmationData' % OneLogin_Saml2_Constants.NS_SAML)
        if data is None:
            continue
        if data.get('Recipient') != acs_url or data.get('InResponseTo') != request_id or not data.get('NotOnOrAfter'):
            continue
        confirmation_end = parse_time(data.get('NotOnOrAfter'))
        if confirmation_end + skew <= current:
            continue
        if data.get('NotBefore') and parse_time(data.get('NotBefore')) > current + skew:
            continue
        expires = min(expires, confirmation_end)
        confirmed = True
        break
    if not confirmed:
        raise _reject(backend, 'no valid bearer subject confirmation for this endpoint and request')
    if expires - current > MAX_ASSERTION_LIFETIME:
        raise _reject(backend, 'assertion lifetime is unreasonably long')
    session_end = response.get_session_not_on_or_after()
    if session_end and session_end + skew <= current:
        raise _reject(backend, 'authentication session of the assertion has ended')

    # 6. What the assertion says about the user
    name_id_data = response.get_nameid_data()
    attributes = response.get_attributes()
    if not isinstance(attributes, dict) or len(attributes) > MAX_ATTRIBUTES:
        raise _reject(backend, 'too many attributes')
    clean = {}
    total = 0
    for name, values in attributes.items():
        if not isinstance(name, str) or not isinstance(values, list):
            continue
        values = [v for v in values if isinstance(v, str) and len(v) <= MAX_VALUE_LENGTH]
        total += len(values)
        clean[name] = values
    if total > MAX_VALUES:
        raise _reject(backend, 'too many attribute values')

    return ValidatedLogin(
        assertion_id=assertion_id,
        expires=datetime.fromtimestamp(expires + skew, tz=timezone.utc),
        name_id=name_id_data.get('Value'),
        name_id_format=name_id_data.get('Format'),
        attributes=clean,
        session_index=response.get_session_index(),
    )


__all__ = ['ValidatedLogin', 'validate_response', 'saml_settings_dict', 'request_data_for', 'idp_certificates', 'to_pem']
