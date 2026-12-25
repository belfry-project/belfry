"""Extraction of the artifacts that a job sends back.

``safe_unstream_dir`` checks every entry and every link of the archive before anything is written: all of them must stay inside the
artifact directory. ``install()`` makes the process side of a job use it.
"""

import os
import stat
import tempfile
import time
import zipfile

from ansible_runner.utils.base64io import Base64IO


class UnsafeArchive(Exception):
    pass


def _inside(directory, path):
    directory = os.path.normpath(directory)
    path = os.path.normpath(path)
    return path == directory or path.startswith(directory + os.sep)


def check_archive(archive, target_directory):
    """Raise UnsafeArchive when an entry or a link would end up outside of target_directory. Nothing is written."""
    target_directory = os.path.abspath(target_directory)
    links = {}
    for info in archive.infolist():
        name = info.filename
        if os.path.isabs(name) or '\x00' in name:
            raise UnsafeArchive(f'unsafe path in archive: {name!r}')
        out_path = os.path.normpath(os.path.join(target_directory, name))
        if not _inside(target_directory, out_path):
            raise UnsafeArchive(f'path leaves the target directory: {name!r}')
        # an entry below a link that the archive created earlier: it must stay inside with the link resolved
        parent = os.path.dirname(out_path)
        for link_path, link_target in links.items():
            if _inside(link_path, parent):
                rest = os.path.relpath(out_path, link_path)
                if not _inside(target_directory, os.path.normpath(os.path.join(link_target, rest))):
                    raise UnsafeArchive(f'entry below a link leaves the target directory: {name!r}')
        if stat.S_ISLNK(info.external_attr >> 16):
            link_target = archive.read(info).decode('utf-8', errors='surrogateescape')
            resolved = os.path.normpath(os.path.join(os.path.dirname(out_path), link_target))
            if os.path.isabs(link_target) or not _inside(target_directory, resolved):
                raise UnsafeArchive(f'link leaves the target directory: {name!r}')
            links[out_path] = resolved


def safe_unstream_dir(stream, length, target_directory):
    # NOTE: caller needs to process exceptions
    with tempfile.NamedTemporaryFile() as tmp:
        with open(tmp.name, "wb") as target:
            with Base64IO(stream) as source:
                remaining = length
                chunk_size = 1024 * 1000  # 1 MB
                while remaining != 0:
                    chunk_size = min(chunk_size, remaining)
                    target.write(source.read(chunk_size))
                    remaining -= chunk_size

        with zipfile.ZipFile(tmp.name, "r") as archive:
            check_archive(archive, target_directory)
            real_target = os.path.realpath(target_directory)
            for info in archive.infolist():
                out_path = os.path.join(target_directory, info.filename)
                # links that are already on disk (from earlier archives of the same job) must not lead out either
                if not _inside(real_target, os.path.join(os.path.realpath(os.path.dirname(out_path)), os.path.basename(out_path))):
                    raise UnsafeArchive(f'entry resolves outside of the target directory: {info.filename!r}')

                perms = info.external_attr >> 16
                is_symlink = stat.filemode(perms)[:1] == 'l'
                if os.path.lexists(out_path):
                    if is_symlink or os.path.islink(out_path):
                        os.remove(out_path)
                    elif stat.S_ISFIFO(os.stat(out_path).st_mode):
                        # remove any pipes, as python hangs when attempting to open them
                        os.remove(out_path)
                        continue
                    elif os.path.isdir(out_path):
                        # the important directories were pre-created, do not try to change them
                        continue

                archive.extract(info.filename, path=target_directory)

                # keep the modification times: AWX uses them to find out whether new facts were written for a host
                date_time = time.mktime(info.date_time + (0, 0, -1))
                os.utime(out_path, times=(date_time, date_time))

                if is_symlink:
                    with open(out_path) as fd:
                        link = fd.read()
                    os.remove(out_path)
                    os.symlink(link, out_path)
                else:
                    os.chmod(out_path, perms)


def install():
    import ansible_runner.streaming

    ansible_runner.streaming.unstream_dir = safe_unstream_dir
