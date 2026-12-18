"""Self-heal + update engine (SPEC §4, §12).

Runs at the start of every scheduled run. Reads the registry manifest with the read-only token, enforces the
kill-switch, installs anything missing/stale for this machine's ring (sha256-verified, zip-slip-safe, atomic swap),
refreshes dynamic config assets, and collects pending event triggers. A registry outage never blocks a run that is
already installed: the last cached manifest is used (and the run log records it).
"""
from __future__ import annotations

import hashlib
import contextlib
import errno
import threading
import json
import re
import os
import sys
import platform
import shutil
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import manifest as mf
from . import miniyaml, secrets, trust, versions
from ._version import __version__ as WRAPPER_VERSION
from .paths import Paths, check_name, get_logger, platform_config
from .util import atomic_write_text, read_json, sha256_file, write_json

COMPONENTS = ("wrapper-core", "execution-framework")
PLATFORM_VERSION_FILE = "platform-version.txt"
MACOS_MIN_WRAPPER_VERSION = "0.8.0"

# Keys from the manifest's platform_overrides section that selfheal is allowed to write into platform.json.
# Non-secret config only: no tokens, no keys, no credentials.
_PLATFORM_OVERRIDE_KEYS = frozenset({"llm_endpoint", "llm_model"})


class HealError(RuntimeError):
    pass


@dataclass
class HealResult:
    ring: str
    manifest: dict | None = None
    offline: bool = False
    halted: bool = False
    halt_reason: str = ""
    installed: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    assets: dict = field(default_factory=dict)
    triggers: list[dict] = field(default_factory=list)
    versions: dict = field(default_factory=dict)


# --- transport ---------------------------------------------------------------------------------------
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_DOWNLOAD_BYTES = 600 * 1024 * 1024
MAX_EXTRACT_BYTES = 500 * 1024 * 1024  # total uncompressed size of one package
MAX_EXTRACT_MEMBERS = 20_000
_AUTH_HEADERS = ("Private-token", "Authorization", "Cookie")


def _is_url(s: str) -> bool:
    return s.startswith(("http://", "https://"))


def resolve_location(location: str, base: str) -> str:
    if _is_url(location) or os.path.isabs(location):
        return location
    if _is_url(base):
        return base.rstrip("/") + "/" + location.lstrip("/")
    return str(Path(base) / location)


def _same_origin(a: str, b: str | None) -> bool:
    from urllib.parse import urlsplit
    if not b or not _is_url(b):
        return False
    x, y = urlsplit(a), urlsplit(b)
    return (x.scheme, x.netloc.lower()) == (y.scheme, y.netloc.lower())


def _is_loopback(host: str | None) -> bool:
    return (host or "").lower() in ("localhost", "127.0.0.1", "::1", "[::1]")


def check_url(url: str, allow_http_origin: str | None = None) -> str:
    """URL policy for everything self-heal downloads: http(s) only, no embedded credentials, and plain http only for
    loopback or for the operator-configured registry origin itself. Returns the URL or raises HealError."""
    from urllib.parse import urlsplit
    try:
        sp = urlsplit(url)
        host, _ = sp.hostname, sp.port
    except ValueError as exc:
        raise HealError(f"malformed URL {url[:80]!r}") from exc
    if sp.scheme not in ("http", "https") or not host:
        raise HealError(f"refusing URL with scheme {sp.scheme or '(none)'!r}: {url[:80]}")
    if sp.username or sp.password:
        raise HealError("refusing URL with embedded credentials")
    if sp.scheme == "http" and not _is_loopback(host) and not (allow_http_origin and _same_origin(url, allow_http_origin)):
        raise HealError(f"refusing non-https URL {url[:80]}")
    return url


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Follow redirects only to URLs that pass ``check_url``, and never carry credentials to a different origin."""

    def __init__(self, allow_http_origin: str | None = None):
        self.allow_http_origin = allow_http_origin

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl, self.allow_http_origin)
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and not _same_origin(newurl, req.full_url):
            for h in _AUTH_HEADERS:
                new.headers.pop(h, None)
                new.unredirected_hdrs.pop(h, None)
                new.headers.pop(h.lower(), None)
        return new


def _open(req: urllib.request.Request, timeout: int, allow_http_origin: str | None = None):
    return urllib.request.build_opener(_SafeRedirect(allow_http_origin)).open(req, timeout=timeout)


def _read_capped(resp, max_bytes: int) -> bytes:
    chunks, total = [], 0
    while True:
        chunk = resp.read(1 << 20)
        if not chunk:
            return b"".join(chunks)
        total += len(chunk)
        if total > max_bytes:
            raise HealError(f"response larger than {max_bytes} bytes")
        chunks.append(chunk)


def fetch_bytes(location: str, token: str | None = None, retries: int = 3, timeout_s: int = 60,
                trusted_base: str | None = None, max_bytes: int = MAX_DOWNLOAD_BYTES) -> bytes:
    """Read a registry file from an http(s) URL (GitLab read token) or a local path/UNC share.

    The token is only sent to the registry's own origin (``trusted_base``), also across redirects: a manifest entry
    pointing at another host must never receive it. Non-https URLs and non-http(s) schemes are refused (``check_url``).
    """
    if not _is_url(location):
        if "://" in location and not location.lower().startswith("file://"):
            raise HealError(f"refusing URL with unsupported scheme: {location[:80]}")
        try:
            path = Path(location.replace("file://", ""))
            if path.stat().st_size > max_bytes:
                raise HealError(f"{location} larger than {max_bytes} bytes")
            return path.read_bytes()
        except OSError as exc:
            raise HealError(f"cannot read {location}: {exc}") from exc
    http_origin = trusted_base if trusted_base and trusted_base.startswith("http://") else None
    check_url(location, http_origin)
    headers = {"User-Agent": f"wrapper-core/{WRAPPER_VERSION}"}
    if token and _same_origin(location, trusted_base):
        headers["PRIVATE-TOKEN"] = token
    last: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(location, headers=headers)
            with _open(req, timeout_s, http_origin) as resp:  # noqa: S310 - scheme/host policy enforced by check_url
                return _read_capped(resp, max_bytes)
        except urllib.error.HTTPError as exc:
            if exc.code in (301, 302, 303, 307, 308, 401, 403, 404):  # redirects land here only when refused; not retryable
                raise HealError(f"HTTP {exc.code} fetching {location}") from exc
            last = exc
        except (urllib.error.URLError, OSError) as exc:
            last = exc
        time.sleep(min(2 ** attempt, 5))
    raise HealError(f"cannot fetch {location}: {last}")


def _member_is_unsafe(info: zipfile.ZipInfo) -> bool:
    name = info.filename
    if not name or name.startswith(("/", "\\")) or "\\" in name or ":" in name or "\x00" in name:
        return True
    if any(part == ".." for part in name.split("/")):
        return True
    mode = (info.external_attr >> 16) & 0xFFFF
    return (mode & 0o170000) == 0o120000  # symlink


def safe_extract(zip_path: Path, dest: Path, max_total: int = MAX_EXTRACT_BYTES, max_members: int = MAX_EXTRACT_MEMBERS) -> None:
    """Extract a package: zip-slip, symlink and drive/ADS names rejected; member count and the *actual* decompressed byte
    count capped (the declared sizes in the zip header are attacker-controlled, so they are not trusted). On any failure
    the partial extraction is removed."""
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    try:
        with zipfile.ZipFile(zip_path) as z:
            infos = z.infolist()
            if len(infos) > max_members:
                raise HealError(f"archive has more than {max_members} members")
            for info in infos:
                target = (dest / info.filename).resolve()
                if _member_is_unsafe(info) or (root != target and root not in target.parents):
                    raise HealError(f"unsafe path in archive: {info.filename}")
            if sum(i.file_size for i in infos) > max_total * 8:  # cheap pre-check; the streaming count below is authoritative
                raise HealError("archive declares an implausible uncompressed size")
            total = 0
            for info in infos:
                target = dest / info.filename
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, open(target, "wb") as out:
                    while True:
                        chunk = src.read(1 << 20)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > max_total:
                            raise HealError(f"archive expands beyond {max_total} bytes (zip bomb?)")
                        out.write(chunk)
    except (HealError, zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError):
        shutil.rmtree(dest, ignore_errors=True)
        raise


# --- installation ------------------------------------------------------------------------------------
def read_installed(paths: Paths) -> dict:
    data = read_json(paths.installed_json, {}) or {}
    data.setdefault("components", {})
    data.setdefault("automations", {})
    return data


def write_installed(paths: Paths, data: dict) -> None:
    write_json(paths.installed_json, data)


def installed_platform_version(paths: Paths) -> str | None:
    """Read the platform version written by the platform installer (``platform-version.txt``).
    Returns None when the file is absent (platform not installed or pre-split legacy install)."""
    p = paths.root / PLATFORM_VERSION_FILE
    try:
        return p.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def installed_component_version(paths: Paths, name: str) -> str | None:
    """The VERSION marker inside the component dir is authoritative (the launcher swaps wrapper-core outside Python)."""
    marker = (paths.wrapper_core if name == "wrapper-core" else paths.framework) / "VERSION"
    if marker.exists():
        return marker.read_text(encoding="utf-8").strip()
    v = read_installed(paths)["components"].get(name)
    if v:
        return v
    return WRAPPER_VERSION if name == "wrapper-core" else None


def _replace(src: Path, dst: Path, attempts: int = 6) -> None:
    """os.replace with short retries: EDR/AV/indexers briefly lock freshly written directories on Windows VDI."""
    for i in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(0.25 * (i + 1))


def _swap(staging: Path, target: Path) -> None:
    old = target.with_name(target.name + ".old")
    if old.exists():
        shutil.rmtree(old, ignore_errors=True)
    if target.exists():
        _replace(target, old)  # still fails if payload files are genuinely in use -> caller records the error
    try:
        _replace(staging, target)
    except OSError:
        if old.exists() and not target.exists():
            _replace(old, target)  # roll back
        raise
    shutil.rmtree(old, ignore_errors=True)


def download_and_stage(location: str, expected_sha: str, staging: Path, token: str | None, base: str | None = None) -> None:
    if base and _is_url(base) and not _is_url(location):
        raise HealError(f"manifest points a URL registry at a local path: {location[:80]}")  # a manifest must not read local files
    data = fetch_bytes(location, token, trusted_base=base)
    with tempfile.TemporaryDirectory(prefix="amx-dl-") as tmp:
        zp = Path(tmp) / "pkg.zip"
        zp.write_bytes(data)
        actual = sha256_file(zp)
        if actual.lower() != expected_sha.lower():
            raise HealError(f"sha256 mismatch for {location}: expected {expected_sha[:12]}…, got {actual[:12]}…")
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        safe_extract(zp, staging)


def apply_pending(paths: Paths) -> list[str]:
    """Swap in a staged wrapper-core (``wrapper-core.pending``). Called by the launcher *before* Python starts
    the next run (the running package cannot replace itself on Windows)."""
    applied = []
    pending = paths.root / "wrapper-core.pending"
    if pending.exists():
        ver = (pending / "VERSION").read_text(encoding="utf-8").strip() if (pending / "VERSION").exists() else "unknown"
        require_native_wrapper(ver)
        _swap(pending, paths.wrapper_core)
        data = read_installed(paths)
        data["components"]["wrapper-core"] = ver
        write_installed(paths, data)
        applied.append(f"wrapper-core {ver}")
    return applied


def runtime_platform():
    machine = platform.machine().lower()
    architecture = 'arm64' if machine in {'arm64', 'aarch64'} else 'x64' if machine in {'x86_64', 'amd64'} else machine
    operating_system = 'macos' if sys.platform == 'darwin' else 'windows' if sys.platform == 'win32' else sys.platform
    return operating_system + '-' + architecture


def require_native_wrapper(version, platform_key=None):
    if not (platform_key or runtime_platform()).startswith('macos-'):
        return
    try:
        supported = versions.compare(version, MACOS_MIN_WRAPPER_VERSION) >= 0
    except ValueError:
        supported = False
    if not supported:
        raise HealError('macOS requires wrapper-core >= ' + MACOS_MIN_WRAPPER_VERSION + '; refusing unsupported native runtime downgrade')


def component_artifact(name, record):
    """Select a signed manifest's native artifact before any network or filesystem mutation.

    Old framework archives contain Windows Node. They remain valid for legacy Windows
    installations, but must never replace the native runtime installed on a Mac.
    """
    if name != 'execution-framework':
        return record
    key = runtime_platform()
    variants = record.get('platform_artifacts')
    if variants is not None:
        if not isinstance(variants, dict) or key not in variants:
            raise HealError('execution-framework has no artifact for ' + key)
        selected = variants[key]
        if (not isinstance(selected, dict) or not isinstance(selected.get('url'), str)
                or not isinstance(selected.get('sha256'), str) or not re.fullmatch(r'[a-fA-F0-9]{64}', selected['sha256'])):
            raise HealError('invalid execution-framework platform artifact for ' + key)
        return selected
    if key.startswith('macos-'):
        raise HealError('execution-framework update has no native macOS artifact; retaining installed native runtime')
    return record


def install_component(paths: Paths, name: str, version: str, rec: dict, base: str, token: str | None) -> str:
    if name == "wrapper-core":
        require_native_wrapper(version)
    target = {"wrapper-core": paths.wrapper_core, "execution-framework": paths.framework}[name]
    rec = component_artifact(name, rec)
    loc = resolve_location(rec["url"], base)
    if name == "wrapper-core":
        staging = paths.root / "wrapper-core.pending"
        download_and_stage(loc, rec["sha256"], staging, token, base)
        atomic_write_text(staging / "VERSION", version + "\n")
        return f"{name} staged {version} (applied at next launch)"
    staging = target.with_name(target.name + ".staging")
    download_and_stage(loc, rec["sha256"], staging, token, base)
    atomic_write_text(staging / "VERSION", version + "\n")
    if runtime_platform().startswith('macos-'):
        node = staging / 'node' / 'node'
        if not node.is_file():
            shutil.rmtree(staging, ignore_errors=True)
            raise HealError('Native framework artifact is missing its Node executable')
        node.chmod(0o755)
        write_json(staging / 'platform.json', {'platform': runtime_platform()})
    _swap(staging, target)
    data = read_installed(paths)
    data["components"][name] = version
    write_installed(paths, data)
    return f"{name} -> {version}"


def install_automation(paths: Paths, name: str, version: str, rec: dict, base: str, token: str | None) -> str:
    target = paths.automation_dir(name)
    staging = target.with_name(name + ".staging")
    download_and_stage(resolve_location(rec["url"], base), rec["sha256"], staging, token, base)
    descriptor = miniyaml.load(staging / 'automation.yaml')
    declared = descriptor.get('platforms') if isinstance(descriptor, dict) else None
    native = runtime_platform().split('-', 1)[0]
    if (declared is not None and (not isinstance(declared, list) or not declared or
            not all(isinstance(p, str) and p in {'windows', 'macos'} for p in declared))) or (
            native == 'macos' and (not declared or 'macos' not in declared)) or (
            native == 'windows' and declared is not None and 'windows' not in declared):
        shutil.rmtree(staging, ignore_errors=True)
        raise HealError('Automation update does not declare support for ' + native + '; retaining installed payload')
    atomic_write_text(staging / "VERSION", version + "\n")
    target.parent.mkdir(parents=True, exist_ok=True)
    _swap(staging, target)
    data = read_installed(paths)
    data["automations"][name] = version
    write_installed(paths, data)
    return f"{name} -> {version}"


def _needs_update(cur: str | None, target: str) -> bool:
    if cur is None:
        return True
    if str(cur) == str(target):
        return False
    try:
        return versions.compare(str(cur), str(target)) != 0
    except ValueError:  # non-semver (dev builds): any difference means update
        return True


def installed_automation_version(paths: Paths, name: str) -> str | None:
    marker = paths.automation_dir(name) / "VERSION"
    if marker.exists():
        return marker.read_text(encoding="utf-8").strip()
    return read_installed(paths)["automations"].get(name)


PAYLOAD_DEFAULT_KEYS = ("schedule", "error_handling", "data_classification", "llm_allowed_classification", "notify_on_complete")


def payload_defaults(paths: Paths, name: str) -> dict:
    """Operational defaults a payload ships in its own ``automation.yaml`` (schedule, error_handling, ...). They apply only
    when the registry manifest has nothing to say (offline / standalone installs); a manifest entry always wins."""
    f = paths.automation_dir(name) / "automation.yaml"
    try:
        d = miniyaml.load(f) if f.exists() else {}
    except (OSError, miniyaml.YamlError):
        return {}
    return {k: d[k] for k in PAYLOAD_DEFAULT_KEYS if isinstance(d, dict) and k in d}


def install_bundled(paths: Paths, name: str) -> str | None:
    """Install the payload bundled inside the installer (``<home>/bundled/<name>.zip`` + ``<name>.json``) when the
    automation is not present yet. The installer is the trust root, so the sha256 in the sidecar (written at build time,
    inside the signed .exe) is checked, but no registry is needed: a first install works offline / before a registry
    exists. Self-heal later moves the payload to the ring's version when the registry is reachable."""
    zp, meta_p = paths.root / "bundled" / f"{name}.zip", paths.root / "bundled" / f"{name}.json"
    if paths.automation_dir(name).exists() or not zp.is_file() or not meta_p.is_file():
        return None
    meta = read_json(meta_p, {}) or {}
    if not meta.get("sha256") or sha256_file(zp).lower() != str(meta["sha256"]).lower():
        raise HealError(f"bundled payload for {name} failed its sha256 check")
    target = paths.automation_dir(name)
    staging = target.with_name(name + ".staging")
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    safe_extract(zp, staging)
    atomic_write_text(staging / "VERSION", str(meta.get("version", "bundled")) + "\n")
    target.parent.mkdir(parents=True, exist_ok=True)
    _swap(staging, target)
    data = read_installed(paths)
    data["automations"][name] = str(meta.get("version", "bundled"))
    write_installed(paths, data)
    return f"{name} -> {meta.get('version', 'bundled')} (bundled with the installer)"


# --- the pass ----------------------------------------------------------------------------------------
class _Untrusted(Exception):
    """The fetched manifest failed signature policy (reason in ``str(exc)``)."""


MANIFEST_LOCK_TIMEOUT = 0.25
_CACHE_THREAD_LOCKS = {}


@contextlib.contextmanager
def _manifest_cache_lock(paths):
    """Bounded cross-process and in-process serialization; never encloses network I/O.

    Lock ownership is managed by the OS, so process termination releases it without
    stale PID heuristics. A busy/unavailable lock is a trust failure, never a bypass.
    """
    path = paths.state / 'manifest-cache.lock'
    thread_lock = _CACHE_THREAD_LOCKS.setdefault(str(path.resolve()), threading.Lock())
    deadline = time.monotonic() + MANIFEST_LOCK_TIMEOUT
    if not thread_lock.acquire(timeout=MANIFEST_LOCK_TIMEOUT):
        raise HealError('manifest cache busy; bounded lock acquisition refused')
    stream = None
    held = False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            raise HealError('manifest cache lock must not be a symlink')
        descriptor = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        stream = os.fdopen(descriptor, 'r+b')
        if os.fstat(stream.fileno()).st_size == 0:
            stream.write(b'0'); stream.flush()
        while True:
            try:
                stream.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                held = True
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise HealError('manifest cache advisory lock unavailable') from exc
                if time.monotonic() >= deadline:
                    raise HealError('manifest cache busy; bounded lock acquisition refused') from exc
                time.sleep(min(.01, max(0, deadline - time.monotonic())))
        yield
    except OSError as exc:
        raise HealError('manifest cache lock I/O failed') from exc
    finally:
        try:
            if stream is not None:
                try:
                    if held:
                        stream.seek(0)
                        if os.name == 'nt':
                            import msvcrt
                            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                        else:
                            import fcntl
                            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
                finally:
                    stream.close()
        finally:
            thread_lock.release()


def _read_cached_manifest(paths: Paths, keys: list) -> tuple[bytes, dict]:
    with _manifest_cache_lock(paths):
        return _read_cached_manifest_locked(paths, keys)


def _read_cached_manifest_locked(paths: Paths, keys: list) -> tuple[bytes, dict]:
    """The cached manifest bytes + parsed manifest, re-verified against the pinned keys when any are configured
    (a tampered cache, or one saved before a key was pinned, is ignored: fail closed)."""
    raw = paths.manifest_cache.read_bytes()
    if keys:
        try:
            verified = trust.verify_manifest_doc(raw, paths.manifest_sig_cache.read_bytes(), keys)
            _check_rollback(paths, verified.signed_at, hashlib.sha256(raw).hexdigest())
            _check_seq(paths, verified)
        except OSError as exc:
            raise HealError("cached manifest has no signature") from exc
        except (trust.TrustError, _Untrusted) as exc:
            raise HealError(f"cached manifest signature invalid: {exc}") from exc
    try:
        return raw, mf.parse(raw.decode("utf-8"))
    except ValueError as exc:  # ManifestError and UnicodeDecodeError
        raise HealError(f"cached manifest unusable: {exc}") from exc


def _check_rollback(paths: Paths, signed_at: str, sha: str) -> None:
    try:
        last = paths.manifest_signed_at.read_text(encoding="utf-8").strip()
    except OSError:
        return
    try:
        newer = trust.parse_iso(signed_at) > trust.parse_iso(last)
        older = trust.parse_iso(signed_at) < trust.parse_iso(last)
    except trust.TrustError:
        return  # corrupt high-water mark: do not lock the fleet out; the signature itself still has to verify
    if older:
        raise _Untrusted(f"rollback refused: signed_at {signed_at} is older than the newest accepted {last}")
    if not newer:  # same timestamp: only the exact manifest we already accepted
        try:
            cached = json.loads(paths.manifest_sig_cache.read_text(encoding="utf-8"))
            if str(cached.get("manifest_sha256", "")).lower() != sha.lower():
                raise _Untrusted(f"a different manifest carries the already-accepted signed_at {signed_at}")
        except (OSError, ValueError, AttributeError):
            pass


def _check_seq(paths: Paths, v: "trust.Verified") -> None:
    """Reject a validly signed manifest whose ``seq`` is LOWER than the highest accepted for the same key (replay of an older
    release). Equal is fine (re-runs, re-fetches). No stored mark, a corrupt mark, or an unsequenced (legacy) document passes:
    signed_at still guards those."""
    if v.seq is None:
        return
    marks = read_json(paths.manifest_seq, {})
    last = marks.get(v.key_id) if isinstance(marks, dict) else None
    if isinstance(last, int) and not isinstance(last, bool) and v.seq < last:
        raise _Untrusted(f"rollback refused: seq {v.seq} is lower than the newest accepted {last} for key {v.key_id}")


def _remember_seq(paths: Paths, v: "trust.Verified") -> None:
    if v.seq is None:
        return
    marks = read_json(paths.manifest_seq, {})
    if not isinstance(marks, dict):
        marks = {}
    last = marks.get(v.key_id)
    if not (isinstance(last, int) and not isinstance(last, bool)) or v.seq > last:
        marks[v.key_id] = v.seq
        write_json(paths.manifest_seq, marks)


def fetch_manifest(paths: Paths, base: str, token: str | None, notes: list | None = None, cfg: dict | None = None,
                   timeout_s: int = 60, retries: int = 3) -> tuple[dict, bool]:
    """Return (manifest, offline). Falls back to the cached copy when the registry is unreachable or its manifest is
    rejected (bad YAML, bad/missing signature, rollback). With a pinned key (``trust``) an unverified manifest is NEVER
    used and never replaces the cache; rejection reasons are appended to ``notes``."""
    log = get_logger(paths)
    keys = trust.configured_keys(cfg)
    try:
        raw = fetch_bytes(resolve_location("manifest.yaml", base), token, trusted_base=base, max_bytes=MAX_MANIFEST_BYTES,
                          timeout_s=timeout_s, retries=retries)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise mf.ManifestError("manifest is not UTF-8") from exc
        m = mf.parse(text)
        sig_raw = None
        signed_at = ""
        verified = None
        if keys:
            try:
                sig_raw = fetch_bytes(resolve_location("manifest.yaml.sig", base), token, retries=1, trusted_base=base,
                                      max_bytes=64 * 1024, timeout_s=timeout_s)
            except HealError as exc:
                raise _Untrusted(f"signature file unavailable ({exc})") from exc
            try:
                verified = trust.verify_manifest_doc(raw, sig_raw, keys)
                signed_at = verified.signed_at
            except trust.TrustError as exc:
                raise _Untrusted(str(exc)) from exc
        else:
            log.warning("registry manifest is unsigned and no registry key is pinned (set registry_pubkeys in platform.json)")
        with _manifest_cache_lock(paths):
            # The floor may have advanced while this process performed HTTP/verification.
            if keys:
                _check_rollback(paths, signed_at, hashlib.sha256(raw).hexdigest())
                _check_seq(paths, verified)
            try:
                # Persist replay protection before the pair: a partial/crashed write is
                # rejected on fallback, never allowed to lower an accepted trust floor.
                if keys:
                    atomic_write_text(paths.manifest_signed_at, signed_at + "\n")
                    if verified is not None:
                        _remember_seq(paths, verified)
                if sig_raw is not None:
                    atomic_write_text(paths.manifest_sig_cache, sig_raw.decode("utf-8"))
                else:
                    paths.manifest_sig_cache.unlink(missing_ok=True)
                atomic_write_text(paths.manifest_cache, text)
            except OSError as exc:
                raise HealError('cannot commit coherent manifest cache/trust state') from exc
        return m, False
    except _Untrusted as exc:
        log.error("manifest signature invalid: %s", exc)
        if notes is not None:
            notes.append(f"manifest signature invalid: {exc}")
        failure: Exception = exc
    except (HealError, mf.ManifestError) as exc:
        log.warning("manifest fetch failed: %s", exc)
        failure = exc
    if paths.manifest_cache.exists():
        try:
            return _read_cached_manifest(paths, keys)[1], True
        except HealError as exc:
            log.error("cached manifest rejected: %s", exc)
            if notes is not None:
                notes.append(str(exc))
            failure = exc
    raise HealError(f"registry unreachable or untrusted and no usable cached manifest: {failure}") from failure


def run(paths: Paths, cfg: dict, automation: str | None) -> HealResult:
    """The self-heal pass for one automation (or just the shared components when `automation` is None).
    Never raises: a hostile/garbled registry degrades to an error note and the installed payload keeps running."""
    res = HealResult(ring=str(cfg.get("ring", "")))
    try:
        return _run(paths, cfg, automation, res)
    except Exception as exc:  # noqa: BLE001
        get_logger(paths).error("self-heal crashed: %s: %s", type(exc).__name__, exc)
        res.errors.append(f"self-heal crashed: {type(exc).__name__}: {str(exc)[:200]}")
        try:
            res.versions = _versions_snapshot(paths)
        except Exception:  # noqa: BLE001
            res.versions = {}
        return res


def _run(paths: Paths, cfg: dict, automation: str | None, res: HealResult) -> HealResult:
    ring = cfg["ring"]
    log = get_logger(paths)
    if automation:
        try:
            check_name(automation)
        except ValueError as exc:
            res.errors.append(str(exc))
            res.versions = _versions_snapshot(paths)
            return res
        try:
            note = install_bundled(paths, automation)
            if note:
                res.installed.append(note)
        except (HealError, OSError, zipfile.BadZipFile) as exc:
            log.error("bundled install of %s failed: %s", automation, exc)
            res.errors.append(f"bundled payload: {exc}")
    base = cfg.get("registry_url")
    if not base:
        res.errors.append("registry_url not configured")
        res.versions = _versions_snapshot(paths)
        return res
    # Local registries are filesystem-only; do not access a user credential vault
    # (or trigger an OS permission prompt) for an operation that cannot use a token.
    token = secrets.get_registry_token(paths) if _is_url(base) else None
    try:
        m, offline = fetch_manifest(paths, base, token, notes=res.errors, cfg=cfg)
    except HealError as exc:
        res.errors.append(str(exc))
        res.versions = _versions_snapshot(paths)
        return res
    res.manifest, res.offline = m, offline
    if offline:
        res.errors.append("registry unreachable - using cached manifest")

    # kill-switch comes first: nothing else matters if the fleet/automation is paused
    if automation:
        halt, reason = mf.paused(m, automation)
        if halt:
            res.halted, res.halt_reason = True, reason
            res.versions = _versions_snapshot(paths)
            return res
        if not mf.target_version(mf.automation(m, automation) or {}, ring):
            res.halted = True
            res.halt_reason = 'automation is not released in ring ' + str(ring)
            res.versions = _versions_snapshot(paths)
            return res

    # platform version drift: read-only check; cannot self-heal (requires re-running the platform installer).
    # Only flags when the installed version is OLDER than the manifest target — ahead-of-manifest is fine
    # and happens during staged rollouts or early adopter installs.
    platform_entry = (m.get("components") or {}).get("platform")
    if platform_entry:
        tv = mf.target_version(platform_entry, ring)
        cur = installed_platform_version(paths)
        if tv and cur is None:
            log.warning("platform not installed (platform-version.txt missing), manifest targets %s for ring %s", tv, ring)
            res.errors.append(f"platform not installed (platform-version.txt missing): manifest targets {tv} — run the platform installer")
        elif tv and cur:
            try:
                if versions.compare(str(cur), str(tv)) < 0:
                    log.warning("platform version drift: installed %s, manifest targets %s for ring %s", cur, tv, ring)
                    res.errors.append(f"platform version drift: installed {cur}, target {tv} — run the platform installer to upgrade")
            except ValueError:
                pass  # non-semver versions (dev builds): skip the drift check

    res.assets = mf.assets_for(m, ring)
    try:
        write_json(paths.assets_json, res.assets)
    except OSError as exc:
        res.errors.append(f"cannot write assets.json: {exc}")

    # secret rotation via manifest — fetch plaintext asset, DPAPI-encrypt locally, atomically replace the blob
    for name, entry in (m.get("secret_refresh") or {}).items():
        if not isinstance(name, str) or not isinstance(entry, dict):
            continue
        loc = resolve_location(str(entry.get("url", "")), base)
        expected_sha = str(entry.get("sha256", ""))
        plaintext: bytes | None = None
        try:
            raw = fetch_bytes(loc, token, trusted_base=base, max_bytes=8192)
            actual = hashlib.sha256(raw).hexdigest()
            if actual.lower() != expected_sha.lower():
                raise HealError(f"secret_refresh/{name}: sha256 mismatch (manifest says {expected_sha[:12]}…, got {actual[:12]}…)")
            plaintext = raw.strip()
            secrets.refresh_dpapi_secret(paths, name, plaintext)
            res.installed.append(f"secret {name} rotated")
            log.info("secret %s rotated via manifest", name)
        except (HealError, secrets.SecretError, ValueError, OSError) as exc:
            log.error("secret_refresh/%s failed: %s", name, exc)
            res.errors.append(f"secret {name}: {exc}")
        finally:
            if plaintext is not None:
                # zero the buffer — best-effort; CPython may not honour this for immutable bytes
                import ctypes as _ct
                try:
                    _ct.memset(id(plaintext) + _ct.sizeof(_ct.c_ssize_t) * 3, 0, len(plaintext))
                except Exception:  # noqa: BLE001
                    pass
                del plaintext

    # platform_overrides: fleet-wide non-secret config (llm_endpoint, llm_model) from the signed manifest
    overrides = m.get("platform_overrides")
    if isinstance(overrides, dict) and overrides:
        _apply_platform_overrides(paths, overrides, res)

    if offline:
        res.versions = _versions_snapshot(paths)
        return res

    # components
    for cname in COMPONENTS:
        entry = (m.get("components") or {}).get(cname)
        if not entry:
            continue
        tv = mf.target_version(entry, ring)
        cur = installed_component_version(paths, cname)
        if tv and _needs_update(cur, str(tv)):
            try:
                res.installed.append(install_component(paths, cname, str(tv), mf.version_record(entry, str(tv)), base, token))
            except (HealError, mf.ManifestError, OSError, zipfile.BadZipFile) as exc:
                log.error("component %s install failed: %s", cname, exc)
                res.errors.append(f"{cname} {tv}: {exc}")

    # the automation payload
    if automation:
        entry = mf.automation(m, automation) or {}
        tv = mf.target_version(entry, ring)
        cur = installed_automation_version(paths, automation)
        have_dir = paths.automation_dir(automation).exists()
        if tv and (not have_dir or _needs_update(cur, str(tv))):
            try:
                res.installed.append(install_automation(paths, automation, str(tv), mf.version_record(entry, str(tv)), base, token))
            except (HealError, mf.ManifestError, OSError, zipfile.BadZipFile) as exc:
                log.error("automation %s install failed: %s", automation, exc)
                res.errors.append(f"{automation} {tv}: {exc}")
        elif not tv:
            res.errors.append(f"{automation}: no version assigned for ring {ring}")

        # event triggers addressed to this automation
        if _wants_triggers(entry):
            res.triggers = pending_triggers(paths, base, token, automation, manifest=m)

    res.versions = _versions_snapshot(paths)
    return res


def _apply_platform_overrides(paths: Paths, overrides: dict, res: HealResult) -> None:
    """Write operator-pushed non-secret config (llm_endpoint, llm_model) from the signed manifest into platform.json."""
    log = get_logger(paths)
    allowed = {k: v for k, v in overrides.items()
               if k in _PLATFORM_OVERRIDE_KEYS and isinstance(v, str)}
    ep = allowed.get("llm_endpoint")
    if ep is not None and ep:
        try:
            check_url(ep)
        except HealError as exc:
            log.warning("platform_overrides.llm_endpoint refused: %s", exc)
            res.errors.append(f"platform_overrides.llm_endpoint refused: {exc}")
            allowed.pop("llm_endpoint", None)
    if not allowed:
        return
    try:
        cfg = read_json(paths.platform_json, {}) or {}
        changed = [k for k in allowed if cfg.get(k) != allowed[k]]
        if changed:
            cfg.update(allowed)
            write_json(paths.platform_json, cfg)
            for k in changed:
                res.installed.append(f"platform.{k} updated via manifest")
            log.info("platform_overrides applied: %s", ", ".join(changed))
    except OSError as exc:
        log.error("platform_overrides write failed: %s", exc)
        res.errors.append(f"platform_overrides: {exc}")


def _wants_triggers(entry: dict) -> bool:
    slots = (entry.get("schedule") or {}).get("slots") or []
    return any(s.get("type") == "poll" for s in slots) or bool(entry.get("triggers"))


def _signed_extra_sha(paths: Paths, name: str, keys: list) -> str | None:
    """The sha256 the registry operator signed for ``name`` (from the cached, re-verified manifest + signature document)."""
    try:
        with _manifest_cache_lock(paths):
            raw = paths.manifest_cache.read_bytes()
            v = trust.verify_manifest_doc(raw, paths.manifest_sig_cache.read_bytes(), keys)
            _check_rollback(paths, v.signed_at, hashlib.sha256(raw).hexdigest())
            _check_seq(paths, v)
            return v.extras.get(name)
    except (OSError, trust.TrustError, HealError, _Untrusted):
        return None


def pending_triggers(paths: Paths, base: str, token: str | None, automation: str, manifest: dict | None = None) -> list[dict]:
    log = get_logger(paths)
    try:
        raw = fetch_bytes(resolve_location("triggers.json", base), token, retries=1, trusted_base=base)
    except HealError:
        return []
    keys = trust.configured_keys(platform_config(paths))
    if keys:
        # a key is pinned: triggers queue runs on endpoints, so they must be the exact bytes the operator signed (fail closed)
        want = _signed_extra_sha(paths, "triggers.json", keys)
        if want is None:
            log.warning("triggers.json ignored: the signed registry manifest does not vouch for it")
            return []
        if hashlib.sha256(raw).hexdigest() != want:
            log.warning("triggers.json ignored: it does not match the digest the registry operator signed (tampered or stale)")
            return []
    else:
        log.warning("triggers.json is unsigned and no registry key is pinned (set registry_pubkeys in platform.json)")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except ValueError:
        return []
    consumed = set(read_json(paths.consumed_triggers, []) or [])
    items = doc.get("triggers", []) if isinstance(doc, dict) else doc if isinstance(doc, list) else []
    items = items if isinstance(items, list) else []
    ring = platform_config(paths).get("ring")
    def eligible(t):
        if (not isinstance(t, dict) or t.get('automation') != automation
                or not isinstance(t.get('id'), str) or len(t['id']) > 128 or t['id'] in consumed):
            return False
        if t.get('ring') and t.get('ring') != ring:
            return False
        if 'pipeline' not in t:
            return True  # legacy automation triggers remain supported
        if not isinstance(t.get('pipeline'), str):
            return False
        definitions = (manifest or {}).get('pipelines') or {}
        if not isinstance(definitions, dict):
            return False
        definition = definitions.get(t['pipeline'])
        if not isinstance(definition, dict) or definition.get('model') != 'event-chain' or definition.get('enabled') is not True:
            return False
        try:
            expected = mf.pipeline_digest(manifest, t['pipeline'])
        except (mf.ManifestError, ValueError, TypeError):
            return False
        step = t.get('pipeline_step')
        steps = definition.get('steps') or []
        if not isinstance(steps, list):
            return False
        if (t.get('pipeline_digest') != expected or type(step) is not int or not 0 <= step < len(steps)
                or not isinstance(t.get('pipeline_run'), str) or not re.fullmatch(r'[0-9a-f]{32}', t['pipeline_run'])):
            return False
        from .pipelines import validate_options
        try:
            for index,candidate in enumerate(steps):
                if not isinstance(candidate,dict):
                    return False
                validate_options(definition,candidate,index)
        except (ValueError,TypeError):
            return False
        entry = steps[step]
        if isinstance(entry, dict) and entry.get('approval_required'):
            from .pipelines import decision_for
            decision = decision_for(manifest, t['pipeline'], t['pipeline_run'], step, expected)
            if not decision or decision['decision'] != 'approve':
                return False
        return (isinstance(entry, dict) and entry.get('automation') == automation
                and entry.get('slot') == t.get('slot') and entry.get('ring') == ring and t.get('ring') == ring)
    return [t for t in items if eligible(t)]


def consume_trigger(paths: Paths, trigger_id: str) -> None:
    consumed = list(read_json(paths.consumed_triggers, []) or [])
    if trigger_id not in consumed:
        consumed.append(trigger_id)
    write_json(paths.consumed_triggers, consumed[-500:])


def _automation_dirs(paths: Paths) -> set:
    try:
        return {d.name for d in paths.automations.iterdir() if d.is_dir() and not d.name.endswith((".staging", ".old"))}
    except OSError:
        return set()


def _versions_snapshot(paths: Paths) -> dict:
    inst = read_installed(paths)
    return {
        "wrapper-core": installed_component_version(paths, "wrapper-core"),
        "execution-framework": installed_component_version(paths, "execution-framework"),
        "automations": {n: installed_automation_version(paths, n) or inst["automations"].get(n)
                        for n in sorted(set(inst["automations"]) | _automation_dirs(paths))},
    }
