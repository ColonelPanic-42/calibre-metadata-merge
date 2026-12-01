"""Load working-tree modules as a package without importing the plugin wrapper."""

import importlib
from pathlib import Path
import sys
import types


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
package = types.ModuleType('metadata_merge_test')
package.__path__ = [str(SRC)]
sys.modules.setdefault(package.__name__, package)
test_package = types.ModuleType(package.__name__ + '.tests')
test_package.__path__ = [str(ROOT / 'tests')]
sys.modules.setdefault(test_package.__name__, test_package)


def module(name):
    return importlib.import_module('metadata_merge_test.' + name)


model = module('model')
textutil = module('textutil')
