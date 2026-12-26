# Copyright (c) 2016 Ansible, Inc.
# All Rights Reserved.

import logging
import requests
from requests.exceptions import RequestException
import json

from django.utils.encoding import smart_str
from django.utils.translation import gettext_lazy as _

from awx.main.notifications.base import AWXBaseEmailBackend, describe_request_error, request_timeout
from awx.main.utils import get_awx_http_client_headers
from awx.main.notifications.custom_notification_base import CustomNotificationBase
from awx.main.notifications.url_validation import SSRFBlockedError, check_destination, pinned_to

logger = logging.getLogger('awx.main.notifications.rocketchat_backend')


class RocketChatBackend(AWXBaseEmailBackend, CustomNotificationBase):
    init_parameters = {"rocketchat_url": {"label": "Target URL", "type": "string"}, "rocketchat_no_verify_ssl": {"label": "Verify SSL", "type": "bool"}}
    recipient_parameter = "rocketchat_url"
    sender_parameter = None

    def __init__(self, rocketchat_no_verify_ssl=False, rocketchat_username=None, rocketchat_icon_url=None, fail_silently=False, **kwargs):
        super(RocketChatBackend, self).__init__(fail_silently=fail_silently)
        self.rocketchat_no_verify_ssl = rocketchat_no_verify_ssl
        self.rocketchat_username = rocketchat_username
        self.rocketchat_icon_url = rocketchat_icon_url

    def format_body(self, body):
        return body

    def send_messages(self, messages):
        sent_messages = 0
        for m in messages:
            payload = {"text": m.subject}
            for opt, optval in {'rocketchat_icon_url': 'icon_url', 'rocketchat_username': 'username'}.items():
                optvalue = getattr(self, opt)
                if optvalue is not None:
                    payload[optval] = optvalue.strip()

            url = "{}".format(m.recipients()[0])
            try:
                destination = check_destination(url)
            except SSRFBlockedError as e:
                logger.error(str(e))
                if not self.fail_silently:
                    raise Exception(str(e))
                continue

            try:
                with pinned_to(destination):
                    r = requests.post(
                        url,
                        data=json.dumps(payload),
                        headers=get_awx_http_client_headers(),
                        verify=(not self.rocketchat_no_verify_ssl),
                        allow_redirects=False,
                        timeout=request_timeout(),
                        stream=True,
                    )
            except RequestException as e:
                err = smart_str(_("Error sending notification rocket.chat: {}").format(describe_request_error(e)))
                logger.error(err)
                if not self.fail_silently:
                    raise Exception(err) from None
                continue
            r.close()

            if r.status_code < 200 or r.status_code >= 300:
                logger.error(smart_str(_("Error sending notification rocket.chat: {}").format(r.status_code)))
                if not self.fail_silently:
                    raise Exception(smart_str(_("Error sending notification rocket.chat: {}").format(r.status_code)))
                continue
            sent_messages += 1
        return sent_messages
