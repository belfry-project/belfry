import io
import os
import zipfile
from base64 import b64encode

import pytest

from awx.main.utils.runner_streaming import UnsafeArchive, safe_unstream_dir


def make_stream(entries):
    """entries: (name, content, is_symlink)"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as archive:
        for name, content, is_link in entries:
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = ((0o777 | 0o120000) if is_link else 0o644) << 16
            archive.writestr(info, content)
    data = buf.getvalue()
    return io.BytesIO(b64encode(data)), len(data)


@pytest.fixture
def dirs(tmp_path):
    target = tmp_path / 'private' / 'artifacts' / '7'
    target.mkdir(parents=True)
    outside = tmp_path / 'outside'
    outside.mkdir()
    return target, outside


def test_regular_files_and_inner_links_are_extracted(dirs):
    target, _ = dirs
    stream, length = make_stream([('sub/a.txt', 'a', False), ('job_events/1', '{}', False), ('alias', 'sub/a.txt', True), ('sub/up', '../sub/a.txt', True)])
    safe_unstream_dir(stream, length, str(target))
    assert (target / 'sub' / 'a.txt').read_text() == 'a'
    assert os.readlink(target / 'alias') == 'sub/a.txt'
    assert (target / 'alias').read_text() == 'a'


def test_write_through_a_link_is_refused_and_nothing_is_written(dirs):
    target, outside = dirs
    stream, length = make_stream([('harmless.txt', 'x', False), ('lnk', str(outside), True), ('lnk/pwned.txt', 'written outside', False)])
    with pytest.raises(UnsafeArchive):
        safe_unstream_dir(stream, length, str(target))
    assert os.listdir(outside) == []
    assert os.listdir(target) == []


def test_relative_link_out_is_refused(dirs):
    target, outside = dirs
    stream, length = make_stream([('lnk', '../../../outside', True), ('lnk/pwned.txt', 'x', False)])
    with pytest.raises(UnsafeArchive):
        safe_unstream_dir(stream, length, str(target))
    assert os.listdir(outside) == []


def test_link_that_is_already_on_disk_is_not_followed(dirs):
    target, outside = dirs
    os.symlink(outside, target / 'existing')
    stream, length = make_stream([('existing/pwned.txt', 'x', False)])
    with pytest.raises(UnsafeArchive):
        safe_unstream_dir(stream, length, str(target))
    assert os.listdir(outside) == []


def test_path_traversal_entry_is_refused(dirs):
    target, outside = dirs
    stream, length = make_stream([('../../../outside/x.txt', 'x', False)])
    with pytest.raises(UnsafeArchive):
        safe_unstream_dir(stream, length, str(target))
    assert os.listdir(outside) == []


def test_receptor_module_installs_the_safe_version():
    import ansible_runner.streaming
    from awx.main.tasks import receptor  # noqa: F401

    assert ansible_runner.streaming.unstream_dir is safe_unstream_dir
