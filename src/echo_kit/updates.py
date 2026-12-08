"""Latest stable release discovery and single-command execution through uv."""
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import time
import uuid
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.error import URLError
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from filelock import FileLock, Timeout
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import (InvalidSdistFilename, InvalidWheelFilename, parse_sdist_filename,
                             parse_wheel_filename)
from packaging.version import InvalidVersion, Version

from . import __version__
from .core import KitError, read, save
from .documentation import PACKAGE
from .operations import data_root

INDEX = 'https://pypi.org/simple'
METADATA = 'https://pypi.org/pypi/' + PACKAGE + '/json'
CHECK_WAIT_SECONDS = 3
FETCH_TIMEOUT_SECONDS = 5
ERROR_CACHE_SECONDS = 60
SUCCESS_CACHE_SECONDS = 1800
MAX_METADATA_BYTES = 4 * 1024 * 1024
MIN_RUNTIME = Version('0.4.0')


def offline(requested=False):
    return requested or any(os.environ.get(key, '').lower() in ('1', 'true', 'yes')
                            for key in ('ECHO_KIT_OFFLINE', 'UV_OFFLINE'))


def release_version(value):
    try:
        parsed = Version(value)
    except (InvalidVersion, TypeError):
        raise KitError('Invalid release version')
    if (parsed.is_prerelease or parsed.is_devrelease or parsed.local or parsed.epoch
            or len(parsed.release) != 3 or parsed < MIN_RUNTIME):
        raise KitError('Automatic execution requires a stable Echo Kit version >= 0.4.0')
    return str(parsed)


def _fetch_timeout():
    try:
        timeout = float(os.environ.get('ECHO_KIT_UPDATE_TIMEOUT', ''))
        if math.isfinite(timeout) and 0 < timeout <= 60:
            return timeout
    except ValueError:
        pass
    return FETCH_TIMEOUT_SECONDS


def _index_url():
    index = os.environ.get('ECHO_KIT_INDEX_URL', '').strip()
    if not index:
        return INDEX
    try:
        parts = urlsplit(index)
        if (parts.scheme == 'https' and parts.hostname and parts.username is None
                and parts.password is None and parts.port != 0
                and not any(char.isspace() or ord(char) < 32 or ord(char) == 127
                            or char in '\\?#' for char in index)):
            return index.rstrip('/')
    except ValueError:
        pass
    raise KitError('ECHO_KIT_INDEX_URL must be a valid https:// URL without credentials')


class _HTTPSRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != 'https' or target.username is not None or target.password is not None:
            raise URLError('Release metadata redirect must use HTTPS without credentials')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


urlopen = build_opener(_HTTPSRedirectHandler()).open


def _stable(version):
    return not (version.is_prerelease or version.is_devrelease or version.local)


def _pypi_releases(raw):
    if not isinstance(raw, dict):
        raise ValueError('Invalid release metadata')
    releases = raw.get('releases')
    if not isinstance(releases, dict):
        raise ValueError('Invalid release metadata')
    candidates = {}
    for name, artifacts in releases.items():
        try:
            version = Version(name)
        except InvalidVersion:
            continue
        if not _stable(version) or not isinstance(artifacts, list):
            continue
        constraints = [item.get('requires_python') or '' for item in artifacts
                       if isinstance(item, dict) and not item.get('yanked')
                       and (item.get('requires_python') is None or isinstance(item['requires_python'], str))
                       and item.get('packagetype') in ('bdist_wheel', 'sdist')]
        if constraints:
            candidates[str(version)] = constraints
    return candidates


class _SimpleHTMLParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.files = []

    def handle_starttag(self, tag, attrs):
        if tag != 'a':
            return
        attributes = dict(attrs)
        href = attributes.get('href')
        if not href or 'data-yanked' in attributes:
            return
        try:
            filename = unquote(urlsplit(href).path.rsplit('/', 1)[-1])
        except ValueError:
            return
        self.files.append((filename, attributes.get('data-requires-python')))


def _simple_releases(body, content_type):
    if 'json' in content_type:
        raw = json.loads(body)
        if not isinstance(raw, dict) or not isinstance(raw.get('files'), list):
            raise ValueError('Invalid release metadata')
        files = ((item.get('filename'), item.get('requires-python')) for item in raw['files']
                 if isinstance(item, dict) and not item.get('yanked'))
    elif 'html' in content_type:
        parser = _SimpleHTMLParser()
        try:
            parser.feed(body.decode('utf-8'))
            parser.close()
        except AssertionError as error:
            raise ValueError('Invalid release metadata') from error
        files = parser.files
    else:
        raise ValueError('Unsupported release metadata content type')

    candidates = {}
    for filename, constraint in files:
        if not isinstance(filename, str) or not (constraint is None or isinstance(constraint, str)):
            continue
        if filename.startswith(PACKAGE + '-'):
            filename = PACKAGE.replace('-', '_') + filename[len(PACKAGE):]
        try:
            if filename.endswith('.whl'):
                name, version, _, _ = parse_wheel_filename(filename)
            else:
                name, version = parse_sdist_filename(filename)
        except (InvalidWheelFilename, InvalidSdistFilename):
            continue
        if name == PACKAGE and _stable(version):
            candidates.setdefault(str(version), []).append(constraint or '')
    return candidates


def fetch_releases():
    index = _index_url()
    mirror = index != INDEX
    url = f'{index}/{PACKAGE}/' if mirror else METADATA
    accept = 'application/vnd.pypi.simple.v1+json, text/html;q=0.5' if mirror else 'application/json'
    request = Request(url, headers={'Accept': accept, 'User-Agent': f'echo-kit/{__version__}'})
    with urlopen(request, timeout=_fetch_timeout()) as response:
        body = response.read(MAX_METADATA_BYTES + 1)
        content_type = response.headers.get('Content-Type', '').lower() if mirror else ''
    if len(body) > MAX_METADATA_BYTES:
        raise ValueError('Release metadata is too large')
    if mirror:
        return _simple_releases(body, content_type)
    return _pypi_releases(json.loads(body))


def compatible_versions(releases):
    python_version = '.'.join(map(str, sys.version_info[:3]))
    result = []
    for name, constraints in releases.items():
        if not isinstance(constraints, list) or not all(isinstance(spec, str) for spec in constraints):
            continue
        try:
            version = Version(name)
            if not (version.is_prerelease or version.is_devrelease or version.local) and any(
                    python_version in SpecifierSet(spec) for spec in constraints):
                result.append(version)
        except (InvalidVersion, InvalidSpecifier, TypeError):
            continue
    return sorted(result)


def _success_ttl():
    value = os.environ.get('ECHO_KIT_UPDATE_CHECK_TTL')
    if value is not None:
        try:
            ttl = float(value)
            if math.isfinite(ttl) and ttl >= 0:
                return ttl
        except ValueError:
            pass
    return SUCCESS_CACHE_SECONDS


def _update_cache_root():
    root = data_root() / 'updates'
    index = _index_url()
    if index != INDEX:
        root /= hashlib.sha256(index.encode()).hexdigest()
    return root


def _snapshot(refresh=False, no_network=False):
    root = _update_cache_root()
    path = root / 'pypi.json'

    def cached():
        try:
            value = read(path, {})
            if not isinstance(value, dict) or not isinstance(value.get('releases', {}), dict):
                return {}
            if any(not isinstance(value.get(k, 0), (int, float)) or not math.isfinite(value.get(k, 0))
                   for k in ('checked_at', 'attempted_at', 'completed_at')):
                return {}
            return value
        except (OSError, ValueError, OverflowError):
            return {}

    saved = cached()
    if offline(no_network):
        return saved, 'offline'
    observed_check = saved.get('check_id')
    success_ttl = _success_ttl()

    def fresh(value, now):
        if refresh:
            return False
        if value.get('error'):
            return 0 <= now - value.get('completed_at', value.get('attempted_at', 0)) < ERROR_CACHE_SECONDS
        return value.get('releases') and 0 <= now - value.get('checked_at', 0) < success_ttl

    if fresh(saved, time.time()):
        return saved, 'cached'
    try:
        root.mkdir(parents=True, exist_ok=True)
        with FileLock(str(root / 'check.lock'), timeout=CHECK_WAIT_SECONDS):
            saved = cached()
            if saved.get("check_id") is not None and saved["check_id"] != observed_check:
                return saved, "coalesced"
            now = time.time()
            if fresh(saved, now):
                return saved, 'cached'
            try:
                saved = {'releases': fetch_releases(), 'checked_at': now, 'attempted_at': now}
                source = 'network'
            except (OSError, ValueError, TypeError, HTTPException):
                saved = {**saved, 'attempted_at': now, 'error': 'Release check unavailable; existing version retained.'}
                source = 'unavailable'
            saved["completed_at"] = time.time()
            saved["check_id"] = uuid.uuid4().hex
            save(path, saved)
            return saved, source
    except Timeout:
        return cached(), 'busy'
    except OSError:
        return saved, 'unavailable'


def check(current=None, refresh=False, no_network=False):
    current = current or __version__
    snapshot, source = _snapshot(refresh, no_network)
    versions = compatible_versions(snapshot.get('releases', {}))
    latest = str(versions[-1]) if versions else None
    return {'status': 'passed', 'current_version': current, 'running_version': __version__,
            'latest_version': latest, 'update_available': bool(latest and Version(latest) > Version(current)),
            'source': source, 'checked_at': snapshot.get('checked_at'),
            'attempted_at': snapshot.get('attempted_at'), 'error': snapshot.get('error'),
            'stale': source in ('offline', 'unavailable', 'busy') or bool(snapshot.get('error'))}


def command_prefix(version, no_network=False, refresh=False):
    version = release_version(version)
    if version == __version__:
        return [sys.executable, '-I', '-m', 'echo_kit']
    index = _index_url()
    uv = shutil.which('uv')
    if not uv:
        raise KitError('uv is required to prepare another Echo Kit version')
    command = [uv, 'tool', 'run', '--no-config', '--default-index', index,
               '--python', sys.executable, '--from', f'{PACKAGE}=={version}']
    if offline(no_network):
        command.append('--offline')
    elif refresh:
        command += ['--refresh-package', PACKAGE]
    return command + ['echo-kit']


def child_environment():
    env = dict(os.environ)
    # Discovery and installation use the same selected package index. Do not
    # modify the user's uv configuration or the business interpreter.
    for name in ('PYTHONPATH', 'UV_INDEX', 'UV_INDEX_URL', 'UV_EXTRA_INDEX_URL', 'UV_DEFAULT_INDEX',
                 'UV_FIND_LINKS', 'UV_NO_INDEX', 'UV_CONSTRAINT', 'UV_OVERRIDE', 'UV_CONFIG_FILE',
                 'ECHO_KIT_EXPECTED_VERSION', 'ECHO_KIT_FORWARDED_VERSION', 'ECHO_KIT_SOURCE_VERSION',
                 'ECHO_KIT_UPDATE_ROUTE'):
        env.pop(name, None)
    return env


# Internal subprocess guard, not a project setting or version policy.
FORWARDED = 'ECHO_KIT_FORWARDED_VERSION'


def probe(version, no_network=False):
    version = release_version(version)
    env = child_environment()
    env[FORWARDED] = version
    env['ECHO_KIT_EXPECTED_VERSION'] = version
    try:
        completed = subprocess.run(command_prefix(version, no_network, refresh=not no_network) +
                                   ['--json', 'runtime', 'info'], env=env, capture_output=True,
                                   text=True, encoding='utf-8', timeout=120)
        info = json.loads(completed.stdout)
        if completed.returncode or not isinstance(info, dict) or info.get('package') != PACKAGE or info.get('version') != version:
            raise KitError('New release could not start with the expected version')
    except (OSError, subprocess.TimeoutExpired, ValueError):
        raise KitError('New release preparation failed')
    return info


def prepared_path():
    identity = os.path.normcase(os.path.realpath(sys.executable)) + str(sys.version_info[:3])
    key = hashlib.sha256(identity.encode()).hexdigest()
    return _update_cache_root() / ('prepared-' + key + '.json')


def prepared_version():
    try:
        return release_version(read(prepared_path(), {}).get('version'))
    except (KitError, OSError, ValueError, AttributeError):
        return None


def remember_prepared(version):
    # Serialize concurrent preparations so an older one cannot replace a newer one.
    try:
        path = prepared_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with FileLock(str(path) + '.lock', timeout=3):
            previous = prepared_version()
            if not previous or Version(version) > Version(previous):
                save(path, {'version': version})
    except (OSError, Timeout):
        pass  # A cache write failure must not prevent a verified runtime from executing.


def startup(raw, no_network=False):
    """Return (child exit code or None, discovery). Never retry a business command."""
    route_info = os.environ.pop('ECHO_KIT_UPDATE_ROUTE', None)
    source_version = os.environ.pop('ECHO_KIT_SOURCE_VERSION', None)
    forwarded = os.environ.pop(FORWARDED, None)
    if forwarded:
        if forwarded != __version__:
            raise KitError('Forwarded runtime does not match the prepared version')
        if '--version' not in raw:
            print(f'Echo Kit: executing {__version__}; '
                  'read echo-kit updates notes and echo-kit guide echo-workbench (or echo-init / echo-lab).', file=sys.stderr)
        try:
            route_info = json.loads(route_info or '{}')
            if not isinstance(route_info, dict):
                route_info = {}
        except ValueError:
            route_info = {}
        return None, {**route_info, 'source': 'forwarded', 'source_version': source_version,
                      'running_version': __version__, 'stale': route_info.get('stale', False)}
    discovery = check(no_network=no_network)
    discovery = {**discovery, 'latest_confirmed': not discovery['stale'],
                 'running_version': __version__, 'target_version': None}
    candidates = []
    if not offline(no_network):
        latest = discovery.get('latest_version')
        previous = prepared_version()
        if not discovery['stale'] and (not discovery.get('update_available')
                                       or (previous and latest and Version(previous) > Version(latest))):
            previous = None
        for candidate in (latest, previous):
            if candidate and Version(candidate) > Version(__version__) and candidate not in candidates:
                candidates.append(candidate)
        # Unconfirmed metadata never downgrades a known prepared runtime.
        if discovery['stale']:
            candidates.sort(key=Version, reverse=True)
    failures = []
    for target in candidates:
        discovery['target_version'] = target
        online_prepare = not discovery['stale'] and target == discovery.get('latest_version')
        try:
            if online_prepare:
                probe(target)
                remember_prepared(target)
            else:
                probe(target, no_network=True)
            command = command_prefix(target, no_network=True)
        except KitError as error:
            failures.append({'version': target, 'reason': str(error)})
            if not online_prepare:
                continue
            try:
                # A refresh can fail even though this exact version is already cached.
                probe(target, no_network=True)
                command = command_prefix(target, no_network=True)
            except KitError as cached_error:
                failures.append({'version': target, 'reason': str(cached_error)})
                continue
        discovery.update(running_version=target, preparation_failures=failures,
                         fallback_reason=discovery.get('source') if discovery['stale'] else
                         ('preparation_failed' if failures else None))
        if discovery['stale'] or failures:
            print(f'Echo Kit: latest release not confirmed or unavailable '
                  f'({discovery.get("source")}); using verified cached {target}.', file=sys.stderr)
        env = child_environment()
        env['ECHO_KIT_UPDATE_ROUTE'] = json.dumps({**discovery, 'check_source': discovery.get('source')})
        env['ECHO_KIT_SOURCE_VERSION'] = __version__
        env[FORWARDED] = target
        env['ECHO_KIT_EXPECTED_VERSION'] = target
        from . import launches
        launches.checkpoint()
        generation = launches.admitted_generation()
        if generation is not None:
            env[launches.FORWARDED_GENERATION] = generation
        # No fallback after launching the business command, including nonzero exit.
        return subprocess.call(command + raw, env=env), discovery
    discovery.update(preparation_failures=failures, preparation_failed=bool(failures),
                     fallback_reason='preparation_failed' if failures else
                     (discovery.get('source') if discovery['stale'] else None))
    if failures:
        print(f'Echo Kit: could not prepare newer runtime ({failures}); using {__version__}.', file=sys.stderr)
    elif discovery['stale']:
        print(f'Echo Kit: latest release not confirmed ({discovery["source"]}); using {__version__}.', file=sys.stderr)
    return None, discovery
