# Copyright (c) 2016 Ansible, Inc.
# All Rights Reserved.

import base64
import json
import logging
import time
from urllib.parse import urljoin, urlparse

import requests
from django.utils.translation import gettext_lazy as _
from requests.exceptions import RequestException

from awx.main.notifications.base import AWXBaseEmailBackend, describe_request_error, request_timeout, send_timeout
from awx.main.utils import get_awx_http_client_headers
from awx.main.notifications.custom_notification_base import CustomNotificationBase
from awx.main.notifications.url_validation import SSRFBlockedError, check_destination, pinned_to

logger = logging.getLogger('awx.main.notifications.webhook_backend')

# 301, 302, 307 and 308 are sent again to the new address, with the same method and body; 303 is followed with GET
FOLLOWED_REDIRECTS = (301, 302, 303, 307, 308)


class WebhookBackend(AWXBaseEmailBackend, CustomNotificationBase):
    MAX_RETRIES = 5

    init_parameters = {
        "url": {"label": "Target URL", "type": "string"},
        "http_method": {"label": "HTTP Method", "type": "string", "default": "POST"},
        "disable_ssl_verification": {"label": "Verify SSL", "type": "bool", "default": False},
        "username": {"label": "Username", "type": "string", "default": ""},
        "password": {"label": "Password", "type": "password", "default": ""},
        "headers": {"label": "HTTP Headers", "type": "object"},
    }
    recipient_parameter = "url"
    sender_parameter = None

    DEFAULT_BODY = "{{ job_metadata }}"
    default_messages = CustomNotificationBase.job_metadata_messages

    def __init__(self, http_method, headers, disable_ssl_verification=False, fail_silently=False, username=None, password=None, **kwargs):
        self.http_method = http_method
        self.disable_ssl_verification = disable_ssl_verification
        self.headers = headers
        self.username = username
        self.password = password
        super(WebhookBackend, self).__init__(fail_silently=fail_silently)

    def format_body(self, body):
        # expect body to be a string representing a dict
        if isinstance(body, str) and not body.strip():
            return {}  # an empty body is sent as an empty JSON object, on purpose
        try:
            potential_body = json.loads(body)
        except json.JSONDecodeError as e:
            # Not sent as {} and shown as successful: nobody would notice that the destination got nothing of the message.
            raise ValueError(
                _(
                    "The body of the webhook message is not valid JSON ({reason}). Look at the body template of this notification template. "
                    "A value that comes from the job and can hold quotes or other special characters must be written with the tojson filter, "
                    'for example {{"text": {{{{ job.name | tojson }}}}}} (without quotes around it).'
                ).format(reason=_('%(msg)s, line %(line)d column %(col)d') % {'msg': e.msg, 'line': e.lineno, 'col': e.colno})
            ) from None
        if isinstance(potential_body, dict):
            body = potential_body
        return body

    def send_messages(self, messages):
        sent_messages = 0
        if self.http_method.lower() not in ['put', 'post']:
            raise ValueError("HTTP method must be either 'POST' or 'PUT'.")
        chosen_method = getattr(requests, self.http_method.lower(), None)

        for m in messages:
            auth = None
            if self.username or self.password:
                auth = (self.username, self.password)

            # the constructor for EmailMessage - https://docs.djangoproject.com/en/4.1/_modules/django/core/mail/message will turn an empty dictionary to an empty string
            # sometimes an empty dict is intentional and we added this conditional to enforce that
            if not m.body:
                m.body = {}

            url = str(m.recipients()[0])
            data = json.dumps(m.body, ensure_ascii=False).encode('utf-8')
            headers = {**(get_awx_http_client_headers()), **(self.headers or {})}

            err = None

            try:
                destination = check_destination(url)
            except SSRFBlockedError as e:
                err = str(e)
                logger.error(err)
                if not self.fail_silently:
                    raise Exception(err)
                continue

            def _origin(value):
                parsed = urlparse(value)
                scheme = parsed.scheme.lower()
                port = parsed.port or {"http": 80, "https": 443}.get(scheme)
                return scheme, parsed.hostname, port

            original_origin = _origin(url)

            # the whole send, redirects included, has one budget; no new request starts after it
            deadline = time.monotonic() + send_timeout()
            resp = None
            method = chosen_method
            hop_data = data

            for retries in range(self.MAX_RETRIES):
                remaining = deadline - time.monotonic()
                if resp is not None and remaining <= 0:
                    err = "Error sending webhook notification: the destination did not answer in time"
                    resp.close()
                    resp = None
                    break
                if resp is not None:
                    resp.close()

                # Sometimes we hit redirect URLs. We must account for this. We still extract the redirect URL from the response headers and try again. Max retires == 5
                try:
                    with pinned_to(destination):  # the connection goes to the address that was checked
                        resp = method(
                            url=url,
                            auth=auth,
                            data=hop_data,
                            headers=headers,
                            verify=(not self.disable_ssl_verification),
                            allow_redirects=False,  # override default behaviour for redirects
                            timeout=request_timeout(remaining),
                            stream=True,  # only the status and the headers are used
                        )
                except RequestException as e:
                    err = f"Error sending webhook notification: {describe_request_error(e)}"
                    resp = None
                    break

                # 200 to 299 is success; anything else that is not a redirect that is followed is an error with its code
                if resp.status_code not in FOLLOWED_REDIRECTS:
                    break

                # convert the url to a base64 encoded string for safe logging
                url_log_safe = base64.b64encode(url.encode('UTF-8'))

                # get the next URL to try
                url_next = resp.headers.get("Location", None)
                url_next_log_safe = base64.b64encode(url_next.encode('UTF-8')) if url_next else b'None'

                # we've hit a redirect. extract the redirect URL out of the first response header and try again
                logger.warning(f"Received a {resp.status_code} from {url_log_safe}, trying to reach redirect url {url_next_log_safe}; attempt #{retries + 1}")

                if not url_next:
                    err = f"Webhook notification received a {resp.status_code} redirect to a blank URL from {url_log_safe}. Response headers={resp.headers}"
                    break

                # take the first redirect URL in the response header and try that; a relative address is relative to the one that answered
                url = urljoin(url, url_next)

                try:
                    destination = check_destination(url)
                except SSRFBlockedError as e:
                    err = str(e)
                    break

                if _origin(url) != original_origin:
                    logger.warning("Redirect changed origin; stripping credentials")
                    auth = None
                    headers = get_awx_http_client_headers()

                if resp.status_code == 303:
                    # "See Other": the destination took the message and points to a page to look at. That page is asked with GET, without the message.
                    method = requests.get
                    hop_data = None
                    headers = {name: value for name, value in headers.items() if name.lower() not in ('content-type', 'content-length')}
            else:
                # no break condition in the loop encountered; therefore we have hit the maximum number of retries
                err = f"Webhook notification max number of retries [{self.MAX_RETRIES}] exceeded. Failed to send webhook notification to {url_log_safe}"

            if err is None and resp is not None and not 200 <= resp.status_code <= 299:
                err = f"Error sending webhook notification: {resp.status_code}"
                if 300 <= resp.status_code <= 399:
                    err += " (a redirect that is not followed)"

            # log error message
            if err:
                logger.error(err)
                if not self.fail_silently:
                    raise Exception(err)

            if resp is None:
                continue
            resp.close()

            # no errors were encountered therefore we successfully sent off the notification webhook
            if 200 <= resp.status_code <= 299:
                logger.debug(f"Notification webhook successfully sent to {url}. Received {resp.status_code}")
                sent_messages += 1

        return sent_messages
