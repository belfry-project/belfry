"""A fake OpenID Connect provider that signs real JWTs. Used by the tests of awx.external_auth.

It replaces `requests.request` (which social-core uses for discovery, token, userinfo and key requests), so the code under
test runs unchanged: real signature checks, real nonce, state and PKCE handling.
"""

import json
import time
import uuid
from contextlib import contextmanager
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm


class FakeResponse:
    def __init__(self, status=200, body=None, content_type='application/json'):
        self.status_code = status
        self._body = body
        self.headers = {'Content-Type': content_type}
        self.text = json.dumps(body) if not isinstance(body, str) else body
        self.content = self.text.encode()
        self.ok = status < 400
        self.reason = 'x'
        self.url = ''

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(f'{self.status_code}', response=self)


class FakeIdP:
    def __init__(self, issuer='https://idp.example.com', client_id='belfry-client', client_secret='s3cret', alg='RS256'):
        self.issuer = issuer
        self.client_id = client_id
        self.client_secret = client_secret
        self.alg = alg
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = 'key-1'
        self.other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.codes = {}
        self.down = False
        self.calls = []
        self.userinfo = {}
        self.userinfo_enabled = True
        self.discovery_issuer = None  # override to test a mismatching discovery document
        self.token_endpoint = None  # override to advertise another token endpoint
        self.expect_assertion = None  # if set: the token endpoint accepts only this client_assertion and no client_secret
        self.token_redirect = False  # the token endpoint answers 307
        self.token_requests = []  # (url, kwargs) of every token request, as sent

    # --- endpoints ------------------------------------------------------------------------------------------------
    @property
    def authorization_endpoint(self):
        return f'{self.issuer}/authorize'

    def discovery(self):
        doc = {
            'issuer': self.discovery_issuer or self.issuer,
            'authorization_endpoint': self.authorization_endpoint,
            'token_endpoint': self.token_endpoint or f'{self.issuer}/token',
            'jwks_uri': f'{self.issuer}/keys',
            'token_endpoint_auth_methods_supported': ['client_secret_post'],
        }
        if self.userinfo_enabled:
            doc['userinfo_endpoint'] = f'{self.issuer}/userinfo'
        return doc

    def jwks(self):
        jwk = json.loads(RSAAlgorithm.to_jwk(self.key.public_key()))
        jwk.update(kid=self.kid, alg=self.alg, use='sig')
        return {'keys': [jwk]}

    # --- tokens ---------------------------------------------------------------------------------------------------
    def base_claims(self, sub='user-1', **extra):
        now = int(time.time())
        claims = {
            'iss': self.issuer,
            'aud': self.client_id,
            'sub': sub,
            'iat': now,
            'nbf': now - 5,
            'exp': now + 300,
            'preferred_username': 'alice',
            'email': 'alice@example.com',
            'email_verified': True,
            'name': 'Alice Example',
        }
        claims.update(extra)
        return {k: v for k, v in claims.items() if v is not None}

    def sign(self, claims, key=None, alg=None, kid=None, headers=None):
        hdr = {'kid': kid or self.kid}
        hdr.update(headers or {})
        return jwt.encode(claims, key or self.key, algorithm=alg or self.alg, headers=hdr)

    def prepare(self, claims=None, sub='user-1', token_overrides=None, sign_key=None, userinfo=None, **claim_overrides):
        """Register what the next token request will return. Returns the authorization code.

        `claims` replaces the claims completely; `claim_overrides` are merged into the default ones (None removes a claim).
        The nonce is filled in at token time from the authorization request.
        """
        code = uuid.uuid4().hex
        self.codes[code] = dict(
            claims=claims if claims is not None else self.base_claims(sub, **claim_overrides),
            overrides=token_overrides or {},
            sign_key=sign_key,
            userinfo=userinfo,
            sub=sub,
        )
        return code

    # --- the requests.request replacement ---------------------------------------------------------------------------
    def request(self, method, url, **kwargs):
        self.calls.append((method, url))
        if self.down:
            import requests

            raise requests.ConnectionError('provider down')
        path = urlsplit(url).path
        if path.endswith('/.well-known/openid-configuration'):
            return FakeResponse(body=self.discovery())
        if path.endswith('/keys'):
            return FakeResponse(body=self.jwks())
        if path.endswith('/token'):
            data = kwargs.get('data') or {}
            self.token_requests.append((url, kwargs))
            if self.token_redirect:
                return FakeResponse(307, {})
            if self.expect_assertion is not None and (data.get('client_assertion') != self.expect_assertion or 'client_secret' in data or kwargs.get('auth')):
                return FakeResponse(401, {'error': 'invalid_client'})
            entry = self.codes.pop(data.get('code'), None)
            if entry is None:
                return FakeResponse(400, {'error': 'invalid_grant'})
            claims = dict(entry['claims'])
            if 'nonce' not in claims and not entry['overrides'].get('no_nonce'):
                claims['nonce'] = self.pending_nonce
            claims.update(entry['overrides'].get('claims', {}))
            if entry['overrides'].get('drop_nonce'):
                claims.pop('nonce', None)
            id_token = self.sign(claims, key=entry['sign_key'])
            self.last_userinfo = entry['userinfo']
            self.last_sub = claims.get('sub', entry['sub'])
            self.last_token_request = data
            return FakeResponse(body={'access_token': 'at-' + uuid.uuid4().hex, 'token_type': 'Bearer', 'expires_in': 300, 'id_token': id_token})
        if path.endswith('/userinfo'):
            info = dict(self.last_userinfo if self.last_userinfo is not None else {})
            info.setdefault('sub', getattr(self, 'last_sub', 'user-1'))
            return FakeResponse(body=info)
        return FakeResponse(404, {'error': 'not found'})

    @contextmanager
    def installed(self):
        with mock.patch('requests.request', side_effect=self.request), mock.patch('requests.sessions.Session.request', autospec=True) as sess:
            sess.side_effect = lambda _self, method, url, **kw: self.request(method, url, **kw)
            yield self

    # --- driving a login through the Django test client ---------------------------------------------------------------
    def start(self, client, authenticator, next_url=None):
        url = f'/api/social/login/{authenticator.slug}/'
        if next_url:
            url += f'?next={next_url}'
        resp = client.get(url)
        return resp

    def login(self, client, authenticator, next_url=None, state_override=None, **prepare_kwargs):
        """Full round trip. Returns the response of the callback."""
        resp = self.start(client, authenticator, next_url)
        assert resp.status_code == 302, resp.content
        params = {k: v[0] for k, v in parse_qs(urlsplit(resp['Location']).query).items()}
        assert resp['Location'].startswith(self.authorization_endpoint), resp['Location']
        self.pending_nonce = params['nonce']
        self.last_authorization_request = params
        code = self.prepare(**prepare_kwargs)
        return client.get(f'/api/social/complete/{authenticator.slug}/', {'code': code, 'state': state_override or params['state']})
