"""Secret handling: Windows DPAPI (CurrentUser) and Credential Manager, via ctypes (no extra packages).

* ``dpapi_protect`` / ``dpapi_unprotect`` use CryptProtectData with fixed entropy ``AUTOMAGIX-v1`` and are
  byte-compatible with ``[Security.Cryptography.ProtectedData]::Protect(..., 'CurrentUser')`` used by the
  installer's ``protect-secret.ps1``.
* ``credman_read`` / ``credman_write`` wrap CredReadW / CredWriteW (generic credentials).
* Off Windows (CI, tests) the same API works only when ``AUTOMAGIX_ALLOW_INSECURE_SECRETS=1`` (obfuscation
  only, clearly prefixed ``DEVONLY:``) so that nothing silently pretends to be encrypted.
"""
from __future__ import annotations

import base64
import os
import re
import sys
from pathlib import Path

from .paths import Paths

ENTROPY = b"AUTOMAGIX-v1"
IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"
_DEV_PREFIX = b"DEVONLY:"


class SecretError(RuntimeError):
    pass


def _mac_target(target: str) -> str:
    # Per-automation Mac apps use independent runtime homes. Vault targets must use
    # the same boundary, otherwise uninstalling one app removes another app's keys.
    import hashlib
    profile = hashlib.sha256(str(Paths().root.expanduser().resolve()).encode()).hexdigest()[:24]
    return 'profile/' + profile + '/' + target


def _allow_insecure() -> bool:
    return os.environ.get("AUTOMAGIX_ALLOW_INSECURE_SECRETS") == "1"


# --- DPAPI -------------------------------------------------------------------------------------------
if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    class _BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _to_blob(data: bytes) -> tuple["_BLOB", object]:
        buf = ctypes.create_string_buffer(data, len(data))
        return _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    def _from_blob(blob: "_BLOB") -> bytes:
        try:
            return ctypes.string_at(blob.pbData, blob.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(blob.pbData)

    def dpapi_protect(data: bytes) -> bytes:
        inb, _k1 = _to_blob(data)
        ent, _k2 = _to_blob(ENTROPY)
        out = _BLOB()
        if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(inb), None, ctypes.byref(ent), None, None, 0, ctypes.byref(out)):
            raise SecretError(f"CryptProtectData failed ({ctypes.GetLastError()})")
        return _from_blob(out)

    def dpapi_unprotect(blob_bytes: bytes) -> bytes:
        inb, _k1 = _to_blob(blob_bytes)
        ent, _k2 = _to_blob(ENTROPY)
        out = _BLOB()
        if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(inb), None, ctypes.byref(ent), None, None, 0, ctypes.byref(out)):
            raise SecretError(f"CryptUnprotectData failed ({ctypes.GetLastError()}); blob is bound to the installing user/machine")
        return _from_blob(out)
else:
    def dpapi_protect(data: bytes) -> bytes:
        if IS_MACOS and not _allow_insecure():
            import uuid
            from . import native_credentials
            target = "blob/" + uuid.uuid4().hex
            native_credentials.write(target, base64.b64encode(data).decode("ascii"))
            return b"KEYCHAIN:" + target.encode("ascii")
        if not _allow_insecure():
            raise SecretError("DPAPI is only available on Windows (set AUTOMAGIX_ALLOW_INSECURE_SECRETS=1 for dev/CI)")
        return _DEV_PREFIX + base64.b64encode(data)

    def dpapi_unprotect(blob_bytes: bytes) -> bytes:
        if IS_MACOS and blob_bytes.startswith(b"KEYCHAIN:"):
            from . import native_credentials
            value = native_credentials.read(blob_bytes[9:].decode("ascii"))
            if value is None:
                raise SecretError("Keychain item missing or unavailable")
            return base64.b64decode(value, validate=True)
        if not _allow_insecure():
            raise SecretError("DPAPI is only available on Windows (set AUTOMAGIX_ALLOW_INSECURE_SECRETS=1 for dev/CI)")
        if not blob_bytes.startswith(_DEV_PREFIX):
            raise SecretError("blob was not produced by the dev protector")
        return base64.b64decode(blob_bytes[len(_DEV_PREFIX):])


def _dev_roundtrip_ok(blob: bytes) -> bool:
    return blob.startswith(_DEV_PREFIX)


def _keychain_reference(blob: bytes) -> str | None:
    if re.fullmatch(rb'KEYCHAIN:blob/[0-9a-f]{32}', blob):
        return blob[9:].decode('ascii')
    return None


def _replace_keychain_file(dst: Path, blob: bytes) -> None:
    """Retain old vault references durably until native deletion succeeds.

    The new marker becomes authoritative atomically. A retired marker records the old
    vault entry across crashes or denied deletion, so cleanup can be retried safely.
    """
    import uuid
    dst.parent.mkdir(parents=True, exist_ok=True)
    staging = dst.with_name(dst.name + '.' + uuid.uuid4().hex + '.new')
    retired = None
    try:
        with open(staging, 'xb') as output:
            os.chmod(staging, 0o600)
            output.write(blob)
            output.flush()
            os.fsync(output.fileno())
        if dst.exists():
            old = dst.read_bytes()
            if _keychain_reference(old):
                retired = dst.with_name(dst.name + '.' + uuid.uuid4().hex + '.keychain-retired')
                with open(retired, 'xb') as output:
                    os.chmod(retired, 0o600)
                    output.write(old)
                    output.flush()
                    os.fsync(output.fileno())
        os.replace(staging, dst)
    except BaseException:
        # Old authoritative marker is intact if replacement failed. Remove only the
        # uncommitted new key; retain its staging reference if native cleanup fails.
        if staging.exists():
            recovery = staging.with_name(staging.name + '.keychain-retired')
            os.replace(staging, recovery)
            wipe_file(recovery)
        if retired is not None:
            retired.unlink(missing_ok=True)  # duplicate old reference, dst still owns it
        raise
    if retired is not None:
        wipe_file(retired)  # failure leaves an owner-only recovery marker, never an orphan


def protect_file(src: Path, dst: Path, delete_input: bool = False) -> None:
    """Encrypt `src` to `dst` (DPAPI user scope) with an owner-only ACL; optionally wipe+delete the plaintext."""
    data = Path(src).read_bytes()
    if IS_MACOS and not _allow_insecure():
        for retired in Path(dst).parent.glob("*.keychain-retired"):
            wipe_file(retired)
    blob = dpapi_protect(data)
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if IS_MACOS and _keychain_reference(blob):
        _replace_keychain_file(dst, blob)
    else:
        dst.write_bytes(blob)
        restrict_to_owner(dst)
    if delete_input:
        wipe_file(Path(src))


def unprotect_file(path: Path) -> bytes:
    return dpapi_unprotect(Path(path).read_bytes())


def wipe_file(path: Path) -> None:
    """Best-effort overwrite then delete (SSDs make true wiping impossible; this limits casual recovery)."""
    if IS_MACOS and path.exists() and path.stat().st_size < 1024:
        reference = _keychain_reference(path.read_bytes())
        if reference:
            from . import native_credentials
            try:
                removed = native_credentials.delete(reference)
                if not removed and native_credentials.read(reference) is not None:
                    raise SecretError('Native credential deletion was not confirmed')
            except Exception as exc:
                raise SecretError('Native credential deletion failed; reference file retained for retry') from exc
    try:
        size = path.stat().st_size
        with open(path, "r+b") as f:
            f.write(b"\0" * size)
            f.flush()
            os.fsync(f.fileno())
    except OSError:
        pass
    try:
        path.unlink()
    except OSError:
        pass


def restrict_to_owner(path: Path) -> bool:
    """Owner-only ACL (icacls on Windows, chmod 600 elsewhere). Returns True only when the restriction was applied;
    callers that are about to write key material must treat False as fatal."""
    try:
        if IS_WINDOWS:
            import subprocess
            user = os.environ.get("USERNAME", "")
            if not user:
                return False
            r = subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
                               capture_output=True, timeout=20, check=False)
            if r.returncode != 0:
                return False
            # hardened hosts add explicit SYSTEM / Administrators / OWNER RIGHTS / Users / Everyone entries: owner-only means owner-only
            subprocess.run(["icacls", str(path), "/remove:g", "*S-1-5-18", "*S-1-5-32-544", "*S-1-3-4", "*S-1-5-32-545",
                            "*S-1-1-0", "*S-1-5-11"], capture_output=True, timeout=20, check=False)
            return True
        os.chmod(path, 0o600)
        return True
    except Exception:  # noqa: BLE001
        return False


# --- Credential Manager ------------------------------------------------------------------------------
if IS_WINDOWS:
    class _CREDENTIAL(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
            ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
            ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
            ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR),
        ]

    def credman_read(target: str) -> str | None:
        pcred = ctypes.POINTER(_CREDENTIAL)()
        if not ctypes.windll.advapi32.CredReadW(target, 1, 0, ctypes.byref(pcred)):
            return None
        try:
            cred = pcred.contents
            raw = ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
            return raw.decode("utf-16-le")
        finally:
            ctypes.windll.advapi32.CredFree(pcred)

    def credman_write(target: str, secret: str, username: str = "automagix") -> None:
        blob = secret.encode("utf-16-le")
        buf = ctypes.create_string_buffer(blob, len(blob))
        cred = _CREDENTIAL()
        cred.Type = 1  # CRED_TYPE_GENERIC
        cred.TargetName = target
        cred.CredentialBlobSize = len(blob)
        cred.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
        cred.Persist = 2  # CRED_PERSIST_LOCAL_MACHINE
        cred.UserName = username
        if not ctypes.windll.advapi32.CredWriteW(ctypes.byref(cred), 0):
            raise SecretError(f"CredWriteW failed ({ctypes.GetLastError()})")

    def credman_delete(target: str) -> bool:
        return bool(ctypes.windll.advapi32.CredDeleteW(target, 1, 0))
else:
    def _env_key(target: str) -> str:
        return "AUTOMAGIX_CRED_" + "".join(c if c.isalnum() else "_" for c in target.upper())

    def credman_read(target: str) -> str | None:
        if IS_MACOS and not _allow_insecure():
            from . import native_credentials
            return native_credentials.read(_mac_target(target))
        return os.environ.get(_env_key(target))

    def credman_write(target: str, secret: str, username: str = "automagix") -> None:
        if IS_MACOS and not _allow_insecure():
            from . import native_credentials
            native_credentials.write(_mac_target(target), secret)
            return
        raise SecretError("Credential Manager is only available on Windows")

    def credman_delete(target: str) -> bool:
        if IS_MACOS and not _allow_insecure():
            from . import native_credentials
            return native_credentials.delete(_mac_target(target))
        return False


# --- named secrets used by wrapper-core --------------------------------------------------------------
def get_registry_token(paths: Paths | None = None) -> str | None:
    """Self-heal read token: env (dev/CI) → Credential Manager → DPAPI file."""
    tok = os.environ.get("AUTOMAGIX_REGISTRY_TOKEN") or credman_read("AUTOMAGIX/registry_token")
    if tok:
        return tok.strip()
    paths = paths or Paths()
    f = paths.secrets / "registry_token.dpapi"
    if f.exists():
        try:
            return unprotect_file(f).decode("utf-8").strip()
        except SecretError:
            return None
    return None


def get_logging_token(paths: Paths | None = None) -> str | None:
    """Explicit per-user backend first; unconfigured profiles retain legacy env/DPAPI reads."""
    paths = paths or Paths()
    from .paths import platform_config
    config = platform_config(paths)
    if 'logging_auth' in config:
        from .logging_enrollment import enrolled_token
        return enrolled_token(paths, config)  # explicit backend never falls through to legacy credentials
    tok = os.environ.get("AUTOMAGIX_LOGGING_TOKEN")
    if tok:
        return tok.strip()
    f = paths.secrets / "logging_token.dpapi"
    if f.exists():
        try:
            return unprotect_file(f).decode("utf-8").strip()
        except SecretError:
            return None
    return None


def get_llm_key() -> str | None:
    key = os.environ.get("AUTOSTATION_LLM_KEY") or credman_read("AUTOMAGIX/llm_key")
    return key.strip() if key else None


def logging_key_blob(paths: Paths | None = None) -> Path | None:
    paths = paths or Paths()
    f = paths.secrets / "logging_key.dpapi"
    return f if f.exists() else None


# Names that may be rotated via a manifest secret_refresh entry.  Only these are accepted — no path traversal.
_REFRESHABLE_SECRETS = frozenset(("logging_key", "registry_token", "logging_token", "llm_key"))


def refresh_dpapi_secret(paths: "Paths", name: str, plaintext: bytes) -> Path:
    """Atomically replace the DPAPI blob for ``name`` with a freshly-encrypted copy of ``plaintext``.

    Called by self-heal when the manifest carries a ``secret_refresh`` entry.  The plaintext is never
    written to disk — only the DPAPI-encrypted blob is persisted.  The caller is responsible for clearing
    the ``plaintext`` reference immediately after this returns.

    Raises SecretError if DPAPI fails, ValueError if the name is not in the allowed set.
    """
    if name not in _REFRESHABLE_SECRETS:
        raise ValueError(f"unknown refreshable secret {name!r}; allowed: {sorted(_REFRESHABLE_SECRETS)}")
    dst = paths.secrets / f"{name}.dpapi"
    if IS_MACOS and not _allow_insecure():
        for retired in dst.parent.glob("*.keychain-retired"):
            wipe_file(retired)
    blob = dpapi_protect(plaintext)
    if IS_MACOS and _keychain_reference(blob):
        _replace_keychain_file(dst, blob)
        return dst
    staging = dst.with_suffix(".dpapi.new")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_bytes(blob)
    if not restrict_to_owner(staging):
        wipe_file(staging)
        raise SecretError(f"cannot restrict {staging.name} to owner; refusing to write secret")
    os.replace(staging, dst)
    return dst


class TempPrivateKey:
    """Context manager that materialises the logging SSH key for the few seconds `git push` needs it.

    OpenSSH cannot read a key from memory on Windows, so the decrypted key is written to a per-process temp file
    in the user's private ``secrets`` dir with an owner-only ACL and is wiped in ``finally``. (The assessment's
    "never on disk" goal is not achievable with stock OpenSSH; this bounds the exposure window to one push.)
    """

    def __init__(self, blob: Path, workdir: Path):
        self.blob, self.workdir, self.path = blob, workdir, None

    def __enter__(self) -> Path:
        key = unprotect_file(self.blob)
        if not key.endswith(b"\n"):
            key += b"\n"  # OpenSSH rejects keys without a trailing newline
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.path = self.workdir / f".k{os.getpid()}-{os.urandom(4).hex()}"
        self.path.write_bytes(b"")
        if not restrict_to_owner(self.path):  # ACL first, then write; never put a private key in an unrestricted file
            wipe_file(self.path)
            self.path = None
            raise SecretError("cannot restrict the temporary private key file to the owner; refusing to write it")
        self.path.write_bytes(key)
        return self.path

    def __exit__(self, *exc) -> None:
        if self.path:
            wipe_file(self.path)


def main(argv: list[str]) -> int:
    import argparse
    import getpass

    p = argparse.ArgumentParser(prog="wrapper_core secrets")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("protect", help="DPAPI-encrypt a file")
    a.add_argument("--in", dest="src", required=True)
    a.add_argument("--out", required=True)
    a.add_argument("--delete-input", action="store_true")
    c = sub.add_parser("credman-set", help="store a secret in Windows Credential Manager (read from stdin/prompt)")
    c.add_argument("target")
    c.add_argument("--stdin", action="store_true")
    d = sub.add_parser("credman-delete")
    d.add_argument("target")
    args = p.parse_args(argv)
    if args.cmd == "protect":
        protect_file(Path(args.src), Path(args.out), args.delete_input)
        print(f"protected -> {args.out}")
    elif args.cmd == "credman-set":
        secret = sys.stdin.readline().strip() if args.stdin else getpass.getpass("secret: ")
        credman_write(args.target, secret)
        print(f"stored {args.target}")
    elif args.cmd == "credman-delete":
        print("deleted" if credman_delete(args.target) else "not found")
    return 0
