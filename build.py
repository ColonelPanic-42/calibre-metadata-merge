from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parent
PLUGIN_FILES = (
    '__init__.py', 'apply.py', 'applyplan.py', 'config.py', 'coverstrip.py',
    'dialog.py', 'editors.py', 'fetch.py', 'fetch_worker.py', 'grid.py',
    'logview.py', 'merge.py', 'mergecells.py', 'model.py', 'textutil.py',
    'ui.py', 'worker_process.py', 'plugin-import-name-calibre_metadata_merge.txt', 'LICENSE',
)


def build(destination):
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(destination, 'w', compression=ZIP_DEFLATED) as archive:
        for name in PLUGIN_FILES:
            archive.write(ROOT / name, name)
    return destination


if __name__ == '__main__':
    print(build(ROOT / 'dist' / 'calibre-metadata-merge.zip'))
