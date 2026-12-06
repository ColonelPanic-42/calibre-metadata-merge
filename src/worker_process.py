import os
import pickle
import signal
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from calibre.utils.ipc.simple_worker import start_pipe_worker

from .config import DEFAULT_TIMEOUT


WORKER = ('import calibre.customize.ui\n'
          'from calibre_plugins.calibre_metadata_merge import worker_main\n'
          'worker_main.main()')


class WorkerError(RuntimeError):
    pass


def posix_worker_groups(session):
    own_session, own_group = os.getsid(0), os.getpgrp()
    if not session or session <= 0 or session in (own_session, own_group):
        return set()
    # macOS ps can report zero for every session; ask the kernel instead.
    rows = subprocess.check_output(['/bin/ps', '-A', '-o', 'pid=,stat='], text=True)
    groups = set()
    for line in rows.splitlines():
        if not line.strip():
            continue
        pid, state = line.split()
        if state.startswith('Z'):
            continue
        pid = int(pid)
        if pid <= 0:
            continue
        try:
            group = os.getpgid(pid)
            if group > 0 and group not in (own_group, own_session) and os.getsid(pid) == session:
                groups.add(group)
        except (ProcessLookupError, PermissionError):
            continue
    return groups


def kill_group(group):
    try:
        os.killpg(group, signal.SIGKILL)
    except ProcessLookupError:
        pass


class WorkerProcess:
    def __init__(self, command, directory, output, *, worker_env=None):
        self.job = None
        process_args = {'start_new_session': True} if os.name == 'posix' else {}
        env = {**(worker_env or {}), 'METADATA_MERGE_REQUEST': str(directory)}
        self.process = start_pipe_worker(command, env=env,
                                         stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                                         **process_args)
        if os.name == 'posix':
            self.session = self.process.pid
            try:
                if (self.session <= 0 or self.session in (os.getsid(0), os.getpgrp())
                        or os.getsid(self.session) != self.session or os.getpgid(self.session) != self.session):
                    raise WorkerError('Metadata worker did not start in its own POSIX session.')
            except (OSError, WorkerError):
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
                # A local fallback browser can inherit the session with its own process group.
                if self.process.poll() is None:
                    self.process.kill()
                deadline = time.monotonic() + 2
                while True:
                    groups = posix_worker_groups(self.session)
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


def fetch_in_worker(kind, identity, names, timeouts, abort, outcome_cb, cover_cb=None, refresh_sources=False, caches=None,
                    *, worker_env=None):
    if not names or abort.is_set():
        return
    with TemporaryDirectory(prefix='metadata-merge-') as path:
        directory = Path(path)
        with (directory / 'worker.log').open('w+b') as output:
            worker = WorkerProcess(WORKER, directory, output, worker_env=worker_env)
            try:
                with (directory / 'request.tmp').open('wb') as stream:
                    pickle.dump((kind, identity, names, timeouts, refresh_sources, caches or {}), stream)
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
                            return value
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
