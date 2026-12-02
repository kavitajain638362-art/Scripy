"""Start the local website and worker, verify readiness, and optionally open it."""
import argparse
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener
import webbrowser

ROOT = Path(__file__).resolve().parents[1]


def status(base):
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(base+'/api/v1/health', timeout=1) as response:
            health = json.load(response)
        if health.get('version') != '5.0.0' or health.get('status')!='ok':
            return 'other'
        if health.get('auth_required'):
            return 'ready' if health.get('worker_ready') else 'starting'
        try:
            with opener.open(base+'/api/v1/ready', timeout=1) as response:
                return 'ready' if json.load(response).get('worker_ready') else 'starting'
        except (URLError, ValueError, OSError):
            return 'starting'
    except (URLError, ValueError, OSError):
        return 'offline'


def wait_ready(base, children, stop, timeout=20):
    deadline = time.monotonic()+timeout
    while time.monotonic() < deadline and not stop.is_set():
        if any(child.poll() is not None for child in children):
            raise RuntimeError('A Scripy service exited during startup. See its error above.')
        if status(base) == 'ready':
            return
        stop.wait(.2)
    raise RuntimeError('Scripy did not become ready. Check the service errors above and try again.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--open', action='store_true', help='Open the website after both services are ready')
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error('Port must be between 1 and 65535.')
    base = f'http://127.0.0.1:{args.port}'
    existing = status(base)
    if existing == 'ready':
        print(f'Scripy is already running: {base}', flush=True)
        if args.open:
            webbrowser.open(base)
        return 0
    if existing in ('starting', 'other'):
        print('A service is already using this address. Restart its original launcher, or choose another --port.', file=sys.stderr)
        return 1
    with socket.socket() as probe:
        try:
            probe.bind(('127.0.0.1', args.port))
        except OSError:
            print(f'Port {args.port} is in use. Choose another --port; the existing program was left running.', file=sys.stderr)
            return 1
    env = {**os.environ, 'SCRIPY_ENV':'development', 'SCRIPY_ALLOW_PRIVATE':'0', 'SCRIPY_ALLOWED_HOSTS':'localhost,127.0.0.1,[::1]'}
    if not env.get('SCRIPY_ADMIN_KEY'):
        try:
            from .admin_key import ensure_key
        except ImportError:
            from admin_key import ensure_key
        owner_file = ensure_key(env.get('SCRIPY_DATABASE',ROOT/'data'/'scripy.sqlite3'))
        print(f'Private owner key: {owner_file.resolve()} (for /admin)',flush=True)
    children, stopping = [], threading.Event()

    def stop(*_):
        stopping.set()
        for child in children:
            if child.poll() is None:
                try:
                    child.send_signal(signal.CTRL_BREAK_EVENT) if os.name == 'nt' else child.terminate()
                except OSError:
                    pass

    previous = {name: signal.signal(name, stop) for name in (signal.SIGINT, signal.SIGTERM)}
    try:
        flags = {'creationflags':subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == 'nt' else {}
        for command in [ ['-m','uvicorn','scripy_server.api:create_app','--factory','--host','127.0.0.1','--port',str(args.port),'--no-access-log'], ['-m','scripy_server.worker'] ]:
            children.append(subprocess.Popen([sys.executable,*command], cwd=ROOT, env=env, **flags))
        print('Starting Scripy and its collection worker…', flush=True)
        wait_ready(base, children, stopping)
        print(f'Ready: {base}\nKeep this launcher running while using the website. Press Ctrl+C to stop.\nSaved collections stay in data/.', flush=True)
        if args.open:
            webbrowser.open(base)
        while not stopping.wait(.5):
            if any(child.poll() is not None for child in children):
                raise RuntimeError('A Scripy service stopped. Restart the launcher; saved collections are retained.')
        return 0
    except (RuntimeError, OSError) as error:
        print(str(error), file=sys.stderr, flush=True)
        return 1
    finally:
        stop()
        for child in children:
            try:
                child.wait(timeout=20)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        for name, handler in previous.items():
            signal.signal(name, handler)


if __name__ == '__main__':
    raise SystemExit(main())
