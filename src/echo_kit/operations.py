"""Per-user operation journal. File locks guard transactions, never business work."""
import math
import os
import sys
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from urllib.parse import urlsplit

from filelock import FileLock, Timeout

from .core import KitError, _retry_windows_sharing, read, save, safe_name
from .processes import fingerprint, identity_exited, matches

_held = ContextVar('echo_operations', default=())


def data_root():
    if os.environ.get('ECHO_KIT_DATA_HOME'):
        return Path(os.environ['ECHO_KIT_DATA_HOME']).resolve()
    if os.name == 'nt':
        base = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local'))
    elif sys.platform == 'darwin':
        base = Path.home() / 'Library/Application Support'
    else:
        base = Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share'))
    return base / 'echo-kit'


def canonical_path(path):
    return os.path.normcase(str(Path(path).resolve()))


def endpoint(url=None, host=None, port=None):
    if url:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port or (443 if parsed.scheme in ('https', 'wss') else 80)
    host = (host or '127.0.0.1').lower().strip('[]')
    if host in ('localhost', '127.0.0.1', '::1', '0.0.0.0', '::'):
        host = 'loopback'
    if not port:
        raise KitError('Resource requires a port, URL or resource_id')
    return f'endpoint:{host}:{int(port)}'


def service_names(ws, names):
    result = []
    def visit(name, stack):
        if name in stack:
            raise KitError('Service dependency cycle')
        if name not in ws.cfg.get('services', {}):
            raise KitError('Unknown service: ' + name)
        for dep in ws.cfg['services'][name].get('depends', []):
            visit(dep, stack + [name])
        if name not in result:
            result.append(name)
    for name in names:
        visit(name, [])
    return result


def service_resources(ws, names, builds=True, access='exclusive'):
    resources = {}
    for name in service_names(ws, names):
        spec = ws.cfg['services'][name]
        ready = spec.get('ready', {})
        keys = []
        if spec.get('port') or ready.get('port'):
            keys.append(endpoint(host=ready.get('host'), port=spec.get('port') or ready['port']))
        if ready.get('url'):
            keys.append(endpoint(url=ready['url']))
        if spec.get('resource_id'):
            keys.append('service:' + spec['resource_id'])
        if not keys:
            raise KitError('Service requires resource_id when no endpoint is declared: ' + name)
        if spec.get('mode', 'managed') != 'external':
            from .service_registry import key
            keys.append('instance:' + key(ws, name))
        resources.update({key: access for key in keys})
        if builds and spec.get('prepare') and spec.get('mode', 'managed') != 'external':
            resources['build:' + canonical_path(ws.project(spec.get('project')))] = 'exclusive'
    return resources


def browser_resource(ws):
    cfg = ws.cfg.get('browser', {})
    if cfg.get('backend', 'agent-browser') == 'agent-browser':
        from .native_sessions import session_key
        return native_browser_resource(ws, session_key(ws))
    return endpoint(url=cfg['endpoint']) if cfg.get('endpoint') else endpoint(port=cfg.get('port', 19323))


def native_browser_resource(ws, session_id):
    """Stable native identity; no dependence on legacy Docker viewer/control ports."""
    return 'native-browser:' + ws.identity + ':' + safe_name(session_id)


def browser_resources(ws):
    keys = {browser_resource(ws): 'shared'}
    if ws.cfg.get('browser', {}).get('backend', 'agent-browser') == 'agent-browser':
        return keys
    if not ws.cfg.get('browser', {}).get('endpoint'):
        state = read(ws.state / 'browser.json', {})
        cfg = ws.cfg.get('browser', {})
        if not cfg.get('headless', False):
            keys[endpoint(port=cfg.get('viewer_port', 19324))] = 'shared'
        if state.get('viewer_url'):
            keys[endpoint(url=state['viewer_url'])] = 'shared'
        if state.get('endpoint'):
            keys[endpoint(url=state['endpoint'])] = 'shared'
        if state.get('id'):
            keys['container:' + state['id']] = 'shared'
    return keys


class ResourceBusy(KitError):
    def __init__(self, blockers):
        super().__init__('Resources occupied; operation not executed')
        self.details = {'reason': 'resource_busy', 'occupants': blockers}


class Journal:
    def __init__(self):
        self.root = data_root() / 'operations'
        self.archive = self.root / 'archive'
        self.root.mkdir(parents=True, exist_ok=True)

    def lock(self):
        return FileLock(str(self.root / 'journal.lock'), timeout=5)

    def protect_evidence(self, oid, path):
        """Attach the fresh, uniquely named observation directory before writers run."""
        resource = 'storage.unit:' + canonical_path(path)
        with self.lock():
            record = self._read(oid)
            if record['state'] != 'running' or record['identity']['pid'] != os.getpid():
                raise KitError('Evidence registration requires its live operation owner')
            record['resources'][resource] = record['held'][resource] = 'shared'
            record['evidence'] = str(path)
            save(self.file(oid), record)
        for current, held in _held.get():
            if current == oid:
                held[resource] = 'shared'

    def _active_file(self, oid):
        return self.root / (safe_name(oid) + '.json')

    def file(self, oid):
        active = self._active_file(oid)
        archived = self.archive / active.name
        return archived if not active.exists() and archived.exists() else active

    def _save(self, record):
        active = self._active_file(record['id'])
        archived = self.archive / active.name
        # Publish the new record before removing its old location so readers
        # always find a copy, and a failed archive write leaves the lease intact.
        if record['state'] == 'finished' and not record['held']:
            save(archived, record)
            _retry_windows_sharing(lambda: active.unlink(missing_ok=True))
        else:
            save(active, record)
            _retry_windows_sharing(lambda: archived.unlink(missing_ok=True))

    def _read(self, oid):
        active = self._active_file(oid)
        missing = object()
        try:
            value = read(active, missing)
            if value is missing:
                value = read(self.archive / active.name)
        except (OSError, ValueError) as error:
            raise KitError('Cannot read operation record: ' + oid) from error
        if value is None:
            raise KitError('Unknown operation: ' + oid)
        if (not isinstance(value, dict) or value.get('id') != oid
                or value.get('state') not in ('running', 'needs_cleanup', 'finished')
                or not isinstance(value.get('held'), dict)
                or any(not isinstance(key, str) or mode not in ('shared', 'exclusive')
                       for key, mode in value['held'].items())
                or not isinstance(value.get('identity'), dict)
                or type(value.get('started')) not in (int, float) or not math.isfinite(value['started'])
                or (value.get('finished') is not None and
                    (type(value['finished']) not in (int, float) or not math.isfinite(value['finished'])))
                or not isinstance(value.get('children', []), list)
                or any(not isinstance(child, dict) for child in value.get('children', []))):
            raise KitError('Invalid operation record: ' + oid)
        return value

    def show(self, oid):
        return self._describe(self._read(oid))

    def _describe(self, value):
        value['owner_alive'] = matches(value['identity'])
        value['children_alive'] = any(matches(child) for child in value.get('children', []))
        if value['held'] and not value['owner_alive']:
            value['state'] = 'needs_cleanup'
        value['duration'] = (value.get('finished') or time.time()) - value['started']
        value['query'] = 'echo-kit operations show ' + value['id']
        return value

    def _paths(self, unfinished=False):
        paths = {path.stem: path for path in self.root.glob('*.json')}
        if not unfinished and self.archive.is_dir():
            for path in self.archive.glob('*.json'):
                paths.setdefault(path.stem, path)
        return [paths[oid] for oid in sorted(paths)]

    def list(self, unfinished=False):
        result = []
        for path in self._paths(unfinished):
            value = self._read(path.stem)
            if unfinished and value['state'] == 'finished' and value['held'] == {}:
                continue
            result.append(self._describe(value))
        return result

    def acquire(self, ws, action, resources, run_id=None, evidence=None):
        from . import __version__
        from .launches import admitted_generation, checkpoint, launch_lock
        with launch_lock(self.lock()):
            blockers = [r for r in self.list(unfinished=True) if r['held'] and any(
                key in r['held'] and ('exclusive' in (mode, r['held'][key]))
                for key, mode in resources.items())]
            if blockers:
                raise ResourceBusy(blockers)
            checkpoint()
            oid = uuid.uuid4().hex
            record = {'id': oid, 'actor': getattr(ws, 'actor', None), 'workspace': str(ws.root),
                      'tool_version': __version__,
                      'environment': ws.environment, 'action': action, 'resources': resources,
                      'held': resources.copy(), 'started': time.time(), 'identity': fingerprint(os.getpid()),
                      'run_id': run_id, 'evidence': str(evidence) if evidence else None,
                      'state': 'running', 'events': [{'time': time.time(), 'action': action, 'state': 'started'}]}
            if admitted_generation() is not None:
                record['launch_generation'] = admitted_generation()
            save(self._active_file(oid), record)
            return oid

    def update(self, oid, **fields):
        with self.lock():
            record = self._read(oid)
            record.update(fields)
            self._save(record)

    def release_builds(self, oid):
        with self.lock():
            record = read(self.file(oid))
            record['held'] = {key: mode for key, mode in record['held'].items() if not key.startswith('build:')}
            save(self.file(oid), record)
        for current, held in _held.get():
            if current == oid:
                for key in list(held):
                    if key.startswith('build:'):
                        del held[key]

    def downgrade_services(self, oid, resources):
        """Only downgrade already-held leases, in one journal transaction."""
        with self.lock():
            record = read(self.file(oid))
            for key, mode in resources.items():
                if key not in record['held'] or (record['held'][key] == 'shared' and mode == 'exclusive'):
                    raise KitError('Invalid service lease transition')
                record['held'][key] = mode
            record['held'] = {k: v for k, v in record['held'].items() if not k.startswith('build:')}
            save(self.file(oid), record)
        for current, held in _held.get():
            if current == oid:
                held.clear()
                held.update(record['held'])

    def event(self, oid, action, state, **details):
        with self.lock():
            record = read(self.file(oid))
            record['events'].append({'time': time.time(), 'action': action, 'state': state, **details})
            save(self.file(oid), record)

    def release(self, oid, result='completed', retain=False):
        with self.lock():
            record = self._read(oid)
            children = record.get('children', [])
            live_children = (any(not identity_exited(child) for child in children) if result == 'emergency_interrupted'
                             else any(matches(child) for child in children))
            retain = retain or record.get('requires_resolution', False) or live_children
            record.update(state='needs_cleanup' if retain else 'finished', result=result)
            record['events'].append({'time': time.time(), 'action': record['action'], 'state': record['state']})
            if not retain:
                record.update(held={}, finished=time.time())
            self._save(record)

    def release_after_emergency(self, records, uncertain_operations):
        """Reclaim only proven abandoned reservations with no pending business cleanup."""
        candidates = [record for record in records if record['held']]
        if not candidates:
            return []
        unresolved = []
        try:
            with FileLock(str(self.root / 'journal.lock'), timeout=0):
                for previous in candidates:
                    try:
                        record = self._read(previous['id'])
                        if not record['held']:
                            continue
                        evidence = Path(record['evidence']) if record.get('evidence') else None
                        if (record['identity'] != previous['identity'] or record.get('requires_resolution')
                                or record['id'] in uncertain_operations
                                or (record.get('run_id') and (not evidence or not evidence.is_dir()))
                                or (evidence and (evidence / 'active.json').exists())
                                or (record.get('result') != 'emergency_interrupted' and not identity_exited(record['identity']))
                                or any(not identity_exited(child) for child in record.get('children', []))):
                            unresolved.append(record)
                            continue
                        record.update(state='finished', held={}, finished=time.time(), result='emergency_stopped')
                        record['events'].append({'time': record['finished'], 'action': 'emergency.stop', 'state': 'finished'})
                        self._save(record)
                    except (KitError, OSError, ValueError, KeyError, TypeError):
                        unresolved.append(previous)
        except Timeout:
            return candidates
        return unresolved

    def resolve(self, oid, note):
        if not note or not note.strip():
            raise KitError('A reservation release note describing the checks and reason is required')
        with self.lock():
            record = self.show(oid)
            if record['owner_alive'] or record['children_alive']:
                raise KitError('Operation process is still alive; cannot resolve')
            if not record['held'] and record.get('state') == 'finished':
                raise KitError('Operation is already released')
            record.update(held={}, state='finished', finished=time.time(), resolution_note=note,
                          result='manually_resolved')
            record['events'].append({'time': time.time(), 'action': 'manual_resolution', 'state': 'finished'})
            self._save(record)
        return record

    def claim_cleanup(self, oid, ws, path):
        from .launches import admitted_generation, launch_lock
        with launch_lock(self.lock()):
            record = self.show(oid)
            if (canonical_path(record['workspace']) != canonical_path(ws.root) or record['evidence'] != str(path)
                    or record['environment'] != ws.environment):
                raise KitError('Cleanup does not belong to this run')
            if record['owner_alive'] or record['children_alive']:
                raise KitError('Operation process is still alive')
            if not record['held']:
                raise KitError('Operation already released')
            record.update(identity=fingerprint(os.getpid()), state='running', launch_generation=admitted_generation())
            record['events'].append({'time': time.time(), 'action': 'cleanup', 'state': 'started'})
            save(self.file(oid), record)


def check_legacy(ws):
    for file in ws.runs.glob('*/active.json'):
        record = read(file.parent / 'run.json', {})
        if not record.get('operation_id'):
            raise KitError('Unfinished legacy run requires cleanup: ' + file.parent.name)


def track_child(identity):
    journal = Journal()
    for oid, _ in _held.get():
        with journal.lock():
            record = read(journal.file(oid))
            record.setdefault('children', []).append(identity)
            save(journal.file(oid), record)


@contextmanager
def bind_operation(oid):
    if not oid:
        yield
        return
    token = _held.set((*_held.get(), (oid, Journal().show(oid)['held'])))
    try:
        yield
    finally:
        _held.reset(token)


def activity(action, state, **details):
    if _held.get():
        Journal().event(_held.get()[-1][0], action, state, **details)


@contextmanager
def operation(ws, action, resources, run_id=None, evidence=None):
    from .launches import EmergencyInterrupted, checkpoint
    checkpoint()
    from .storage_config import writer_resources
    resources = {**resources, **writer_resources(ws, action, evidence)}
    try:
        check_legacy(ws)
    except KitError as error:
        if evidence:
            from .runs import report
            record = read(Path(evidence) / 'run.json')
            record.update(status='blocked', reason=str(error), finished=time.time())
            save(Path(evidence) / 'run.json', record)
            report(evidence)
        raise
    journal = Journal()
    # Nested service preparation is covered by the enclosing verify reservation.
    for oid, held in reversed(_held.get()):
        if resources and all(key in held and (held[key] == 'exclusive' or mode == 'shared')
                             for key, mode in resources.items()):
            journal.event(oid, action, 'started')
            try:
                yield oid
            except BaseException:
                journal.event(oid, action, 'failed')
                raise
            else:
                journal.event(oid, action, 'completed')
            return
    resources = dict(resources)
    try:
        oid = journal.acquire(ws, action, resources, run_id, evidence)
    except ResourceBusy as error:
        if evidence:
            from .runs import report
            record = read(Path(evidence) / 'run.json')
            record.update(status='blocked', finished=time.time(), **error.details)
            save(Path(evidence) / 'run.json', record)
            report(evidence)
        raise
    token = _held.set((*_held.get(), (oid, resources)))
    result = 'completed'
    try:
        yield oid
    except EmergencyInterrupted:
        result = 'emergency_interrupted'
        raise
    except BaseException:
        result = 'failed'
        raise
    finally:
        _held.reset(token)
        active = evidence is not None and (Path(evidence) / 'active.json').exists()
        if evidence and result != 'emergency_interrupted':
            result = read(Path(evidence) / 'run.json', {}).get('status', result)
        journal.release(oid, result, retain=active)
