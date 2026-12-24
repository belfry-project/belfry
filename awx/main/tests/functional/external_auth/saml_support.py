"""Driving a SAML login through the browser model."""

from urllib.parse import urlsplit

from awx.main.tests.functional.external_auth.fake_saml_idp import IDP_SITE, Browser

ATTRIBUTES = {
    'username': ['alice'],
    'email': ['alice@example.com'],
    'firstName': ['Alice'],
    'lastName': ['Example'],
    'groups': ['belfry-admins'],
}


def start(browser, authenticator, idp, next_url=None):
    url = f'/api/social/login/{authenticator.slug}/'
    if next_url:
        url += f'?next={next_url}'
    response = browser.get(url)
    assert response.status_code == 302, response.content
    return response, idp.read_request(response['Location'])


def acs_path(request):
    return urlsplit(request['acs']).path


def post_response(browser, request, idp, tree, **extra):
    """What the browser does with the form of the identity provider: POST it to the ACS URL, a cross-site request."""
    return browser.post(acs_path(request), idp.post_data(request, tree), initiator_site=IDP_SITE, **extra)


def login(browser, authenticator, idp, *, next_url=None, sign='assertion', attributes=None, name_id='user-1', **options):
    """Full round trip. Returns (response of the callback, request, tree)."""
    _, request = start(browser, authenticator, idp, next_url)
    options.setdefault('attributes', ATTRIBUTES if attributes is None else attributes)
    tree = idp.signed_response(request, sign=sign, subject=name_id, **options)
    return post_response(browser, request, idp, tree), request, tree


def new_browser():
    return Browser()
