# Copyright (c) 2016 Ansible, Inc.
# All Rights Reserved.

import logging

from twilio.base.exceptions import TwilioException, TwilioRestException
from twilio.http.http_client import TwilioHttpClient
from twilio.rest import Client

from django.utils.encoding import smart_str
from django.utils.translation import gettext_lazy as _

from awx.main.notifications.base import AWXBaseEmailBackend, describe_request_error, send_timeout
from awx.main.notifications.custom_notification_base import CustomNotificationBase

logger = logging.getLogger('awx.main.notifications.twilio_backend')


class TwilioBackend(AWXBaseEmailBackend, CustomNotificationBase):
    init_parameters = {
        "account_sid": {"label": "Account SID", "type": "string"},
        "account_token": {"label": "Account Token", "type": "password"},
        "from_number": {"label": "Source Phone Number", "type": "string"},
        "to_numbers": {"label": "Destination SMS Numbers", "type": "list"},
    }
    recipient_parameter = "to_numbers"
    sender_parameter = "from_number"

    def __init__(self, account_sid, account_token, fail_silently=False, **kwargs):
        super(TwilioBackend, self).__init__(fail_silently=fail_silently)
        self.account_sid = account_sid
        self.account_token = account_token

    @staticmethod
    def _describe_error(e):
        # The text of the library errors can hold the request URL, which has the account SID in it
        if isinstance(e, TwilioRestException):
            return 'Twilio answered with status {}{}'.format(e.status, ' (code {})'.format(e.code) if e.code else '')
        if isinstance(e, TwilioException):
            return 'Twilio library error ({})'.format(type(e).__name__)
        return 'the connection to Twilio failed: ' + describe_request_error(e)

    def send_messages(self, messages):
        sent_messages = 0
        try:
            connection = Client(self.account_sid, self.account_token, http_client=TwilioHttpClient(timeout=send_timeout()))
        except Exception as e:
            err = smart_str(_("Exception connecting to Twilio: {}").format(self._describe_error(e)))
            logger.error(err)
            if not self.fail_silently:
                raise Exception(err) from None
            return sent_messages

        for m in messages:
            errors = []
            for dest in m.to:
                try:
                    logger.debug(smart_str(_("FROM: {} / TO: {}").format(m.from_email, dest)))
                    connection.messages.create(to=dest, from_=m.from_email, body=m.subject)
                    sent_messages += 1
                except Exception as e:
                    err = self._describe_error(e)
                    logger.error(smart_str(_("Exception sending messages: {}").format(err)))
                    errors.append(err)
            if not self.fail_silently and errors:
                raise Exception(smart_str(_("Error sending Twilio notification: {}").format('; '.join(sorted(set(errors))))))
        return sent_messages
