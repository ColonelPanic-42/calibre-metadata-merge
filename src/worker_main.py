import os
import time
from pathlib import Path

from .fetch_worker import run


def main():
    directory = Path(os.environ.pop('METADATA_MERGE_REQUEST'))
    while not (directory / 'request').exists():
        time.sleep(0.02)
    run(directory)
