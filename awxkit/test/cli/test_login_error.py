import sys
from unittest.mock import patch

import pytest

from awxkit.cli import CLI, run
from awxkit.exceptions import Unauthorized


def test_wrong_password_gives_one_clear_line(capsys):
    with patch.object(CLI, 'connect', side_effect=Unauthorized(type('R', (), {'status_code': 401, 'text': '', 'headers': {}, 'json': lambda self: {}})())):
        with pytest.raises(SystemExit) as stop:
            run(stderr=sys.stderr, argv=['awx', 'users', 'list'])
    out, err = capsys.readouterr()
    assert stop.value.code == 1
    assert 'usage:' not in out + err
    assert len(err.strip().splitlines()) == 1 and 'username or password is wrong' in err
