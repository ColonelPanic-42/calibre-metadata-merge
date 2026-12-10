from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parent
SOURCE_DIR = 'src'
LICENSE_FILE = 'LICENSE'


def is_packaged_path(path):
    path = PurePosixPath(path)
    return (
        path == PurePosixPath(LICENSE_FILE)
        or (len(path.parts) > 1 and path.parts[0] == SOURCE_DIR
            and '__pycache__' not in path.parts[1:] and path.suffix != '.pyc')
    )


def build(destination):
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    source = ROOT / SOURCE_DIR
    with ZipFile(destination, 'w', compression=ZIP_DEFLATED) as archive:
        for path in sorted(source.rglob('*')):
            if is_packaged_path(path.relative_to(ROOT).as_posix()) and path.is_file():
                archive.write(path, path.relative_to(source).as_posix())
        archive.write(ROOT / LICENSE_FILE, LICENSE_FILE)
    return destination


if __name__ == '__main__':
    print(build(ROOT / 'dist' / 'calibre-metadata-merge.zip'))
