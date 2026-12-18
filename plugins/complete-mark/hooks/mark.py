"""Synchronous UserPromptSubmit hook. No prompt, title or transcript logging."""
import json
import re
import sys


PREFIX = {'done': '✅ ', 'drop': '🚫 ', 'undone': ''}
LABEL = {'done': '已完成', 'drop': '已废弃', 'undone': '未完成'}
PHRASES = {
    '标记为完成': 'done', '把当前对话标记为完成': 'done', '把这个对话标记为完成': 'done',
    '标记为废弃': 'drop', '把当前对话标记为废弃': 'drop', '把这个对话标记为废弃': 'drop',
    '取消标记': 'undone', '取消当前对话的状态标记': 'undone', '取消这个对话的状态标记': 'undone',
}


def action_for(prompt):
    text = prompt.strip()
    if text in PHRASES:
        return PHRASES[text]
    command = re.fullmatch(r'\$(?:complete-mark:)?(done|drop|undone)', text)
    if command:
        return command[1]
    # The desktop skill picker can send a Markdown link. Never follow its path.
    link = re.fullmatch(r'\[\$complete-mark:(done|drop|undone)\]\(([^\r\n]+)\)', text)
    if link:
        import os
        expected = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                'skills', link[1], 'SKILL.md')
        target = link[2].replace('\\\\', '\\')
        if os.path.normcase(target) == os.path.normcase(expected):
            return link[1]
    return None


class Stop(Exception):
    """A diagnostic safe to show in the hook UI."""


def new_title(old, action):
    if not isinstance(old, str):
        raise Stop('请先为当前对话设置标题。')
    body = re.sub(r'^(?:[✅🚫]\ufe0f? *)+', '', old)
    if not body.strip():
        raise Stop('请先为当前对话设置标题。')
    return PREFIX[action] + body


def rename(call, tid, action):
    def read():
        meta = call('thread/read', threadId=tid, includeTurns=False)['thread']
        if meta.get('id') != tid:
            raise Stop('无法确认当前对话，未继续操作。')
        return meta.get('name')

    old = read()
    title = new_title(old, action)
    if old != title:
        if read() != old:
            raise Stop('标题刚刚发生变化，请重试。')
        call('thread/name/set', threadId=tid, name=title)
        if read() != title:
            raise Stop('未能确认新标题，请检查侧栏。')
    return '当前对话：' + LABEL[action]


def apply_action(tid, action):
    # Import process helpers only for exact matches. The child only receives
    # metadata RPCs, never a prompt or a turn/start request.
    import os
    import shutil
    import subprocess
    import threading
    from uuid import UUID

    inherited_id = os.environ.get('CODEX_THREAD_ID')
    if str(UUID(tid)) != tid or (inherited_id and inherited_id != tid):
        raise Stop('无法确认当前对话，未修改。')
    binary = os.environ.get('CODEX_APP_RUNTIME_CLI_PATH')
    if not binary or not os.path.isabs(binary) or not os.path.isfile(binary):
        binary = shutil.which('codex.exe' if os.name == 'nt' else 'codex')
    if not binary or not os.path.isabs(binary):
        raise Stop('找不到 Codex CLI，未修改。')
    # No marketplace refresh or nested plugin execution is needed for a rename.
    child_env = dict(os.environ, GIT_ALLOW_PROTOCOL='file', GIT_TERMINAL_PROMPT='0')
    argv = [binary, 'app-server', '--listen', 'stdio://', '--disable', 'plugins',
            '--disable', 'remote_plugin']
    with subprocess.Popen(argv, env=child_env,
                          cwd=os.path.dirname(os.path.abspath(__file__)),
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, encoding='utf-8',
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as proc:
        kill = threading.Timer(7, proc.kill)
        kill.start()
        seq = 0

        def call(method, **params):
            nonlocal seq
            seq += 1
            req = dict(method=method, params=params)
            if method != 'initialized':
                req['id'] = seq
            proc.stdin.write(json.dumps(req) + '\n')
            proc.stdin.flush()
            if 'id' not in req:
                return
            for line in proc.stdout:
                reply = json.loads(line)
                if reply.get('id') == seq and 'method' not in reply:
                    if 'error' in reply:
                        raise Stop('Codex 未能读取或修改本地对话，请检查标题。')
                    return reply['result']
            raise Stop('本地 Codex 连接中断，未确认标题。')

        try:
            info = call('initialize', clientInfo={'name': 'complete_mark', 'version': '0.2.0'})
            home = os.environ.get('CODEX_HOME')
            if home and not os.path.samefile(home, info['codexHome']):
                raise Stop('Codex 本地环境不匹配，未修改。')
            call('initialized')
            return rename(call, tid, action)
        finally:
            try:
                proc.stdin.close()
                proc.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                proc.kill()
            finally:
                kill.cancel()


def main():
    event = json.load(sys.stdin.buffer)
    if event.get('hook_event_name') != 'UserPromptSubmit':
        return
    action = action_for(event.get('prompt') or '')
    if not action:
        return
    try:
        message = apply_action(event['session_id'], action)
    except Stop as error:
        message = str(error)
    except Exception:
        message = '无法确认对话状态，请检查本地 Codex 和标题。'
    # A recognized command must not fall through to the model, even on failure.
    print(json.dumps({'continue': False, 'stopReason': message}))


if __name__ == '__main__':
    main()
