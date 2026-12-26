# Copyright (c) 2016 Ansible, Inc.
# All Rights Reserved.

import socket
import time
import ssl
import logging

from django.utils.encoding import smart_str
from django.utils.translation import gettext_lazy as _

from awx.main.notifications.base import AWXBaseEmailBackend, send_timeout
from awx.main.notifications.custom_notification_base import CustomNotificationBase

logger = logging.getLogger('awx.main.notifications.irc_backend')


def _irc():
    """
    Prime the real jaraco namespace before importing irc.* so that
    setuptools' vendored 'setuptools._vendor.jaraco' doesn't shadow
    external 'jaraco.*' packages (e.g., jaraco.stream).
    """
    import jaraco.stream  # ensure the namespace package is established  # noqa: F401
    import irc.client as irc_client
    import irc.connection as irc_connection

    return irc_client, irc_connection


class IrcBackend(AWXBaseEmailBackend, CustomNotificationBase):
    init_parameters = {
        "server": {"label": "IRC Server Address", "type": "string"},
        "port": {"label": "IRC Server Port", "type": "int"},
        "nickname": {"label": "IRC Nick", "type": "string"},
        "password": {"label": "IRC Server Password", "type": "password"},
        "use_ssl": {"label": "SSL Connection", "type": "bool"},
        "targets": {"label": "Destination Channels or Users", "type": "list"},
    }
    recipient_parameter = "targets"
    sender_parameter = None

    def __init__(self, server, port, nickname, password, use_ssl, fail_silently=False, **kwargs):
        super(IrcBackend, self).__init__(fail_silently=fail_silently)
        self.server = server
        self.port = port
        self.nickname = nickname
        self.password = password if password != "" else None
        self.use_ssl = use_ssl
        self.connection = None
        self.deadline = None  # the whole send (connect, welcome and delivery) has the time of NOTIFICATION_SEND_TIMEOUT

    def _wrap_socket(self, sock):
        # ssl.wrap_socket was removed in Python 3.12. It never verified the certificate (CERT_NONE, no host name check),
        # so the same is kept here: IRC servers often use a self-signed certificate and there is no setting for a CA.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        return context.wrap_socket(sock, server_hostname=self.server)

    def _connect(self, server_address):
        # irc.connection.Factory has no timeout, so a server that accepts the connection and then says nothing
        # (or never finishes the TLS handshake) would block the worker for ever
        remaining = send_timeout() if self.deadline is None else max(self.deadline - time.monotonic(), 0.1)
        sock = socket.create_connection(server_address, timeout=remaining)
        if self.use_ssl:
            try:
                return self._wrap_socket(sock)
            except BaseException:
                sock.close()
                raise
        return sock

    def open(self):
        if self.connection is not None:
            return False

        irc_client, _unused = _irc()

        try:
            self.reactor = irc_client.Reactor()
            self.connection = self.reactor.server().connect(
                self.server,
                self.port,
                self.nickname,
                password=self.password,
                connect_factory=self._connect,
            )
        except irc_client.ServerConnectionError as e:
            logger.error(smart_str(_("Exception connecting to irc server: {}").format(e)))
            if not self.fail_silently:
                raise
        return True

    def close(self):
        if self.connection is None:
            return
        self.connection = None

    def on_connect(self, connection, event):
        irc_client, _ = _irc()
        for c in self.channels:
            if irc_client.is_channel(c):
                connection.join(c)
            else:
                for m in self.channels[c]:
                    connection.privmsg(c, m.subject)
                self.channels_sent += 1

    def on_join(self, connection, event):
        for m in self.channels[event.target]:
            connection.privmsg(event.target, m.subject)
        self.channels_sent += 1

    def send_messages(self, messages):
        self.deadline = time.monotonic() + send_timeout()
        if self.connection is None:
            self.open()
        if self.connection is None:
            return 0
        self.channels = {}
        self.channels_sent = 0
        for m in messages:
            for r in m.recipients():
                if r not in self.channels:
                    self.channels[r] = []
                self.channels[r].append(m)
        self.connection.add_global_handler("welcome", self.on_connect)
        self.connection.add_global_handler("join", self.on_join)
        while self.channels_sent < len(self.channels) and time.monotonic() < self.deadline:
            self.reactor.process_once(0.1)
        self.reactor.disconnect_all()
        if self.channels_sent < len(self.channels) and not self.fail_silently:
            raise Exception(
                smart_str(
                    _("IRC notification was not delivered to {} of {} targets: the server did not accept it in time").format(
                        len(self.channels) - self.channels_sent, len(self.channels)
                    )
                )
            )
        return self.channels_sent
