"""Load working-tree modules as a package without importing the plugin wrapper."""

import importlib
from pathlib import Path
import sys
import types


ROOT = Path(__file__).resolve().parents[1]
package = types.ModuleType('metadata_merge_test')
package.__path__ = [str(ROOT)]
sys.modules.setdefault(package.__name__, package)


def module(name):
    return importlib.import_module('metadata_merge_test.' + name)


model = module('model')
textutil = module('textutil')
