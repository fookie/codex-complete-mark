"""Verify plugin discovery and title round-trips without touching personal threads."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = 'complete-mark@complete-mark-local'
CODEX = shutil.which('codex.exe' if os.name == 'nt' else 'codex')


def smoke(home):
    env = {**os.environ, 'CODEX_HOME': str(home)}
    env.pop('CODEX_THREAD_ID', None)
    env.update(GIT_ALLOW_PROTOCOL='file', GIT_TERMINAL_PROMPT='0')
    for args in [['marketplace', 'add', str(ROOT)], ['add', PLUGIN]]:
        subprocess.run([CODEX, 'plugin', *args], check=True, cwd=ROOT, env=env, timeout=30)
    with subprocess.Popen([CODEX, 'app-server', '--listen', 'stdio://'], cwd=ROOT, env=env,
                          text=True, encoding='utf-8', stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        timer = threading.Timer(35, proc.kill)
        timer.start()
        seq = 0

        def request(method, **params):
            nonlocal seq
            seq += 1
            msg = dict(method=method, params=params)
            if method != 'initialized':
                msg['id'] = seq
            proc.stdin.write(json.dumps(msg) + '\n')
            proc.stdin.flush()
            if 'id' not in msg:
                return
            for line in proc.stdout:
                reply = json.loads(line)
                if reply.get('id') == seq:
                    if 'error' in reply:
                        raise RuntimeError(reply['error'])
                    return reply['result']
            raise RuntimeError('app-server stopped or timed out')

        try:
            info = request('initialize', clientInfo={'name': 'mark_test', 'version': '0.1.0'})
            if not home.samefile(info['codexHome']):
                raise RuntimeError('Expected a disposable CODEX_HOME')
            request('initialized')
            skills = request('skills/list', cwds=[str(home)])['data'][0]
            names = {s['name'] for s in skills['skills'] if s['enabled']}
            required = {'complete-mark:' + cmd for cmd in ['done', 'drop', 'undone']}
            if not required <= names:
                raise RuntimeError(f'Missing skills: {required - names}')
            print('Skills:', sorted(required))
            # No model turns. Only test thread IDs returned by this isolated server.
            def start():
                return request('thread/start', cwd=str(ROOT), approvalPolicy='never',
                               sandbox='read-only')['thread']['id']

            def read(tid):
                return request('thread/read', threadId=tid, includeTurns=False)['thread']['name']

            first, second = start(), start()
            body = '对话 · 保留中间的 ✅ 和 🚫'
            request('thread/name/set', threadId=second, name=body)
            for prefix in ['', '✅ ', '🚫 ', '', '🚫 ', '✅ ', '']:
                request('thread/name/set', threadId=first, name=prefix + body)
                if read(first) != prefix + body or read(second) != body:
                    raise RuntimeError('Incorrect title or wrong thread changed')
            print('PASS: isolated rename / readback; same-name sibling unchanged')
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            timer.cancel()


if __name__ == '__main__':
    if not CODEX:
        raise SystemExit('Codex executable not found')
    temp = tempfile.TemporaryDirectory(prefix='complete-mark-')
    try:
        smoke(Path(temp.name))
    finally:
        # On Windows a child of app-server may briefly hold the directory open.
        deadline = time.monotonic() + 10
        while True:
            try:
                temp.cleanup()
                break
            except PermissionError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.25)
