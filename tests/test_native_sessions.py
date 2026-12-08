"""Owned-session contracts without starting Chrome or touching business services."""
import gzip
import json
import os
import secrets
import subprocess
import threading
import uuid
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from multiprocessing.connection import Client, Listener, AuthenticationError
from pathlib import Path
from types import SimpleNamespace

import pytest

from echo_kit import browser, native_sessions as sessions
from echo_kit.core import KitError, Workspace, init_workspace, read, save
from echo_kit.processes import fingerprint


@pytest.fixture
def ws(tmp_path):
    init_workspace(tmp_path)
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    return Workspace(tmp_path)


def record(ws, sid=None, **changes):
    value = {'backend': 'agent-browser', 'session_id': sid or sessions.session_key(ws),
             'instance_id': uuid.uuid4().hex, 'workspace': str(ws.root),
             'environment': ws.environment, 'actor': ws.actor,
             'identity': fingerprint(os.getpid()), 'children': [], 'status': 'ready'}
    value.update(changes)
    save(ws.state / 'native-browsers' / (value['session_id'] + '.json'), value)
    return value


def test_session_identity_separates_workspace_environment_and_actor(ws, tmp_path):
    base = sessions.session_key(ws)
    ws.actor = 'agent-a'
    actor_a = sessions.session_key(ws)
    ws.actor = 'agent-b'
    actor_b = sessions.session_key(ws)
    ws.environment = 'staging'
    staging = sessions.session_key(ws)
    other = tmp_path / 'other'
    init_workspace(other)
    assert len({base, actor_a, actor_b, staging, sessions.session_key(Workspace(other))}) == 5


@pytest.mark.parametrize('field,value', [('workspace', 'different-workspace'),
                                        ('environment', 'other-environment'), ('actor', 'other-agent')])
@pytest.mark.parametrize('operation', ['request', 'up', 'status', 'down'])
def test_explicit_session_cannot_cross_its_recorded_scope(monkeypatch, ws, field, value, operation):
    live = record(ws, **{field: value})
    monkeypatch.setattr(sessions, 'private_directory', lambda path: path.mkdir(parents=True, exist_ok=True))
    monkeypatch.setattr(sessions, 'Client', lambda *a, **kw: pytest.fail('Mismatched session must not connect'))
    with pytest.raises(KitError, match='different workspace, environment or actor'):
        if operation == 'request':
            sessions.request(ws, live['session_id'], {'op': 'exec', 'command': ['snapshot']})
        else:
            sessions.manage(ws, operation, sid=live['session_id'])


def test_start_reuses_owned_live_session_without_creating_a_process(monkeypatch, ws):
    live = record(ws)
    monkeypatch.setattr(sessions.subprocess, 'Popen', lambda *a, **kw: pytest.fail('Healthy owned session must be reused'))
    calls = []
    monkeypatch.setattr(sessions, 'request', lambda *args: calls.append(args) or {'status': 'ok'})
    assert sessions.start(ws) == {**live, 'reused': True}
    assert not calls
    url = 'http://localhost:5173/changed'
    assert sessions.start(ws, url=url) == {**live, 'reused': True, 'navigated_url': url}
    assert calls == [(ws, live['session_id'], {'op': 'navigate', 'url': url})]


@pytest.mark.parametrize('options', [{'visual': {'spec': 'design.md'}}, {'services': ['web']},
                                     {'auth': 'test'}, {'auth_state': {'cookies': []}}, {'trace': True}])
def test_reuse_rejects_changes_to_session_preparation(monkeypatch, ws, options):
    record(ws, trace_format='none')
    monkeypatch.setattr(sessions, 'request', lambda *args: pytest.fail('Cannot navigate before rejecting changes'))
    with pytest.raises(KitError, match='already running'):
        sessions.start(ws, url='http://localhost:5173/', **options)


def test_reuse_accepts_matching_trace_and_reports_navigation_failure(monkeypatch, ws):
    record(ws, trace_format='chrome-trace-events+gzip')
    assert sessions.start(ws, trace=True)['reused'] is True
    monkeypatch.setattr(sessions, 'request', lambda *args: {'status': 'blocked', 'error': 'Navigation blocked'})
    with pytest.raises(KitError, match='Navigation blocked'):
        sessions.start(ws, url='http://localhost:5173/')


@pytest.mark.parametrize('config,option,expected', [({}, {}, False), ({'trace': True}, {}, True),
                                                    ({'trace': False}, {'trace': True}, True)])
def test_start_writes_effective_trace_setting(monkeypatch, ws, config, option, expected):
    from echo_kit import observer_cli
    ws.cfg['browser'] = config
    directory = sessions.control(ws, sessions.session_key(ws))
    monkeypatch.setattr(observer_cli, 'require_private_output', lambda *_: None)
    monkeypatch.setattr(sessions, 'private_directory', lambda path: path.mkdir(parents=True, exist_ok=True))

    @contextmanager
    def process(*args):
        assert read(directory / 'settings.json')['trace'] is expected
        live = record(ws)
        save(directory / 'ready.json', {'status': 'ready'})
        yield None, live['identity']

    monkeypatch.setattr(sessions.launches, 'process', process)
    assert sessions.start(ws, **option)['status'] == 'ready'


def test_start_rejects_invalid_trace_config_even_with_flag(ws):
    ws.cfg['browser'] = {'trace': 'true'}
    with pytest.raises(KitError, match='browser.trace must be a boolean'):
        sessions.start(ws, trace=True)


def test_windows_private_directory_applies_acl_once_after_success(monkeypatch, tmp_path):
    path = tmp_path / 'controlled'
    calls = []
    monkeypatch.setattr(sessions, 'os', SimpleNamespace(name='nt'))
    monkeypatch.setattr(sessions.subprocess, 'CREATE_NO_WINDOW', 0, raising=False)

    def icacls(args, **options):
        assert path.is_dir()
        assert not (path / '.echo-acl').exists()
        calls.append(args)
        return SimpleNamespace(returncode=1 if len(calls) == 1 else 0)

    monkeypatch.setattr(sessions.subprocess, 'run', icacls)
    with pytest.raises(KitError, match='Could not protect'):
        sessions.private_directory(path)
    sessions.private_directory(path)
    assert (path / '.echo-acl').is_file()
    sessions.private_directory(path)
    assert [call[:2] for call in calls] == [['icacls', str(path)]] * 2


def test_start_does_not_replace_unconfirmed_existing_processes(monkeypatch, ws):
    live = record(ws, status='starting')
    monkeypatch.setattr(sessions, 'private_directory', lambda path: path.mkdir(parents=True, exist_ok=True))
    monkeypatch.setattr(sessions.subprocess, 'Popen', lambda *a, **kw: pytest.fail('Unconfirmed processes cannot be replaced'))
    assert sessions.inspect_record(live)['state'] == 'unknown'
    with pytest.raises(KitError, match='unconfirmed processes'):
        sessions.start(ws)


def test_stopped_session_request_does_not_recreate_it(monkeypatch, ws):
    live = record(ws)
    monkeypatch.setattr(sessions, 'matches', lambda identity: False)
    monkeypatch.setattr(sessions, 'Client', lambda *a, **kw: pytest.fail('Stopped session cannot execute'))
    monkeypatch.setattr(sessions, 'start', lambda *a, **kw: pytest.fail('No implicit recreation'))
    with pytest.raises(KitError, match='stopped or unverified'):
        sessions.request(ws, live['session_id'], {'op': 'exec', 'command': ['click', '#submit']})


def test_control_identity_change_is_rejected_before_connection(monkeypatch, ws):
    live = record(ws)
    save(sessions.control(ws, live['session_id']) / 'connection.json', {'instance_id': 'replaced'})
    monkeypatch.setattr(sessions, 'Client', lambda *a, **kw: pytest.fail('Replaced instance cannot execute'))
    with pytest.raises(KitError, match='identity changed'):
        sessions.request(ws, live['session_id'], {'op': 'exec', 'command': ['snapshot']})


@pytest.mark.parametrize('sid', ['../other', 'x' * 32, '0' * 33, '', '/absolute'])
def test_session_control_path_is_not_arbitrary(ws, sid):
    with pytest.raises(KitError, match='session id'):
        sessions.control(ws, sid)


def test_status_does_not_expose_private_connection_token(ws):
    live = record(ws)
    save(sessions.control(ws, live['session_id']) / 'connection.json',
         {'token': 'secret-connection-token', 'instance_id': live['instance_id'], 'address': 'private-pipe'})
    result = json.dumps(sessions.manage(ws, 'status'))
    assert 'secret-connection-token' not in result
    assert 'private-pipe' not in result


@pytest.mark.parametrize('body', ['invalid-json', '[]', 'wrong-id', 'wrong-status', 'eof'])
def test_sent_ipc_request_bad_reply_is_unknown_and_never_repeated(ws, body):
    live = record(ws)
    directory = sessions.control(ws, live['session_id'])
    directory.mkdir(parents=True)
    token = secrets.token_bytes(32)
    # The real authenticated transport is exercised; only the worker response is controlled.
    family = 'AF_PIPE' if os.name == 'nt' else 'AF_UNIX'
    address = r'\\.\pipe\echo-test-' + uuid.uuid4().hex if os.name == 'nt' else '/tmp/echo-test-' + uuid.uuid4().hex + '.sock'
    listener = Listener(address, family=family, authkey=token)
    save(directory / 'connection.json', {'address': address, 'family': family, 'token': token.hex(),
                                         'instance_id': live['instance_id']})
    requests, errors = [], []

    def respond():
        try:
            with listener.accept() as connection:
                message = json.loads(connection.recv_bytes())
                requests.append(message)
                response = (b'{' if body == 'invalid-json' else b'[]' if body == '[]' else
                            json.dumps({'id': 'wrong' if body == 'wrong-id' else message['id'],
                                        'status': 'impossible' if body == 'wrong-status' else 'ok'}).encode())
                if body != 'eof':
                    connection.send_bytes(response)
        except BaseException as error:
            errors.append(error)
        finally:
            listener.close()

    thread = threading.Thread(target=respond, daemon=True)
    thread.start()
    with pytest.raises(KitError, match='outcome_unknown'):
        sessions.request(ws, live['session_id'], {'op': 'exec', 'command': ['click', '#submit']}, timeout=2)
    thread.join(3)
    assert not errors
    assert len(requests) == 1


def target(ws, tmp_path):
    output = tmp_path / 'output'
    output.mkdir()
    return sessions.NativeTarget(ws, output, tmp_path / 'control', {}, timeout_ms=100)


@pytest.mark.parametrize('trace', [False, True])
def test_native_target_lifetime_only_traces_when_enabled(monkeypatch, ws, tmp_path, trace):
    from echo_kit import native_transport
    engine = target(ws, tmp_path)
    engine.runtime = {'chrome': 'controlled-chrome', 'agent_browser': 'controlled-daemon'}
    engine.trace = trace
    calls = []
    processes = []
    payload = b'{"traceEvents": []}\n' * 100

    @contextmanager
    def process(*args):
        process = SimpleNamespace(done=False)
        process.poll = lambda: 0 if process.done else None
        process.wait = lambda **kwargs: setattr(process, 'done', True)
        processes.append(process)
        (engine.directory / 'profile' / 'DevToolsActivePort').write_text('12345\n/devtools/browser/test\n')
        yield process, {'pid': len(processes)}

    def daemon(action, **params):
        calls.append(action)
        if action == 'trace_stop':
            Path(params['path']).write_bytes(payload)
        return {'success': True}

    monkeypatch.setattr(sessions.launches, 'process', process)
    monkeypatch.setattr(sessions, 'matches', lambda _: True)
    monkeypatch.setattr(sessions, 'kill_tree', lambda *_: ([], False))
    monkeypatch.setattr(sessions, 'private_directory', lambda _: None)
    monkeypatch.setattr(native_transport, 'AgentConnection', lambda *args: SimpleNamespace(request=daemon))

    with engine.running('about:blank'):
        assert ('trace_start' in calls) is trace
    assert all(process.done for process in processes)
    assert ('trace_stop' in calls) is trace
    assert not list(engine.output.glob('trace-*.json'))
    artifacts = list(engine.output.glob('trace-*.json.gz'))
    if trace:
        artifact, = artifacts
        assert gzip.decompress(artifact.read_bytes()) == payload
    else:
        assert not artifacts


@pytest.mark.parametrize('entry', ['exec', 'visual'])
def test_screenshot_optimization_is_lossless(monkeypatch, ws, tmp_path, entry):
    import hashlib
    from PIL import Image

    engine = target(ws, tmp_path)
    image = Image.new('RGBA', (64, 64), (1, 2, 3, 67))
    original_sizes = []

    def daemon(action, **params):
        assert action == 'screenshot'
        path = Path(params['path'])
        image.save(path, compress_level=0)
        original_sizes.append(path.stat().st_size)
        return {'success': True, 'data': {}}

    monkeypatch.setattr(engine, 'call', daemon)
    if entry == 'exec':
        path = Path(engine.exec_screenshot(['screenshot', '--selector', '#panel'], 'exec')['images'][0])
    else:
        path = engine.output / 'visual.png'
        assert engine.screenshot(path)['sha256'] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert path.stat().st_size < original_sizes[0]
    with Image.open(path) as result:
        assert result.mode == image.mode and result.size == image.size and result.tobytes() == image.tobytes()
    assert list(engine.output.iterdir()) == [path]


def test_png_optimization_retains_original_on_equal_size_or_save_failure(monkeypatch, tmp_path):
    from PIL import Image

    path = tmp_path / 'shot.png'
    Image.new('RGB', (32, 32)).save(path, optimize=True)
    original = path.read_bytes()

    def replace(*args):
        pytest.fail('Original must be kept')

    monkeypatch.setattr(sessions.os, 'replace', replace)
    sessions.optimize_png(path)

    def fail(*args, **kwargs):
        raise OSError('PNG encoder failed')

    monkeypatch.setattr(Image.Image, 'save', fail)
    sessions.optimize_png(path)
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]


def test_png_optimization_preserves_high_bit_depth(tmp_path):
    from PIL import Image

    path = tmp_path / '16-bit.png'
    Image.new('I;16', (32, 32), 257).save(path, compress_level=0)
    original = path.read_bytes()
    assert original[24] == 16
    sessions.optimize_png(path)
    assert path.read_bytes() == original


def test_target_detects_stopped_process_before_sending_business_action(monkeypatch, ws, tmp_path):
    engine = target(ws, tmp_path)
    engine.processes = [SimpleNamespace(poll=lambda: 1)]
    engine.connection = SimpleNamespace(request=lambda *a, **kw: pytest.fail('Must not send to a stopped browser'))
    with pytest.raises(KitError, match='automatic recreation is disabled'):
        engine.command(['click', '#submit'])


def test_target_unknown_action_does_not_retry_or_expose_browser_error(monkeypatch, ws, tmp_path):
    engine = target(ws, tmp_path)
    calls = []

    def unknown(action, **params):
        calls.append((action, params))
        return {'success': False, 'code': 'outcome_unknown', 'error': 'secret-form-value'}

    engine.connection = SimpleNamespace(request=unknown)
    with pytest.raises(KitError) as caught:
        engine.command(['click', '#submit'])
    assert caught.value.details['outcome_unknown'] is True
    assert 'secret-form-value' not in str(caught.value)
    assert calls == [('click', {'selector': '#submit'})]


def test_target_rejects_foreign_baseline_before_browser_read(ws, tmp_path):
    engine = target(ws, tmp_path)
    foreign = tmp_path / 'private.png'
    foreign.write_bytes(b'private evidence')
    engine.connection = SimpleNamespace(request=lambda *a, **kw: pytest.fail('Foreign baseline must not be read'))
    with pytest.raises(KitError, match='baseline.*observation session'):
        engine.command(['diff', 'screenshot', '--baseline', str(foreign), '--output', str(engine.output / 'diff.png')])


@pytest.mark.parametrize('command', [['screenshot', '{outside}'], ['trace', 'stop', '{outside}']])
def test_target_cannot_write_artifacts_outside_its_unit(ws, tmp_path, command):
    engine = target(ws, tmp_path)
    engine.connection = SimpleNamespace(request=lambda *a, **kw: pytest.fail('Foreign output must not be written'))
    with pytest.raises(KitError, match='owned observation directory'):
        engine.command([value.format(outside=tmp_path / 'foreign.png') for value in command])


def test_explicit_page_read_is_not_persisted_in_receipt():
    response = {'id': 'read-1', 'status': 'ok', 'images': [], 'data': {'value': 'private-input'},
                'session_id': 'session', 'operation_id': 'operation'}
    saved = sessions.receipt(response, 'exec')
    assert 'private-input' not in json.dumps(saved)
    assert saved['operation_id'] == 'operation'
    assert response['data']['value'] == 'private-input'


def test_legacy_configuration_requires_explicit_start_mode(monkeypatch, ws):
    ws.cfg['browser'] = {'endpoint': 'ws://localhost:3109/'}
    monkeypatch.setattr(sessions, 'start', lambda *a, **kw: pytest.fail('Migration must be resolved before startup'))
    monkeypatch.setattr(browser, '_legacy_manage', lambda *a, **kw: pytest.fail('Do not silently use compatibility'))
    with pytest.raises(KitError, match='explicit backend'):
        browser.manage(ws, 'up')


def test_compatibility_does_not_silently_ignore_native_preparation(monkeypatch, ws):
    monkeypatch.setattr(browser, '_legacy_manage', lambda *a, **kw: pytest.fail('Must reject before starting a container'))
    with pytest.raises(KitError, match='not a native session'):
        browser.manage(ws, 'up', backend='playwright', url='http://localhost:5173', services=['web'])
    with pytest.raises(KitError, match='not a native session'):
        browser.manage(ws, 'down', backend='playwright', sid='a' * 32)


def test_explicit_native_mode_is_forwarded_without_mutating_shared_config(monkeypatch, ws):
    original = {'endpoint': 'ws://localhost:3109/'}
    ws.cfg['browser'] = original
    seen = []

    def native(workspace, action, **options):
        seen.append((workspace.cfg['browser']['backend'], action, options))
        return {'backend': 'agent-browser'}

    monkeypatch.setattr(sessions, 'manage', native)
    assert browser.manage(ws, 'up', backend='agent-browser', url='http://localhost:5173')['backend'] == 'agent-browser'
    assert seen == [('agent-browser', 'up', {'url': 'http://localhost:5173'})]
    assert ws.cfg['browser'] is original


@pytest.fixture
def worker_harness(monkeypatch, ws, request):
    """Run the real authenticated coordinator loop, with an inert browser facade."""
    from echo_kit import auth, native_runtime, services, storage_metadata, tray, workspace_index
    options = getattr(request, 'param', {})
    ready = threading.Event()
    stop = threading.Event()
    calls, updates, failures = [], [], []
    sid = sessions.session_key(ws)
    directory = sessions.control(ws, sid)
    directory.mkdir(parents=True)
    settings = {'workspace': str(ws.root), 'environment': ws.environment, 'actor': ws.actor,
                'session_id': sid, 'instance_id': uuid.uuid4().hex, 'url': 'http://localhost:5173/',
                'services': [], 'auth_name': 'test' if 'auth' in options else None, 'offline': True, 'visual': None,
                'timeout_ms': 100, 'generation': sessions.launches.gate()}
    if 'trace' in options:
        settings['trace'] = options['trace']
    save(directory / 'settings.json', settings)

    class Journal:
        def protect_evidence(self, *args, **kwargs):
            pass

        def update(self, oid, **values):
            updates.append((oid, values))

    class Services:
        def __init__(self, workspace):
            pass

        def _plan(self, names, jobs):
            return [], 0

        @contextmanager
        def reservation(self, *args, **kwargs):
            yield 'controlled-operation', lambda: None

    class Engine:
        def __init__(self, *args, **kwargs):
            assert kwargs['trace'] is options.get('trace', False)
            self.identities = [fingerprint(os.getpid())]
            self.endpoint = 'ws://127.0.0.1:1/owned'
            self.viewport_size = {'width': 1440, 'height': 900}

        @contextmanager
        def running(self, url):
            yield self

        def _alive(self):
            if stop.is_set():
                raise KitError('Controlled test teardown')

        def command(self, command):
            calls.append(command)
            if command == ['click', '#unknown']:
                error = KitError('Native action failed: outcome_unknown')
                error.details = {'outcome_unknown': True}
                raise error
            if command == ['click', '#unexpected']:
                raise RuntimeError('private runtime details')
            if command == ['get', 'text', '#large']:
                return {'success': True, 'data': 'x' * (sessions.MAX_BYTES // 2)}
            return {'success': True, 'data': {'text': 'controlled-private-input'}}

        def exec_screenshot(self, command, observation_id, reference_token):
            calls.append(command)
            path = observation_id + '.png'
            if '--ready-selector' in command:
                raise sessions.PageNotReady({'reason': 'target_missing'}, [path])
            return {'data': {}, 'images': [path]}

        def call(self, action, **values):
            calls.append((action, values))
            if action == 'state_load':
                return {'success': True, 'data': options.get('loaded', {'loaded': True, 'skippedOrigins': []})}
            return {'success': True, 'data': {}}

    original_save = sessions.save

    def notifying_save(path, value):
        original_save(path, value)
        if Path(path).name == 'ready.json':
            ready.set()

    monkeypatch.setattr(sessions, 'save', notifying_save)
    monkeypatch.setattr(sessions, 'Journal', Journal)
    monkeypatch.setattr(sessions, 'NativeTarget', Engine)
    monkeypatch.setattr(services, 'Services', Services)
    monkeypatch.setattr(native_runtime, 'prepare', lambda **kw: {'agent_browser_version': '0.43.0', 'chrome_version': '157.0.8103.78'})
    monkeypatch.setattr(storage_metadata, 'own', lambda *a, **kw: None)
    monkeypatch.setattr(workspace_index, 'remember', lambda *a, **kw: None)
    monkeypatch.setattr(tray, 'notify', lambda *a, **kw: None)
    monkeypatch.setattr(auth, 'authenticate', lambda *a, **kw: ({}, options.get('auth')))

    def run():
        try:
            sessions.worker(directory / 'settings.json')
        except BaseException as error:
            if not stop.is_set():
                failures.append(error)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    assert ready.wait(3), 'Coordinator did not become ready'
    prepared = read(directory / 'ready.json')
    assert prepared['status'] == ('failed' if options.get('expect_failure') else 'ready')
    harness = SimpleNamespace(ws=ws, sid=sid, directory=directory, worker=worker,
                              calls=calls, updates=updates, failures=failures, prepared=prepared)
    try:
        yield harness
    finally:
        if worker.is_alive():
            try:
                sessions.request(ws, sid, {'op': 'close'}, timeout=1)
            except (OSError, KitError):
                stop.set()
        worker.join(3)
        assert not worker.is_alive(), 'Coordinator did not close'


@pytest.mark.parametrize('invalid', [None, b'{not-json', b'[]'])
def test_coordinator_survives_disconnected_or_malformed_client(worker_harness, invalid):
    h = worker_harness
    metadata = read(h.directory / 'connection.json')
    with Client(metadata['address'], family=metadata['family'], authkey=bytes.fromhex(metadata['token'])) as connection:
        if invalid is not None:
            connection.send_bytes(invalid)
    result = sessions.request(h.ws, h.sid, {'op': 'exec', 'command': ['snapshot']}, timeout=2)
    assert result['status'] == 'ok'
    assert h.calls == [['snapshot']]
    assert not h.failures


def test_coordinator_preserves_unknown_outcome_and_does_not_repeat(worker_harness):
    h = worker_harness
    response = sessions.request(h.ws, h.sid, {'op': 'exec', 'command': ['click', '#unknown']}, timeout=2)
    assert response['status'] == 'blocked'
    assert h.calls == [['click', '#unknown']]
    assert h.updates == [('controlled-operation', {'requires_resolution': True})]
    assert h.worker.is_alive()


def test_coordinator_rejects_reused_ids_without_replaying_action(worker_harness):
    h = worker_harness
    message = {'id': 'same-action', 'op': 'exec', 'command': ['click', '#submit']}
    assert sessions.request(h.ws, h.sid, message, timeout=2)['status'] == 'ok'
    assert sessions.request(h.ws, h.sid, message, timeout=2)['status'] == 'blocked'
    assert h.calls == [['click', '#submit']]


def test_invalid_close_does_not_close_existing_context(worker_harness):
    h = worker_harness
    assert sessions.request(h.ws, h.sid, {'id': '', 'op': 'close'}, timeout=2)['status'] == 'blocked'
    assert sessions.request(h.ws, h.sid, {'op': 'exec', 'command': ['snapshot']}, timeout=2)['status'] == 'ok'
    assert h.worker.is_alive()


def test_coordinator_delivers_explicit_read_without_persisting_body(worker_harness):
    h = worker_harness
    response = sessions.request(h.ws, h.sid, {'op': 'exec', 'command': ['get', 'text', '#panel']}, timeout=2)
    assert response['data'] == {'text': 'controlled-private-input'}
    latest = h.ws.state / 'observations/controlled-operation/latest.json'
    assert 'controlled-private-input' not in latest.read_text()
    assert read(latest)['status'] == 'ok'


@pytest.mark.parametrize('worker_harness', [{}, {'trace': True}], indirect=True)
def test_batch_returns_ordered_steps_and_images_without_persisting_page_data(worker_harness):
    h = worker_harness
    commands = [['get', 'text', '#panel'], ['screenshot'], ['screenshot']]
    payload = {'id': 'batch-once', 'op': 'batch', 'commands': commands}
    result = sessions.request(h.ws, h.sid, payload, timeout=2)
    assert result['status'] == 'ok'
    live = read(h.ws.state / 'native-browsers' / (h.sid + '.json'))
    expected = 'chrome-trace-events+gzip' if read(h.directory / 'settings.json').get('trace') else 'none'
    assert result['trace_format'] == live['trace_format'] == expected
    first, second, third = result['steps']
    assert first == {'index': 0, 'command': 'get', 'status': 'ok', 'images': [],
                     'data': {'text': 'controlled-private-input'}}
    assert [step['index'] for step in (second, third)] == [1, 2]
    assert result['images'] == second['images'] + third['images']
    assert len(set(result['images'])) == 2
    latest = read(h.ws.state / 'observations/controlled-operation/latest.json')
    assert all('data' not in step for step in latest['steps'])
    assert 'controlled-private-input' not in json.dumps(latest)
    assert sessions.request(h.ws, h.sid, payload, timeout=2)['status'] == 'blocked'
    assert h.calls == commands


@pytest.mark.parametrize('failing_command,expected', [
    (['click', '#unknown'], 'outcome_unknown'),
    (['click', '#unexpected'], 'Native request failed'),
    (['screenshot', '--ready-selector', '#missing'], 'The expected page element did not appear'),
])
def test_batch_stops_at_first_failure_and_keeps_prior_images(worker_harness, failing_command, expected):
    h = worker_harness
    commands = [['screenshot'], failing_command, ['click', '#never']]
    result = sessions.request(h.ws, h.sid, {'op': 'batch', 'commands': commands}, timeout=2)
    first, failure = result['steps']
    assert first['status'] == 'ok'
    assert failure['status'] == result['status'] == 'blocked'
    assert expected in result['error'] == failure['error']
    assert result['images'] == first['images'] + failure['images']
    assert h.calls == commands[:2]
    if failing_command[0] == 'screenshot':
        assert result['page_check'] == failure['page_check'] == {'reason': 'target_missing'}
        assert failure['images'] == failure['diagnostic_images']
    if expected == 'outcome_unknown':
        assert h.updates == [('controlled-operation', {'requires_resolution': True})]


@pytest.mark.parametrize('commands', [[], {}, [['snapshot']] * 51, [['snapshot'], 'click'], [[]], [['click', None]], [['click', '\x00']]])
def test_batch_rejects_invalid_command_arrays_before_running_anything(worker_harness, commands):
    h = worker_harness
    result = sessions.request(h.ws, h.sid, {'op': 'batch', 'commands': commands}, timeout=2)
    assert result['status'] == 'blocked'
    assert 'command token arrays' in result['error']
    assert not h.calls


def test_batch_response_keeps_transport_size_limit(worker_harness):
    h = worker_harness
    command = ['get', 'text', '#large']
    result = sessions.request(h.ws, h.sid, {'op': 'batch', 'commands': [command, command]}, timeout=2)
    assert result['status'] == 'blocked'
    assert result['error'] == 'Response too large; narrow the request'
    assert h.calls == [command, command]


def test_unresponsive_unauthenticated_client_does_not_block_other_clients(worker_harness):
    h = worker_harness
    metadata = read(h.directory / 'connection.json')
    stalled = Client(metadata['address'], family=metadata['family'], authkey=None)
    try:
        response = sessions.request(h.ws, h.sid, {'op': 'exec', 'command': ['snapshot']}, timeout=2)
        assert response['status'] == 'ok'
        assert h.calls == [['snapshot']]
    finally:
        stalled.close()


def test_wrong_authentication_does_not_stop_accepting_clients(worker_harness):
    h = worker_harness
    metadata = read(h.directory / 'connection.json')
    with pytest.raises(AuthenticationError):
        Client(metadata['address'], family=metadata['family'], authkey=b'incorrect-authentication-key')
    response = sessions.request(h.ws, h.sid, {'op': 'exec', 'command': ['snapshot']}, timeout=2)
    assert response['status'] == 'ok'
    assert h.calls == [['snapshot']]


def test_concurrent_clients_receive_only_their_own_replies(worker_harness):
    h = worker_harness
    ready = threading.Barrier(6)

    def execute(index):
        ready.wait(3)
        return sessions.request(h.ws, h.sid, {'id': f'client-{index}', 'op': 'exec',
                                              'command': ['get', 'text', f'#item-{index}']}, timeout=3)

    with ThreadPoolExecutor(max_workers=6) as executor:
        results = list(executor.map(execute, range(6)))
    assert [value['id'] for value in results] == [f'client-{index}' for index in range(6)]
    assert all(value['status'] == 'ok' for value in results)
    assert len(h.calls) == 6


def test_client_authentication_timeout_is_before_business_execution(tmp_path):
    family = 'AF_PIPE' if os.name == 'nt' else 'AF_UNIX'
    address = r'\\.\pipe\echo-kit-stall-' + uuid.uuid4().hex if os.name == 'nt' else '/tmp/echo-kit-stall-' + uuid.uuid4().hex + '.sock'
    listener = Listener(address, family=family, authkey=None)
    release = threading.Event()
    received, errors = [], []

    def accept_without_challenge():
        try:
            with listener.accept() as connection:
                release.wait(2)
                if connection.poll(.1):
                    try:
                        received.append(connection.recv_bytes())
                    except EOFError:
                        pass
        except (OSError, EOFError) as error:
            errors.append(error)
        finally:
            listener.close()

    server = threading.Thread(target=accept_without_challenge, daemon=True)
    server.start()
    try:
        with pytest.raises(KitError, match='before sending.*no action was executed'):
            sessions.connect_client(address, family=family, authkey=b'never-sent', timeout=.05)
    finally:
        release.set()
        server.join(3)
    assert not received


VALID_STATE = {'cookies': [{'name': 'session', 'value': 'private-cookie', 'domain': 'localhost', 'path': '/',
                            'expires': -1, 'httpOnly': True, 'secure': False, 'sameSite': 'Lax'}],
               'origins': [{'origin': 'http://localhost:5173',
                            'localStorage': [{'name': 'identity', 'value': 'private-local-storage'}]}]}


def test_supported_browser_authentication_state_contract():
    assert sessions.storage_state(VALID_STATE) == VALID_STATE
    assert sessions.storage_state({'storage_state': VALID_STATE}) == VALID_STATE


@pytest.mark.parametrize('field,value', [('httpOnly', 'false'), ('secure', 1), ('expires', float('nan')),
                                        ('expires', float('inf')), ('sameSite', 'unexpected')])
def test_cookie_attribute_types_are_validated_before_native_import(field, value):
    state = {'cookies': [{**VALID_STATE['cookies'][0], field: value}], 'origins': []}
    with pytest.raises(KitError, match='cookie attributes'):
        sessions.storage_state(state)


@pytest.mark.parametrize('origin', [None, 42, [], 'http://localhost:invalid'])
def test_invalid_origin_type_or_port_is_a_clean_authentication_error(origin):
    with pytest.raises(KitError, match='authentication origin'):
        sessions.storage_state({'cookies': [], 'origins': [{'origin': origin, 'localStorage': []}]})


@pytest.mark.parametrize('value', [None, 'opaque-token', {'token': 'private-token'}, {'cookies': {}},
    {'cookies': [], 'origins': {}}, {'cookies': [None], 'origins': []},
    {'cookies': [{'name': 'session', 'value': 'secret', 'domain': 'localhost', 'path': 'relative'}], 'origins': []},
    {'cookies': [], 'origins': [{'origin': 'https://user:password@example.com', 'localStorage': []}]},
    {'cookies': [], 'origins': [{'origin': 'file:///private', 'localStorage': []}]},
    {'cookies': [], 'origins': [{'origin': 'https://example.com/path', 'localStorage': []}]},
    {'cookies': [], 'origins': [{'origin': 'https://example.com', 'localStorage': [{'name': 'a', 'value': 3}]}]},
    {'cookies': [], 'origins': [{'origin': 'https://example.com', 'localStorage': [], 'sessionStorage': []}]},
])
def test_unsupported_authentication_is_rejected_without_echoing_secrets(value):
    with pytest.raises(KitError) as caught:
        sessions.storage_state(value)
    assert 'private-token' not in str(caught.value)
    assert 'user:password' not in str(caught.value)


@pytest.mark.parametrize('worker_harness', [{'auth': VALID_STATE}], indirect=True)
def test_authentication_is_loaded_privately_then_target_url_is_restored(worker_harness):
    h = worker_harness
    assert h.calls[0][0] == 'state_load'
    assert h.calls[1] == ('navigate', {'url': 'http://localhost:5173/'})
    assert not (h.directory / 'authentication.json').exists()
    public = h.ws.state / 'native-browsers' / (h.sid + '.json')
    assert 'private-cookie' not in public.read_text()
    assert 'private-local-storage' not in public.read_text()


@pytest.mark.parametrize('worker_harness', [
    {'auth': VALID_STATE, 'loaded': {'loaded': True, 'skippedOrigins': ['http://localhost:5173']}, 'expect_failure': True},
    {'auth': VALID_STATE, 'loaded': {'loaded': False, 'skippedOrigins': []}, 'expect_failure': True},
], indirect=True)
def test_incomplete_authentication_does_not_mark_session_ready(worker_harness):
    h = worker_harness
    assert h.prepared['status'] == 'failed'
    assert 'not completely restored' in h.prepared['error']
    assert not (h.directory / 'authentication.json').exists()
    assert len(h.calls) == 1
