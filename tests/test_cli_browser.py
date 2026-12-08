import io
import json
import subprocess
import sys

import pytest

from echo_kit import cli, native_sessions
from echo_kit.core import init_workspace


@pytest.fixture
def workspace_args(tmp_path):
    init_workspace(tmp_path)
    return ['--workspace', str(tmp_path), '--json']


def test_batch_uses_single_request_and_compact_json(workspace_args, monkeypatch, capsys):
    commands = [['open', 'http://localhost:5173/'], ['snapshot', '--compact']]
    monkeypatch.setattr(sys, 'stdin', io.StringIO(json.dumps(commands)))
    calls = []
    steps = [{'index': 0, 'command': 'open', 'status': 'ok', 'data': None, 'images': []},
             {'index': 1, 'command': 'snapshot', 'status': 'ok', 'data': {}, 'images': []}]

    def request(ws, sid, message):
        calls.append((sid, message))
        return {'status': 'ok', 'images': [], 'steps': steps, 'elapsed_ms': 11, 'session_id': sid, 'backend': 'agent-browser'}

    monkeypatch.setattr(native_sessions, 'request', request)
    assert cli.main([*workspace_args, 'browser', 'exec', '--page', 'reference', '--session', 'owned', '--batch', '--compact']) == 0
    assert calls == [('owned', {'op': 'batch', 'page': 'reference', 'commands': commands})]
    expected = {'status': 'ok', 'steps': steps, 'elapsed_ms': 11}
    assert capsys.readouterr().out == json.dumps(expected, separators=(',', ':')) + '\n'


def test_compact_exec_keeps_essentials_and_exit_code(workspace_args, monkeypatch, capsys):
    response = {'status': 'blocked', 'data': None, 'images': ['shot.png'], 'error': 'blocked', 'unverified': [],
                'page_check': {'status': 'blocked'}, 'elapsed_ms': 3}

    def request(ws, sid, message):
        assert message == {'op': 'exec', 'page': 'target', 'command': ['snapshot', '--compact']}
        return {**response, 'session_id': sid, 'backend': 'agent-browser', 'verification': 'unverified'}

    monkeypatch.setattr(native_sessions, 'request', request)
    assert cli.main([*workspace_args, 'browser', 'exec', '--compact', '--', 'snapshot', '--compact']) == 2
    assert json.loads(capsys.readouterr().out) == response


def test_exec_stdin_keeps_existing_request_and_output(workspace_args, monkeypatch, capsys):
    message = {'op': 'exec', 'command': ['get', 'url'], 'page': 'target'}
    monkeypatch.setattr(sys, 'stdin', io.StringIO(json.dumps(message)))

    def request(ws, sid, payload):
        assert payload == message
        return {'status': 'ok', 'session_id': sid, 'images': []}

    monkeypatch.setattr(native_sessions, 'request', request)
    assert cli.main([*workspace_args, 'browser', 'exec', '--stdin']) == 0
    assert 'session_id' in json.loads(capsys.readouterr().out)


def test_oversized_batch_stdin_is_rejected_before_ipc(workspace_args, monkeypatch, capsys):
    body = json.dumps([['fill', '#input', 'ä' * native_sessions.MAX_BYTES]], ensure_ascii=False)
    monkeypatch.setattr(sys, 'stdin', io.StringIO(body))
    monkeypatch.setattr(native_sessions, 'request', lambda *args: pytest.fail('Oversized batch must never be sent'))
    assert cli.main([*workspace_args, 'browser', 'exec', '--batch']) == 2
    assert json.loads(capsys.readouterr().out)['error'] == 'Native request exceeds 256 KiB'


@pytest.mark.parametrize('command', ['up', 'observe'])
@pytest.mark.parametrize('trace', [False, True])
def test_browser_trace_flag_reaches_native_start(workspace_args, monkeypatch, capsys, command, trace):
    def start(ws, **options):
        assert options['trace'] is trace
        return {'status': 'ready', 'session_id': 'owned', 'output_dir': str(ws.state),
                'trace_format': 'chrome-trace-events+gzip' if trace else 'none'}

    monkeypatch.setattr(native_sessions, 'start', start)
    monkeypatch.setattr(native_sessions, 'wait_exit', lambda _: None)
    monkeypatch.setattr(native_sessions, 'request', lambda *args: {'status': 'closed', 'images': []})
    monkeypatch.setattr(sys, 'stdin', io.StringIO('{"id":"finish","op":"close"}\n'))
    args = [*workspace_args, 'browser', command, '--url', 'http://localhost:5173/']
    assert cli.main([*args, '--trace'] if trace else args) == 0
    ready = json.JSONDecoder().raw_decode(capsys.readouterr().out)[0]
    assert ready['trace_format'] == ('chrome-trace-events+gzip' if trace else 'none')


@pytest.mark.parametrize('args', [['--version'], ['--help'], ['browser', 'up', '--help'],
                                   ['browser', 'exec', '--', 'snapshot']])
def test_cli_avoids_eager_dependency_imports_in_fresh_process(workspace_args, args):
    source = '''
import sys
from echo_kit.cli import main
assert 'filelock' not in sys.modules
assert 'echo_kit.updates' not in sys.modules
args = sys.argv[1:]
try:
    code = main(args)
except SystemExit as error:
    assert error.code == 0
else:
    assert code == 2  # No session has been started in this workspace.
assert 'echo_kit.updates' not in sys.modules
if '--help' in args or '--version' in args:
    assert 'filelock' not in sys.modules
'''
    result = subprocess.run([sys.executable, '-c', source, *workspace_args, *args], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_cli_handles_filelock_timeout_and_reraises_unexpected_errors(monkeypatch, capsys):
    from filelock import Timeout

    def timeout(args):
        raise Timeout('controlled.lock')

    monkeypatch.setattr(cli, 'dispatch', timeout)
    assert cli.main(['--json', 'browser', 'exec', '--compact', '--', 'snapshot']) == 2
    assert 'controlled.lock' in json.loads(capsys.readouterr().out)['error']

    def unexpected(args):
        raise RuntimeError('unexpected')

    monkeypatch.setattr(cli, 'dispatch', unexpected)
    with pytest.raises(RuntimeError, match='unexpected'):
        cli.main(['browser', 'exec', '--', 'snapshot'])
