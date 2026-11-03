"""Local ML job supervisor. Uses a fixed script, argument arrays and an exclusive lock.

The supervisor runs independently of the web process, so navigation and web
restarts do not interrupt a job. Only the latest run is kept on disk.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = ROOT.parent
SCRIPT = PROJECT_ROOT / 'machine_learning/scripts/run_absa_and_sbert.py'


def now():
    return datetime.now(timezone.utc).isoformat()


def write_state(path, state):
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    temporary.write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
    os.replace(temporary, path)


def redact(text):
    for key in ('DATABASE_URL', 'ADMIN_API_KEY'):
        value = os.environ.get(key)
        if value:
            text = text.replace(value, '[redacted]')
    return re.sub(r'(postgres(?:ql)?(?:\+\w+)?://)[^\s/@]+:[^\s/@]+@', r'\1***:***@', text)


class JobBusy(Exception):
    pass


class MLJobs:
    def __init__(self, directory=ROOT / '.runtime/ml', script=SCRIPT):
        self.directory = Path(directory)
        self.script = Path(script)
        self.state_file = self.directory / 'latest.json'
        self.log_file = self.directory / 'latest.log'
        self.lock_file = self.directory / 'running.lock'

    def snapshot(self):
        try:
            state = json.loads(self.state_file.read_text(encoding='utf-8'))
        except (FileNotFoundError, json.JSONDecodeError):
            state = {'status': 'idle', 'stage': 0}
        try:
            with self.log_file.open('rb') as stream:
                stream.seek(0, 2)
                length = stream.tell()
                stream.seek(max(0, length - 65536))
                data = stream.read().decode('utf-8', errors='replace')
            state['log'] = redact(data if length <= 65536 else '… log sebelumnya dipotong …\n' + data.partition('\n')[2])
        except FileNotFoundError:
            state['log'] = ''
        state['busy'] = self.lock_file.exists()
        return state

    def start(self, batch_size, query, database_url, api_key, python=None):
        if not 1 <= batch_size <= 1000 or not query.strip() or len(query) > 512:
            raise ValueError('Batch harus 1–1000 dan query harus berisi 1–512 karakter.')
        executable = python or sys.executable
        executable = shutil.which(executable) or executable
        if not Path(executable).is_file():
            raise ValueError('Interpreter ML tidak ditemukan. Periksa ML_PYTHON di .env.')
        if not self.script.is_file():
            raise ValueError('Script run_absa_and_sbert.py tidak ditemukan.')
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            descriptor = os.open(self.lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            raise JobBusy('Masih ada proses ML aktif. Tunggu hingga selesai.')
        with os.fdopen(descriptor, 'w') as stream:
            stream.write(now())
        state = {'id': uuid.uuid4().hex, 'status': 'queued', 'stage': 0,
            'started_at': now(), 'finished_at': None, 'batch_size': batch_size,
            'query': query.strip(), 'exit_code': None}
        try:
            self.log_file.write_text('', encoding='utf-8')
            write_state(self.state_file, state)
            environment = os.environ.copy()
            # Override the original backend .env: use the dashboard's database.
            environment.update(DATABASE_URL=database_url, ADMIN_API_KEY=api_key,
                PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1')
            supervisor = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--supervise',
                str(self.directory.resolve()), executable, str(self.script.resolve())],
                cwd=PROJECT_ROOT, env=environment, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            # Reap the supervisor while the web process lives; the daemon thread
            # does not stop the independent supervisor when the web process exits.
            threading.Thread(target=supervisor.wait, daemon=True).start()
        except Exception as error:
            state.update(status='failed', finished_at=now(), error=redact(str(error)))
            write_state(self.state_file, state)
            self.lock_file.unlink(missing_ok=True)
            raise
        return state


def supervise(directory, executable, script):
    jobs = MLJobs(directory, script)
    state = json.loads(jobs.state_file.read_text(encoding='utf-8'))
    process = None
    try:
        state.update(status='running', supervisor_pid=os.getpid())
        write_state(jobs.state_file, state)
        with jobs.log_file.open('w', encoding='utf-8', buffering=1) as log:
            process = subprocess.Popen([executable, '-u', script, '--batch-size',
                str(state['batch_size']), '--query', state['query']],
                cwd=PROJECT_ROOT, env=os.environ.copy(), stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                encoding='utf-8', errors='replace',
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            state['pid'] = process.pid
            write_state(jobs.state_file, state)
            for line in process.stdout:
                if log.tell() > 10 * 1024 * 1024:
                    log.seek(0)
                    log.truncate()
                    log.write('… log sebelumnya dipotong (batas 10 MB) …\n')
                log.write(redact(line))
                match = re.search(r'--- STEP ([1-4]):', line)
                if match:
                    state['stage'] = int(match.group(1))
                    write_state(jobs.state_file, state)
            code = process.wait()
        state.update(status='completed' if code == 0 else 'failed', exit_code=code)
    except Exception as error:
        if process is not None:
            process.terminate()
            process.wait()
        state.update(status='failed', error=redact(str(error)))
    finally:
        state['finished_at'] = now()
        write_state(jobs.state_file, state)
        jobs.lock_file.unlink(missing_ok=True)


jobs = MLJobs()

if __name__ == '__main__' and len(sys.argv) == 5 and sys.argv[1] == '--supervise':
    supervise(*sys.argv[2:])