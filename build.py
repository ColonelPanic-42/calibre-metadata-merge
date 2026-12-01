from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parent


def build(destination):
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    source = ROOT / 'src'
    with ZipFile(destination, 'w', compression=ZIP_DEFLATED) as archive:
        for path in sorted(source.rglob('*')):
            name = path.relative_to(source)
            if '__pycache__' not in name.parts and path.suffix != '.pyc' and path.is_file():
                archive.write(path, name.as_posix())
        archive.write(ROOT / 'LICENSE', 'LICENSE')
    return destination


if __name__ == '__main__':
    print(build(ROOT / 'dist' / 'calibre-metadata-merge.zip'))
