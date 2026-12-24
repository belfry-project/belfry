"""A fake SAML identity provider that signs real XML, and a browser model with real cookie rules. Used by the SAML tests.

Signatures are made with xmlsec (the same library that verifies them in Belfry): enveloped, exclusive canonicalization,
RSA-SHA256 / SHA-256 by default, SHA-1 on request. Responses can be broken in every way the tests need (wrong audience, expired,
signature wrapping, ...), always AFTER or BEFORE signing as an attacker would do it.
"""

import base64
import copy
import datetime
import re
import secrets
import zlib
from html import escape
from urllib.parse import parse_qs, urlsplit

import xmlsec
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from django.test import Client
from lxml import etree

NS = {
    'samlp': 'urn:oasis:names:tc:SAML:2.0:protocol',
    'saml': 'urn:oasis:names:tc:SAML:2.0:assertion',
    'ds': 'http://www.w3.org/2000/09/xmldsig#',
}
PERSISTENT = 'urn:oasis:names:tc:SAML:2.0:nameid-format:persistent'
TRANSIENT = 'urn:oasis:names:tc:SAML:2.0:nameid-format:transient'
EMAIL_FORMAT = 'urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress'
IDP_SITE = 'https://idp.example.com'


def saml_time(offset=0):
    return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=offset)).strftime('%Y-%m-%dT%H:%M:%SZ')


def make_key_and_cert(common_name='fake-idp', days=3650):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=days))
        .sign(key, hashes.SHA256())
    )
    key_pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return key_pem, cert.public_bytes(serialization.Encoding.PEM).decode()


def q(element, path):
    return element.xpath(path, namespaces=NS)


class FakeSamlIdP:
    def __init__(self, entity_id=f'{IDP_SITE}/saml/metadata', sso_url=f'{IDP_SITE}/saml/sso'):
        self.entity_id = entity_id
        self.sso_url = sso_url
        self.key, self.cert = make_key_and_cert('idp')
        self.other_key, self.other_cert = make_key_and_cert('somebody-else')
        self.next_key, self.next_cert = make_key_and_cert('idp-next')

    # --- the login request of Belfry -----------------------------------------------------------------------------

    def read_request(self, redirect_url):
        """Parse the redirect Belfry sends to the identity provider. Returns a dict with the request id, ACS URL, issuer, RelayState."""
        parts = urlsplit(redirect_url)
        assert f'{parts.scheme}://{parts.netloc}{parts.path}' == self.sso_url, redirect_url
        query = parse_qs(parts.query)
        xml = zlib.decompress(base64.b64decode(query['SAMLRequest'][0]), -15)
        root = etree.fromstring(xml)
        return {
            'id': root.get('ID'),
            'acs': root.get('AssertionConsumerServiceURL'),
            'destination': root.get('Destination'),
            'issuer': q(root, '/samlp:AuthnRequest/saml:Issuer')[0].text,
            'relay_state': query['RelayState'][0],
            'signed': 'Signature' in query,
            'xml': xml.decode(),
            'query': query,
        }

    # --- building responses --------------------------------------------------------------------------------------

    def response_xml(
        self,
        request,
        *,
        subject='user-1',
        name_id_format=PERSISTENT,
        attributes=None,
        audience=None,
        recipient=None,
        destination=None,
        in_response_to='request',
        assertion_in_response_to='request',
        issuer=None,
        assertion_issuer=None,
        not_before=-5,
        not_on_or_after=300,
        scd_not_on_or_after=300,
        status='urn:oasis:names:tc:SAML:2.0:status:Success',
        assertion_id=None,
        response_id=None,
        session_not_on_or_after=None,
        extra_conditions='',
        audience_restrictions=None,
    ):
        """The unsigned Response as text."""
        in_response_to = request['id'] if in_response_to == 'request' else in_response_to
        assertion_in_response_to = request['id'] if assertion_in_response_to == 'request' else assertion_in_response_to
        audience = audience if audience is not None else request['issuer']
        recipient = recipient if recipient is not None else request['acs']
        destination = destination if destination is not None else request['acs']
        issuer = issuer or self.entity_id
        assertion_issuer = assertion_issuer or self.entity_id
        assertion_id = assertion_id or '_a' + secrets.token_hex(16)
        response_id = response_id or '_r' + secrets.token_hex(16)
        attributes = {'email': ['user-1@example.com']} if attributes is None else attributes
        attribute_xml = ''.join(
            f'<saml:Attribute Name="{escape(name, quote=True)}" NameFormat="urn:oasis:names:tc:SAML:2.0:attrname-format:unspecified">'
            + ''.join(f'<saml:AttributeValue xsi:type="xs:string">{escape(v)}</saml:AttributeValue>' for v in values)
            + '</saml:Attribute>'
            for name, values in attributes.items()
        )
        attribute_statement = f'<saml:AttributeStatement>{attribute_xml}</saml:AttributeStatement>' if attributes else ''
        irt = f' InResponseTo="{escape(in_response_to)}"' if in_response_to else ''
        scd_irt = f' InResponseTo="{escape(assertion_in_response_to)}"' if assertion_in_response_to else ''
        scd_nooa = f' NotOnOrAfter="{saml_time(scd_not_on_or_after)}"' if scd_not_on_or_after is not None else ''
        recipient_attr = f' Recipient="{escape(recipient)}"' if recipient else ''
        dest_attr = f' Destination="{escape(destination)}"' if destination else ''
        nb = f' NotBefore="{saml_time(not_before)}"' if not_before is not None else ''
        nooa = f' NotOnOrAfter="{saml_time(not_on_or_after)}"' if not_on_or_after is not None else ''
        session = f' SessionNotOnOrAfter="{saml_time(session_not_on_or_after)}"' if session_not_on_or_after is not None else ''
        if audience_restrictions is None:
            audience_restrictions = [[audience]] if audience else []
        restriction_xml = ''.join(
            '<saml:AudienceRestriction>' + ''.join(f'<saml:Audience>{escape(a)}</saml:Audience>' for a in restriction) + '</saml:AudienceRestriction>'
            for restriction in audience_restrictions
        )
        name_id_xml = f'<saml:NameID Format="{name_id_format}">{escape(subject)}</saml:NameID>' if subject is not None else ''
        return (
            f'<samlp:Response xmlns:samlp="{NS["samlp"]}" xmlns:saml="{NS["saml"]}" xmlns:xs="http://www.w3.org/2001/XMLSchema" '
            f'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" ID="{response_id}" Version="2.0" IssueInstant="{saml_time()}"{dest_attr}{irt}>'
            f'<saml:Issuer>{escape(issuer)}</saml:Issuer>'
            f'<samlp:Status><samlp:StatusCode Value="{status}"/></samlp:Status>'
            f'<saml:Assertion ID="{assertion_id}" Version="2.0" IssueInstant="{saml_time()}">'
            f'<saml:Issuer>{escape(assertion_issuer)}</saml:Issuer>'
            f'<saml:Subject>{name_id_xml}'
            f'<saml:SubjectConfirmation Method="urn:oasis:names:tc:SAML:2.0:cm:bearer">'
            f'<saml:SubjectConfirmationData{scd_irt}{scd_nooa}{recipient_attr}/></saml:SubjectConfirmation></saml:Subject>'
            f'<saml:Conditions{nb}{nooa}>{restriction_xml}{extra_conditions}</saml:Conditions>'
            f'<saml:AuthnStatement AuthnInstant="{saml_time()}" SessionIndex="_s{secrets.token_hex(8)}"{session}>'
            f'<saml:AuthnContext><saml:AuthnContextClassRef>urn:oasis:names:tc:SAML:2.0:ac:classes:PasswordProtectedTransport</saml:AuthnContextClassRef>'
            f'</saml:AuthnContext></saml:AuthnStatement>'
            f'{attribute_statement}</saml:Assertion></samlp:Response>'
        )

    def sign_element(self, element, *, key=None, cert=None, sha='sha256', place_after='Issuer'):
        """Add an enveloped signature to the Response or Assertion element (after its Issuer) and sign it."""
        key, cert = key or self.key, cert or self.cert
        if sha == 'sha1':
            return self.sign_element_sha1(element, key, cert)
        method, digest = (xmlsec.Transform.RSA_SHA256, xmlsec.Transform.SHA256) if sha == 'sha256' else (xmlsec.Transform.RSA_SHA1, xmlsec.Transform.SHA1)
        if sha == 'sha512':
            method, digest = xmlsec.Transform.RSA_SHA512, xmlsec.Transform.SHA512
        signature = xmlsec.template.create(element, xmlsec.Transform.EXCL_C14N, method, ns='ds')
        issuer = q(element, './saml:Issuer')[0]
        issuer.addnext(signature)
        reference = xmlsec.template.add_reference(signature, digest, uri='#' + element.get('ID'))
        xmlsec.template.add_transform(reference, xmlsec.Transform.ENVELOPED)
        xmlsec.template.add_transform(reference, xmlsec.Transform.EXCL_C14N)
        key_info = xmlsec.template.ensure_key_info(signature)
        xmlsec.template.add_x509_data(key_info)
        context = xmlsec.SignatureContext()
        loaded = xmlsec.Key.from_memory(key, xmlsec.KeyFormat.PEM, None)
        loaded.load_cert_from_memory(cert.encode(), xmlsec.KeyFormat.PEM)
        context.key = loaded
        context.register_id(element, 'ID')
        context.sign(signature)
        return signature

    def sign_element_sha1(self, element, key_pem, cert_pem):
        """A really valid RSA-SHA1 / SHA-1 enveloped signature, made without xmlsec: newer xmlsec / crypto policies (AlmaLinux)
        refuse to create SHA-1 signatures, but the verifier must still be shown one."""
        import hashlib

        from cryptography.hazmat.primitives.asymmetric import padding

        ds = NS['ds']
        digest = base64.b64encode(hashlib.sha1(etree.tostring(element, method='c14n', exclusive=True)).digest()).decode()  # noqa: S324
        signature = etree.Element('{%s}Signature' % ds, nsmap={'ds': ds})
        signed_info = etree.SubElement(signature, '{%s}SignedInfo' % ds)
        etree.SubElement(signed_info, '{%s}CanonicalizationMethod' % ds, Algorithm='http://www.w3.org/2001/10/xml-exc-c14n#')
        etree.SubElement(signed_info, '{%s}SignatureMethod' % ds, Algorithm='http://www.w3.org/2000/09/xmldsig#rsa-sha1')
        reference = etree.SubElement(signed_info, '{%s}Reference' % ds, URI='#' + element.get('ID'))
        transforms = etree.SubElement(reference, '{%s}Transforms' % ds)
        etree.SubElement(transforms, '{%s}Transform' % ds, Algorithm='http://www.w3.org/2000/09/xmldsig#enveloped-signature')
        etree.SubElement(transforms, '{%s}Transform' % ds, Algorithm='http://www.w3.org/2001/10/xml-exc-c14n#')
        etree.SubElement(reference, '{%s}DigestMethod' % ds, Algorithm='http://www.w3.org/2000/09/xmldsig#sha1')
        etree.SubElement(reference, '{%s}DigestValue' % ds).text = digest
        private = serialization.load_pem_private_key(key_pem, password=None)
        value = private.sign(etree.tostring(signed_info, method='c14n', exclusive=True), padding.PKCS1v15(), hashes.SHA1())  # noqa: S303
        etree.SubElement(signature, '{%s}SignatureValue' % ds).text = base64.b64encode(value).decode()
        key_info = etree.SubElement(signature, '{%s}KeyInfo' % ds)
        x509_data = etree.SubElement(key_info, '{%s}X509Data' % ds)
        etree.SubElement(x509_data, '{%s}X509Certificate' % ds).text = ''.join(cert_pem.strip().splitlines()[1:-1])
        q(element, './saml:Issuer')[0].addnext(signature)
        return signature

    def signed_response(self, request, *, sign='assertion', sha='sha256', key=None, cert=None, **options):
        """Response tree (lxml) for the request. sign: 'assertion', 'response', 'both' or 'none'."""
        root = etree.fromstring(self.response_xml(request, **options).encode())
        assertion = q(root, '/samlp:Response/saml:Assertion')[0]
        if sign in ('assertion', 'both'):
            self.sign_element(assertion, key=key, cert=cert, sha=sha)
        if sign in ('response', 'both'):
            self.sign_element(root, key=key, cert=cert, sha=sha)
        return root

    def encrypt_assertion(self, tree, sp_cert_pem):
        """Replace the (already signed) Assertion by an EncryptedAssertion for the service provider certificate."""
        tree = copy.deepcopy(tree)
        assertion = q(tree, '/samlp:Response/saml:Assertion')[0]
        parent = assertion.getparent()
        data = xmlsec.template.encrypted_data_create(parent, xmlsec.Transform.AES256, type=xmlsec.EncryptionType.ELEMENT, ns='xenc')
        xmlsec.template.encrypted_data_ensure_cipher_value(data)
        key_info = xmlsec.template.encrypted_data_ensure_key_info(data, ns='ds')
        encrypted_key = xmlsec.template.add_encrypted_key(key_info, xmlsec.Transform.RSA_OAEP)
        xmlsec.template.encrypted_data_ensure_cipher_value(encrypted_key)
        xmlsec.template.add_key_name(xmlsec.template.encrypted_data_ensure_key_info(encrypted_key, ns='ds'), 'sp')
        manager = xmlsec.KeysManager()
        public_pem = (
            x509.load_pem_x509_certificate(sp_cert_pem.encode())
            .public_key()
            .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        )
        public = xmlsec.Key.from_memory(public_pem, xmlsec.KeyFormat.PEM, None)
        public.name = 'sp'
        manager.add_key(public)
        context = xmlsec.EncryptionContext(manager)
        context.key = xmlsec.Key.generate(xmlsec.KeyData.AES, 256, xmlsec.KeyDataType.SESSION)
        encrypted = context.encrypt_xml(data, assertion)
        holder = etree.Element('{%s}EncryptedAssertion' % NS['saml'], nsmap={'saml': NS['saml']})
        encrypted.addprevious(holder)
        holder.append(encrypted)
        return tree

    def encode(self, tree):
        data = tree if isinstance(tree, (bytes, str)) else etree.tostring(tree)
        return base64.b64encode(data if isinstance(data, bytes) else data.encode()).decode()

    def post_data(self, request, tree):
        return {'SAMLResponse': self.encode(tree), 'RelayState': request['relay_state']}

    # --- signature wrapping --------------------------------------------------------------------------------------

    @staticmethod
    def evil(tree, *, subject='admin'):
        """A copy of the assertion that says the user is somebody else, WITHOUT signature."""
        assertion = copy.deepcopy(q(tree, '/samlp:Response/saml:Assertion')[0])
        for sig in q(assertion, './ds:Signature'):
            assertion.remove(sig)
        for name_id in q(assertion, './/saml:NameID'):
            name_id.text = subject
        for value in q(assertion, './/saml:Attribute[@Name="email"]/saml:AttributeValue'):
            value.text = f'{subject}@example.com'
        return assertion

    def wrap(self, tree, variant):
        """Signature wrapping variants of a validly signed response. All of them keep a valid signature somewhere."""
        tree = copy.deepcopy(tree)
        assertion = q(tree, '/samlp:Response/saml:Assertion')[0]
        evil = self.evil(tree)
        if variant == 'evil_assertion_first':  # evil assertion before the signed one
            assertion.addprevious(evil)
        elif variant == 'evil_assertion_last':
            assertion.addnext(evil)
        elif variant == 'evil_wraps_signed':  # the signed assertion becomes a child of the evil one
            parent = assertion.getparent()
            index = parent.index(assertion)
            parent.remove(assertion)
            subject = q(evil, './saml:Subject')[0]
            subject.append(assertion)
            parent.insert(index, evil)
        elif variant == 'signed_in_extensions':  # signed assertion moved into Extensions, evil one takes its place
            extensions = etree.Element('{%s}Extensions' % NS['samlp'])
            parent = assertion.getparent()
            status = q(tree, '/samlp:Response/samlp:Status')[0]
            status.addprevious(extensions)
            extensions.append(assertion)
            parent.append(evil)
        elif variant == 'signed_in_object':  # signed assertion hidden in ds:Object of the signature the evil assertion carries
            signature = copy.deepcopy(q(assertion, './ds:Signature')[0])
            obj = etree.SubElement(signature, '{%s}Object' % NS['ds'])
            parent = assertion.getparent()
            parent.remove(assertion)
            obj.append(assertion)
            q(evil, './saml:Issuer')[0].addnext(signature)
            parent.append(evil)
        elif variant == 'same_id_evil_first':  # evil assertion with the ID of the signed one, in front of it
            evil.set('ID', assertion.get('ID'))
            assertion.addprevious(evil)
        elif variant == 'tampered_after_signing':  # the content changed, the signature stays
            for name_id in q(assertion, './/saml:NameID'):
                name_id.text = 'admin'
        elif variant == 'signature_copied_to_evil':  # signature of the original copied into the evil assertion with the same ID
            evil.set('ID', assertion.get('ID'))
            q(evil, './saml:Issuer')[0].addnext(copy.deepcopy(q(assertion, './ds:Signature')[0]))
            assertion.getparent().replace(assertion, evil)
        elif variant == 'response_wrapped':  # signed response embedded in an unsigned outer response
            outer = etree.fromstring(
                self.response_xml({'id': tree.get('InResponseTo'), 'acs': tree.get('Destination'), 'issuer': 'x'}, subject='admin').encode()
            )
            extensions = etree.Element('{%s}Extensions' % NS['samlp'])
            q(outer, '/samlp:Response/samlp:Status')[0].addprevious(extensions)
            extensions.append(tree)
            return outer
        else:
            raise ValueError(variant)
        return tree


# --- the browser ----------------------------------------------------------------------------------------------------


class Cookie:
    def __init__(self, name, value, path, secure, samesite, httponly, host):
        self.name, self.value, self.path, self.secure, self.samesite, self.httponly, self.host = name, value, path, secure, samesite, httponly, host


def path_matches(cookie_path, request_path):
    return request_path == cookie_path or (request_path.startswith(cookie_path) and (cookie_path.endswith('/') or request_path[len(cookie_path)] == '/'))


class Browser:
    """A web browser as far as cookies are concerned (RFC 6265bis): Secure, Path, and SameSite Strict / Lax / None.

    Cookies without a SameSite attribute count as Lax. The two minute "Lax+POST" exception of Chrome is NOT modeled, so
    these tests are as strict as the strictest browser. Requests are made over https to `host`.
    """

    def __init__(self, host='belfry.example.org', site='https://belfry.example.org'):
        self.host, self.site = host, site
        self.jar = {}
        self.log = []

    def cookies_for(self, path, method, initiator_site):
        same_site = initiator_site in (None, self.site)
        sent = {}
        for cookie in self.jar.values():
            if not path_matches(cookie.path, path):
                continue
            mode = (cookie.samesite or 'lax').lower()
            if mode == 'strict' and not same_site:
                continue
            if mode == 'lax' and not same_site and method not in ('GET', 'HEAD'):
                continue
            sent[cookie.name] = cookie.value
        return sent

    def store(self, response):
        for name, morsel in response.cookies.items():
            samesite = (morsel['samesite'] or '').lower()
            secure = bool(morsel['secure'])
            if samesite == 'none' and not secure:
                continue  # browsers reject SameSite=None without Secure
            key = (name, morsel['path'] or '/')
            if morsel['max-age'] in ('0', 0) or (morsel['expires'] and morsel['expires'].startswith('Thu, 01 Jan 1970')):
                self.jar.pop(key, None)
                continue
            self.jar[key] = Cookie(name, morsel.value, morsel['path'] or '/', secure, samesite, bool(morsel['httponly']), self.host)

    def request(self, method, url, data=None, initiator_site=None, **extra):
        """One request as the browser sends it. `initiator_site` is the site of the page that causes it (None: the user typed it)."""
        parts = urlsplit(url)
        path = parts.path + (f'?{parts.query}' if parts.query else '')
        client = Client(raise_request_exception=False)
        for name, value in self.cookies_for(parts.path, method, initiator_site).items():
            client.cookies[name] = value
        call = getattr(client, method.lower())
        kwargs = dict(secure=True, HTTP_HOST=self.host, **extra)
        if data is not None:
            kwargs['data'] = data
        if method == 'POST':
            kwargs['HTTP_ORIGIN'] = initiator_site or self.site
        sent = sorted(self.cookies_for(parts.path, method, initiator_site))
        response = call(path, **kwargs)
        self.store(response)
        self.log.append((method, parts.path, initiator_site, sent))
        return response

    def get(self, url, initiator_site=None, **extra):
        return self.request('GET', url, initiator_site=initiator_site, **extra)

    def post(self, url, data, initiator_site=None, **extra):
        return self.request('POST', url, data=data, initiator_site=initiator_site, **extra)

    def follow(self, response, initiator_site=None):
        """Follow a redirect inside this site. After a cross-site request the redirected GET is still a cross-site navigation."""
        assert response.status_code in (301, 302, 303), response.status_code
        location = response['Location']
        if location.startswith('/'):
            location = self.site + location
        return self.get(location, initiator_site=initiator_site)


def form_fields(html):
    return dict(re.findall(r'name="([^"]+)" value="([^"]*)"', html))
