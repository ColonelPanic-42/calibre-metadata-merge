"""Run pytest inside calibre-debug, with pytest supplied through PYTEST_PYTHONPATH."""

import os
import sys


extra_paths = [path for path in os.environ.get('PYTEST_PYTHONPATH', '').split(os.pathsep) if path]
sys.path[:0] = extra_paths

try:
    import pytest
except ModuleNotFoundError as err:
    raise SystemExit(
        'pytest is not importable inside calibre-debug; install it into a directory and set '
        'PYTEST_PYTHONPATH to that directory'
    ) from err

raise SystemExit(pytest.main(sys.argv[1:]))
