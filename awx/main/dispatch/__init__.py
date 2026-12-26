import logging
import os
import psycopg
import select
from copy import deepcopy

from contextlib import contextmanager

from awx.settings.application_name import get_application_name

from django.conf import settings
from django.db import connection as pg_connection

logger = logging.getLogger('awx.main.dispatch')

NOT_READY = ([], [], [])


def get_local_queuename():
    return settings.CLUSTER_HOST_ID


def get_task_queuename():
    if os.getenv('AWX_COMPONENT') != 'web':
        return settings.CLUSTER_HOST_ID

    from awx.main.models.ha import Instance

    candidates = Instance.objects.filter(node_type__in=(Instance.Types.CONTROL, Instance.Types.HYBRID), enabled=True)
    random_task_instance = candidates.filter(node_state=Instance.States.READY).only('hostname').order_by('?').first()

    if random_task_instance is None:
        # Right after an installation or a restart the web pod is ready before the task pod has registered its instance (or before
        # its first heartbeat). Failing here ended the request that asked for background work (creating a host or a project) with an
        # error after the object was saved. Use an instance that is registered but not ready yet, which is the one that starts
        # listening first. Without any instance the work is addressed to this node: nobody picks it up, but the periodic task
        # manager and the next change of the inventory do the follow-up work as soon as an instance is ready.
        random_task_instance = candidates.filter(node_state__in=(Instance.States.INSTALLED, Instance.States.UNAVAILABLE)).only('hostname').order_by('?').first()
        if random_task_instance is None:
            logger.warning('No task instances are READY and Enabled, the background work is not picked up until one is.')
            return settings.CLUSTER_HOST_ID
        logger.warning('No task instance is READY and Enabled, using %s which is not ready yet.', random_task_instance.hostname)

    return random_task_instance.hostname


def task_pod_is_listening(queue=None, timeout=5.0, attempts=2):
    """Ask over the dispatcher control channel (with a reply) whether a task pod listens on this queue.

    Used before work is started that cannot be repeated afterwards. A task pod that is busy but healthy answers within a
    moment (the control message is not queued behind jobs), so the time limit is generous and the question is asked a second time
    before the answer is no. When the question itself fails, the answer is no.

    The question goes over a connection of its own (autocommit, closed at the end of each question), never over the connection
    of the web request: PostgreSQL delivers a NOTIFY and starts a LISTEN only when the transaction ends, and a web request is one
    transaction, so the question would never be delivered before the time limit.
    """
    from dispatcherd.control import Control
    from ansible_base.lib.utils.db import get_pg_notify_params

    queue = queue or get_task_queuename()
    for attempt in range(attempts):
        try:
            ctl = Control('pg_notify', {'config': get_pg_notify_params(), 'default_publish_channel': queue}, queue=queue)
            if ctl.control_with_reply('alive', expected_replies=1, timeout=timeout):
                return True
        except Exception:
            logger.exception(f'Asking whether a task pod listens on {queue} failed (attempt {attempt + 1})')
    logger.warning(f'No task pod answered on {queue}')
    return False


class PubSub(object):
    def __init__(self, conn, select_timeout=None):
        self.conn = conn
        if select_timeout is None:
            self.select_timeout = 5
        else:
            self.select_timeout = select_timeout

    def listen(self, channel):
        with self.conn.cursor() as cur:
            cur.execute('LISTEN "%s";' % channel)

    def unlisten(self, channel):
        with self.conn.cursor() as cur:
            cur.execute('UNLISTEN "%s";' % channel)

    def notify(self, channel, payload):
        with self.conn.cursor() as cur:
            cur.execute('SELECT pg_notify(%s, %s);', (channel, payload))

    @staticmethod
    def current_notifies(conn):
        """
        Altered version of .notifies method from psycopg library
        This removes the outer while True loop so that we only process
        queued notifications
        """
        with conn.lock:
            try:
                ns = conn.wait(psycopg.generators.notifies(conn.pgconn))
            except psycopg.errors._NO_TRACEBACK as ex:
                raise ex.with_traceback(None)
        for pgn in ns:
            enc = conn.pgconn._encoding
            n = psycopg.connection.Notify(pgn.relname.decode(enc), pgn.extra.decode(enc), pgn.be_pid)
            yield n

    def events(self):
        if not self.conn.autocommit:
            raise RuntimeError('Listening for events can only be done in autocommit mode')

        while True:
            if select.select([self.conn], [], [], self.select_timeout) == NOT_READY:
                yield None
            else:
                notification_generator = self.current_notifies(self.conn)
                for notification in notification_generator:
                    yield notification

    def close(self):
        self.conn.close()


def create_listener_connection():
    conf = deepcopy(settings.DATABASES['default'])
    conf['OPTIONS'] = deepcopy(conf.get('OPTIONS', {}))
    # Modify the application name to distinguish from other connections the process might use
    conf['OPTIONS']['application_name'] = get_application_name(settings.CLUSTER_HOST_ID, function='listener')

    # Apply overrides specifically for the listener connection
    for k, v in settings.LISTENER_DATABASES.get('default', {}).items():
        if k != 'OPTIONS':
            conf[k] = v
    for k, v in settings.LISTENER_DATABASES.get('default', {}).get('OPTIONS', {}).items():
        conf['OPTIONS'][k] = v

    # Allow password-less authentication
    if 'PASSWORD' in conf:
        conf['OPTIONS']['password'] = conf.pop('PASSWORD')

    connection_data = f"dbname={conf['NAME']} host={conf['HOST']} user={conf['USER']} port={conf['PORT']}"
    return psycopg.connect(connection_data, autocommit=True, **conf['OPTIONS'])


@contextmanager
def pg_bus_conn(new_connection=False, select_timeout=None):
    '''
    Any listeners probably want to establish a new database connection,
    separate from the Django connection used for queries, because that will prevent
    losing connection to the channel whenever a .close() happens.

    Any publishers probably want to use the existing connection
    so that messages follow postgres transaction rules
    https://www.postgresql.org/docs/current/sql-notify.html
    '''

    if new_connection:
        conn = create_listener_connection()
    else:
        if pg_connection.connection is None:
            pg_connection.connect()
        if pg_connection.connection is None:
            raise RuntimeError('Unexpectedly could not connect to postgres for pg_notify actions')
        conn = pg_connection.connection

    pubsub = PubSub(conn, select_timeout=select_timeout)
    yield pubsub
    if new_connection:
        conn.close()
