"""Which comment images may be loaded. Pure: imports nothing from Calibre or Qt.

Comments come from metadata sources, so an image reference is loaded only when
it names a file inside the current book's own library folder. Everything here
is lexical and never touches the filesystem: network shares, `file://host/`
URLs, remote URLs and paths outside the folder are rejected before anything
could open them (on Windows, even resolving a UNC path can contact the server).
"""

import os
import posixpath
import re
from urllib.parse import unquote, urlsplit

DRIVE = re.compile(r'^/?[A-Za-z]:[/\\]')


def inside(path, folder, pathmod=os.path):
    """True if `path` is `folder` or below it. Both must be absolute and normalised."""
    path, folder = pathmod.normcase(path), pathmod.normcase(folder)
    try:
        return pathmod.commonpath((path, folder)) == folder
    except ValueError:  # different drives, or mixed absolute and relative
        return False


def book_image_path(url, book_dir, pathmod=os.path):
    """Normalised absolute path that `url` names inside `book_dir`, else None."""
    if not url or not book_dir or not pathmod.isabs(book_dir):
        return None
    if '\\' in url or url.startswith('//'):
        return None
    if DRIVE.match(url):  # a bare Windows path, C:/...
        scheme, netloc, path = '', '', url
    else:
        parts = urlsplit(url)
        scheme, netloc, path = parts.scheme.lower(), parts.netloc, parts.path
        if scheme not in ('', 'file') or netloc:
            return None
    path = unquote(path)
    if not path or '\\' in path or path.startswith('//') or '\0' in path:
        return None
    if DRIVE.match(path):
        path = path.lstrip('/')
    elif scheme == 'file' and not path.startswith('/'):
        return None
    if pathmod.sep == '\\' and path.startswith('/') and not DRIVE.match(path):
        return None  # rooted but driveless on Windows: some other drive's root
    folder = pathmod.normpath(book_dir)
    candidate = pathmod.normpath(pathmod.join(folder, path))
    return candidate if candidate != folder and inside(candidate, folder, pathmod) else None


def relative_resource_key(url):
    """Compare book-relative paths lexically without losing link queries or anchors."""
    folder = '/book'
    try:
        parts = urlsplit(url)
        path = unquote(parts.path)
        if parts.scheme or parts.netloc or path.startswith('/') or DRIVE.match(path):
            return None
        resolved = book_image_path(url, folder, posixpath)
    except ValueError:
        return None
    if resolved is not None:
        return posixpath.relpath(resolved, folder), parts.query, parts.fragment
