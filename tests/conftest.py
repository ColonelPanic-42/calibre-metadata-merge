"""Pytest category collection helpers.

Calibre-marked modules cannot be imported outside calibre-debug. Marker selection
alone happens too late because pytest imports modules while collecting them, so
`pytest_ignore_collect` inspects each module's static `pytestmark` assignment.
"""

import ast
import importlib.util
from pathlib import Path

import pytest


CATEGORY_MARKS = {'pure', 'calibre'}


def marker_categories(path):
    try:
        tree = ast.parse(path.read_bytes())
    except (OSError, SyntaxError):
        return set()
    categories = set()
    for node in tree.body:
        value = targets = None
        if isinstance(node, ast.Assign):
            targets = node.targets
            value = node.value
        elif isinstance(node, ast.AnnAssign):
            targets = (node.target,)
            value = node.value
        if value is None or not any(isinstance(target, ast.Name) and target.id == 'pytestmark' for target in targets):
            continue
        categories.update(part.attr for part in ast.walk(value)
                          if isinstance(part, ast.Attribute) and part.attr in CATEGORY_MARKS)
    return categories


def calibre_available():
    try:
        return importlib.util.find_spec('qt.core') is not None
    except Exception:
        return False


def has_bare_assert(path):
    try:
        tree = ast.parse(path.read_bytes())
    except (OSError, SyntaxError):
        return False
    return any(isinstance(node, ast.Assert) for node in ast.walk(tree))


def pytest_ignore_collect(collection_path, config):
    path = Path(str(collection_path))
    if path.suffix != '.py' or not path.name.startswith('test_'):
        return None
    categories = marker_categories(path)
    if 'calibre' not in categories:
        return None
    if has_bare_assert(path):
        raise pytest.UsageError(
            f'{path.name}: calibre-category tests must use unittest assertion methods; '
            "calibre-debug runs Python optimized, so bare assert statements do not execute"
        )
    if not calibre_available():
        return True
    return None


@pytest.fixture(scope='session', autouse=True)
def calibre_application(request):
    if not any(item.get_closest_marker('calibre') for item in request.session.items):
        yield None
        return
    from calibre.gui2 import Application
    from qt.core import QApplication

    yield QApplication.instance() or Application([])
