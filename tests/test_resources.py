import ntpath
import posixpath

import pytest

from support import module

pytestmark = pytest.mark.pure

resources = module('resources')

BOOK = '/lib/Martha Wells/All Systems Red (1)'


def allowed(url, book=BOOK, pathmod=posixpath):
    return resources.book_image_path(url, book, pathmod)


def test_relative_and_absolute_paths_inside_the_book_folder_are_allowed():
    assert allowed('art.png') == BOOK + '/art.png'
    assert allowed('./images/../art.png') == BOOK + '/art.png'
    assert allowed('images/art%20one.png') == BOOK + '/images/art one.png'
    assert allowed(BOOK + '/art.png') == BOOK + '/art.png'
    assert allowed('file:///lib/Martha%20Wells/All%20Systems%20Red%20(1)/art.png') == BOOK + '/art.png'


def test_dot_dot_and_sibling_prefix_escapes_are_blocked():
    for url in ('../art.png', '../../../etc/passwd', 'images/../../x.png', '/etc/passwd',
                '/lib/Martha Wells/All Systems Red (1)x/art.png', '%2E%2E/art.png', '.', ''):
        assert allowed(url) is None, url


def test_network_shares_and_file_hosts_are_blocked():
    for url in ('//server/share/x.png', '\\\\server\\share\\x.png', 'file://server/share/x.png',
                'file:////server/share/x.png', 'file://localhost' + BOOK + '/art.png',
                '%5C%5Cserver%5Cshare%5Cx.png', '%2F%2Fserver/share/x.png', 'images\\x.png',
                'file:art.png'):
        assert allowed(url) is None, url


def test_remote_and_other_schemes_are_blocked():
    for url in ('https://example.com/x.png', 'http://127.0.0.1/x.png', 'ftp://h/x.png',
                'data:image/png;base64,AAAA', 'smb://server/share/x.png', 'javascript:x'):
        assert allowed(url) is None, url


def test_no_book_folder_blocks_everything():
    assert resources.book_image_path('art.png', None) is None
    assert resources.book_image_path('art.png', 'relative/dir') is None


def test_windows_paths():
    book = 'C:\\Library\\Martha Wells\\All Systems Red (1)'
    def win(url):
        return allowed(url, book, ntpath)
    assert win('art.png') == book + '\\art.png'
    assert win('file:///C:/Library/Martha%20Wells/All%20Systems%20Red%20(1)/art.png') == book + '\\art.png'
    assert win('file:///c:/library/martha wells/all systems red (1)/art.png') is not None
    assert win('C:/Library/Martha Wells/All Systems Red (1)/art.png') == book + '\\art.png'
    for url in ('file:///D:/art.png', 'D:/x.png', '/Library/x.png', '../x.png', '//server/share/x.png',
                'file://server/share/x.png', '\\\\?\\C:\\x.png', 'C:\\Library\\x.png'):
        assert win(url) is None, url
