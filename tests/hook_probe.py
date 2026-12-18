"""Offline end-to-end check: real app-server + disposable plugin + loopback model.

The temporary test profile approves only this checkout's hook. Run after reviewing it.
No user configuration, model credentials, real threads or remote model are required.
"""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXE = shutil.which('codex.exe' if os.name == 'nt' else 'codex')
PLUGIN = 'complete-mark@complete-mark-local'


class Mock(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.server.requests.append(self.path)
        self.rfile.read(int(self.headers.get('Content-Length', 0)))
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Connection', 'close')
        self.end_headers()
        for event in [
            {'type': 'response.created', 'response': {'id': 'resp_local'}},
            {'type': 'response.output_item.done', 'item': {
                'type': 'message', 'id': 'msg_local', 'role': 'assistant',
                'content': [{'type': 'output_text', 'text': 'ok'}]}},
            {'type': 'response.completed', 'response': {'id': 'resp_local', 'status': 'completed'}},
        ]:
            self.wfile.write(('data: ' + json.dumps(event) + '\n\n').encode())


class Client:
    def __init__(self, proc):
        self.proc = proc
        self.seq = 0
        self.events = []

    def receive(self):
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError('app-server stopped or timed out')
        obj = json.loads(line)
        if 'method' in obj:
            self.events.append(obj)
        return obj

    def call(self, method, **params):
        self.seq += 1
        msg = dict(method=method, params=params)
        if method != 'initialized':
            msg['id'] = self.seq
        self.proc.stdin.write(json.dumps(msg) + '\n')
        self.proc.stdin.flush()
        if 'id' not in msg:
            return
        while True:
            reply = self.receive()
            if reply.get('id') == self.seq and 'method' not in reply:
                if 'error' in reply:
                    raise RuntimeError(reply['error'])
                return reply['result']

    def turn(self, tid, text, skill):
        self.events.clear()
        inputs = [{'type': 'text', 'text': text}] if text else []
        if skill:
            inputs.append(skill)
        self.call('turn/start', threadId=tid, input=inputs)
        while not any(n['method'] == 'turn/completed' for n in self.events):
            self.receive()
        run, = [n['params']['run'] for n in self.events if n['method'] == 'hook/completed']
        turn, = [n['params']['turn'] for n in self.events if n['method'] == 'turn/completed']
        assert turn['status'] == 'completed', turn.get('error')
        return run


@contextmanager
def server(home, cwd, env):
    with subprocess.Popen([EXE, 'app-server', '--listen', 'stdio://'], cwd=cwd, env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, encoding='utf-8') as proc:
        timer = threading.Timer(60, proc.kill)
        timer.start()
        try:
            client = Client(proc)
            info = client.call('initialize', clientInfo={'name': 'mark_probe', 'version': '0.2.0'},
                               capabilities={'experimentalApi': True})
            if not home.samefile(info['codexHome']):
                raise RuntimeError('Not using isolated CODEX_HOME')
            client.call('initialized')
            yield client
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            timer.cancel()


def probe(home, mock):
    cwd = home / 'workspace'
    cwd.mkdir()
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(('OPENAI', 'CODEX', 'AZURE', 'ANTHROPIC'))}
    env.update(CODEX_HOME=str(home), CODEX_APP_RUNTIME_CLI_PATH=EXE, NO_PROXY='127.0.0.1')
    cfg = home / 'config.toml'
    cfg.write_text(f'''model_provider = "loopback"
model = "test-model"
[model_providers.loopback]
name = "test-server"
base_url = "http://127.0.0.1:{mock.server_port}/v1"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
''', encoding='utf-8')
    env.update(GIT_ALLOW_PROTOCOL='file', GIT_TERMINAL_PROMPT='0')
    for args in [['marketplace', 'add', str(ROOT)], ['add', PLUGIN]]:
        subprocess.run([EXE, 'plugin', *args], env=env, cwd=cwd, check=True,
                       capture_output=True, timeout=15)
    with server(home, cwd, env) as client:
        hook, = client.call('hooks/list', cwds=[str(cwd)])['data'][0]['hooks']
        if (hook['pluginId'] != PLUGIN or hook['eventName'] != 'userPromptSubmit'
                or hook['trustStatus'] != 'untrusted'
                or not Path(hook['sourcePath']).resolve().is_relative_to(home.resolve())):
            raise RuntimeError('Unexpected hook in temporary profile')
        skills = client.call('skills/list', cwds=[str(cwd)])['data'][0]['skills']
        path, = [s['path'] for s in skills if s['name'] == 'complete-mark:done' and s['enabled']]
    declaration, content = hook['currentHash'].split('/')
    # Test fixture only: never change trust in the live profile.
    with cfg.open('a', encoding='utf-8') as f:
        f.write(f'\n[hooks.state."{hook["key"]}"]\ntrusted_hash = "{declaration}"\n'
                f'trusted_content_hash = "{content}"\n')
    with server(home, cwd, env) as client:
        call = client.call
        def start():
            return call('thread/start', cwd=str(cwd), sandbox='read-only',
                        approvalPolicy='never')['thread']['id']

        def title(tid):
            return call('thread/read', threadId=tid, includeTurns=False)['thread']['name']

        tid, sibling = start(), start()
        loaded, = call('hooks/list', threadId=tid)['data'][0]['hooks']
        assert loaded['trustStatus'] == 'trusted'
        body = '示例 · 保留中间的 ✅ 和 🚫'
        skill = dict(type='skill', name='complete-mark:done', path=path)
        for target in [tid, sibling]:
            call('thread/name/set', threadId=target, name=body)

        def check(label, text, expected, requests=0, mention=None):
            mock.requests.clear()
            run = client.turn(tid, text, mention)
            actual = title(tid)
            print(f'{label}: {run["status"]}, {run["durationMs"]} ms, POST={len(mock.requests)}')
            assert mock.requests == ['/v1/responses'] * requests, mock.requests
            assert run['status'] == ('completed' if requests else 'stopped'), run
            assert actual == expected and title(sibling) == body, (actual, expected, run)
            return run

        check('control', '普通提问', body, 1)
        check('done', '$complete-mark:done', '✅ ' + body)
        check('repeat', '$done', '✅ ' + body)
        check('drop', '$complete-mark:drop', '🚫 ' + body)
        check('picker link', f'[$complete-mark:done]({path}) ', '✅ ' + body, mention=skill)
        check('undone', '$complete-mark:undone', body)
        check('phrase', '把当前对话标记为废弃', '🚫 ' + body)
        check('clear', '取消标记', body)
        check('discussion', '请解释 $complete-mark:done 怎么用', body, 1)
        check('empty prompt with skill only', '', body, 1, skill)
        call('thread/name/set', threadId=tid, name='✅')
        result = check('invalid title', '$done', '✅')
        assert '请先' in result['entries'][0]['text']
        print('PASS: no model POST for exact commands; controls reached loopback only')


if __name__ == '__main__':
    if not EXE or not __debug__:
        raise SystemExit('Run with python (without -O) and codex.exe on PATH')
    with ThreadingHTTPServer(('127.0.0.1', 0), Mock) as mock:
        mock.requests = []
        threading.Thread(target=mock.serve_forever, daemon=True).start()
        temp = tempfile.TemporaryDirectory(prefix='mark-probe-')
        try:
            probe(Path(temp.name), mock)
        finally:
            mock.shutdown()
            deadline = time.monotonic() + 10
            while True:
                try:
                    temp.cleanup()
                    break
                except PermissionError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.25)
