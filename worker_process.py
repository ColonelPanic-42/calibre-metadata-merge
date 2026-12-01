import os
import pickle
import signal
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from calibre.utils.ipc.simple_worker import start_pipe_worker

from .config import DEFAULT_TIMEOUT


WORKER = '''\
import os, time
from pathlib import Path
d = Path(os.environ.pop('METADATA_MERGE_REQUEST'))
while not (d / 'request').exists():
    time.sleep(0.02)
import calibre.customize.ui
from calibre_plugins.calibre_metadata_merge.fetch_worker import run
run(d)
'''


class WorkerError(RuntimeError):
    pass


def posix_processes():
    rows = subprocess.check_output(['/bin/ps', '-A', '-o', 'pid=,pgid=,sess=,stat='], text=True)
    return [line.split() for line in rows.splitlines() if line.strip()]


def kill_group(group):
    try:
        os.killpg(group, signal.SIGKILL)
    except ProcessLookupError:
        pass


class WorkerProcess:
    def __init__(self, command, directory, output):
        self.job = None
        process_args = {'start_new_session': True} if os.name == 'posix' else {}
        self.process = start_pipe_worker(command, env={'METADATA_MERGE_REQUEST': str(directory)},
                                         stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                                         **process_args)
        if os.name == 'posix':
            self.session = str(self.process.pid)
            if sys.platform == 'darwin':
                # Darwin's ps reports a session token rather than the leader's PID.
                try:
                    self.session = next((session for pid, _, session, _ in posix_processes()
                                         if pid == str(self.process.pid)), None)
                except (OSError, subprocess.SubprocessError):
                    self.process.kill()
                    self.process.wait()
                    raise
        if os.name == 'nt':
            from calibre.web.automate.camoufox import create_job_object, kernel32

            job = create_job_object()
            if not job or not kernel32.AssignProcessToJobObject(job, int(self.process._handle)):
                if job:
                    kernel32.CloseHandle(job)
                self.process.kill()
                self.process.wait()
                raise WorkerError('Could not contain the metadata worker in a Windows Job Object.')
            self.job = job

    def stop(self):
        try:
            self.process.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            pass
        try:
            if os.name == 'posix':
                kill_group(self.process.pid)
                if self.session is None:
                    return
                # Calibre's Camoufox browser inherits the session but has its own process group.
                deadline = time.monotonic() + 2
                while True:
                    groups = {int(group) for _, group, session, state in posix_processes()
                              if session == self.session and not state.startswith('Z')}
                    for group in groups:
                        kill_group(group)
                    if not groups:
                        return
                    if time.monotonic() >= deadline:
                        raise WorkerError('A process in the metadata worker session did not stop.')
                    time.sleep(0.02)
            elif self.job is not None:
                self.stop_windows_job()
        finally:
            self.process.wait()

    def stop_windows_job(self):
        import ctypes

        from calibre.web.automate.camoufox import (
            JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION_CLASS, JOBOBJECT_BASIC_ACCOUNTING_INFORMATION, kernel32,
        )

        try:
            kernel32.TerminateJobObject(self.job, 1)
            info = JOBOBJECT_BASIC_ACCOUNTING_INFORMATION()
            deadline = time.monotonic() + 2
            while kernel32.QueryInformationJobObject(
                self.job, JOB_OBJECT_BASIC_ACCOUNTING_INFORMATION_CLASS, ctypes.byref(info), ctypes.sizeof(info), None
            ) and info.ActiveProcesses:
                if time.monotonic() >= deadline:
                    raise WorkerError('A process in the metadata worker job did not stop.')
                time.sleep(0.02)
        finally:
            kernel32.CloseHandle(self.job)
            self.job = None


def fetch_in_worker(kind, identity, names, timeouts, abort, outcome_cb, cover_cb=None, refresh_sources=False):
    if not names or abort.is_set():
        return
    with TemporaryDirectory(prefix='metadata-merge-') as path:
        directory = Path(path)
        with (directory / 'worker.log').open('w+b') as output:
            worker = WorkerProcess(WORKER, directory, output)
            try:
                with (directory / 'request.tmp').open('wb') as stream:
                    pickle.dump((kind, identity, names, timeouts, refresh_sources), stream)
                (directory / 'request.tmp').replace(directory / 'request')
                deadline = time.monotonic() + 20 + max(timeouts.get(name, DEFAULT_TIMEOUT) for name in names)
                index = 0
                while not abort.is_set():
                    event = directory / str(index)
                    if event.exists():
                        with event.open('rb') as stream:
                            event_kind, value = pickle.load(stream)
                        event.unlink()
                        index += 1
                        if event_kind == 'done':
                            return
                        if event_kind == 'error':
                            raise WorkerError(value)
                        if event_kind == 'outcome':
                            outcome_cb(value)
                        elif event_kind == 'cover' and cover_cb is not None:
                            cover_cb(value)
                    elif worker.process.poll() is not None:
                        if not event.exists():
                            output.seek(0)
                            raise WorkerError('Metadata worker exited without completing.\n' + output.read().decode(errors='replace'))
                    elif time.monotonic() >= deadline:
                        raise WorkerError('Metadata worker did not respond before its deadline.')
                    else:
                        abort.wait(0.02)
            finally:
                (directory / 'abort').touch()
                worker.stop()
