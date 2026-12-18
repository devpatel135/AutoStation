#!/usr/bin/env python3
"""Build/validate native framework variants for the existing immutable registry feed.

Only trusted native release jobs create these inputs. A sidecar is transport metadata,
not a signature or a production qualification claim. No browser binaries are downloaded.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from native_bundle import framework_tree_digest, stage_framework, target

PLATFORMS = {"macos-arm64", "macos-x64"}


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_metadata(sidecar, root):
    """Validate bounded paths, actual bytes and platform identity before registry merge."""
    original_root, original_sidecar = Path(root).absolute(), Path(sidecar).absolute()
    if original_root.is_symlink() or original_sidecar.is_symlink() or any(
            p.is_symlink() for p in original_sidecar.parents
            if p != original_root and original_root in p.parents):
        raise ValueError("Native artifacts cannot traverse symlinks")
    root, sidecar = original_root.resolve(), original_sidecar.resolve()
    if root not in sidecar.parents or not sidecar.is_file():
        raise ValueError("Native sidecar must be a regular file under its artifact root")
    if sidecar.stat().st_size > 16384:
        raise ValueError("Native metadata oversized")
    data = json.loads(sidecar.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != {"schema_version", "component", "version", "platform", "url", "sha256"}:
        raise ValueError("Invalid native artifact metadata fields")
    version, platform = data["version"], data["platform"]
    if type(data["schema_version"]) is not int or data["schema_version"] != 1 or data["component"] != "execution-framework" or not isinstance(platform, str) or platform not in PLATFORMS:
        raise ValueError("Invalid native artifact component/platform")
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?", version):
        raise ValueError("Invalid native artifact version")
    expected = f"artifacts/components/execution-framework-{version}-{platform}.zip"
    if data["url"] != expected or sidecar.relative_to(root).as_posix() != expected + ".json":
        raise ValueError("Native artifact path does not match identity")
    artifact = root / expected
    if any(p.is_symlink() for p in [artifact, *artifact.parents] if p != root and root in p.parents):
        raise ValueError("Native artifacts cannot traverse symlinks")
    if not artifact.is_file() or artifact.stat().st_size > 1_000_000_000:
        raise ValueError("Native artifact missing or oversized")
    if not isinstance(data["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", data["sha256"]) or sha256(artifact) != data["sha256"]:
        raise ValueError("Native artifact SHA256 mismatch")
    with zipfile.ZipFile(artifact) as archive:
        entries = archive.infolist()
        names = [i.filename for i in entries]
        if len(entries) > 50000 or len(set(names)) != len(names) or sum(i.file_size for i in entries) > 1_000_000_000:
            raise ValueError("Native archive oversized or duplicate paths")
        for info in entries:
            path = PurePosixPath(info.filename)
            if path.is_absolute() or path.as_posix() != info.filename.rstrip("/") or ".." in path.parts or "\\" in info.filename or ":" in info.filename or stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError("Unsafe native archive path")
        required = {"VERSION", "platform.json", "package.json", "node/node", "node/LICENSE-node.txt", "index.js", "lib/wrapper.js", "node_modules/playwright-core/package.json", "node_modules/playwright-core/index.js"}
        if not required <= set(names):
            raise ValueError("Native archive incomplete")
        for small in ("VERSION", "platform.json", "package.json", "node_modules/playwright-core/package.json"):
            if archive.getinfo(small).file_size > 1_000_000:
                raise ValueError("Native archive metadata oversized")
        if archive.read("VERSION").decode().strip() != version or json.loads(archive.read("platform.json")) != {"platform": platform}:
            raise ValueError("Native archive platform/version mismatch")
        package = json.loads(archive.read("package.json"))
        playwright = json.loads(archive.read("node_modules/playwright-core/package.json"))
        if not isinstance(package, dict) or not isinstance(playwright, dict) or not isinstance(package.get("dependencies"), dict) or package.get("name") != "execution-framework" or package.get("version") != version or package["dependencies"].get("playwright-core") != playwright.get("version"):
            raise ValueError("Native archive package identity/dependency mismatch")
        if not archive.getinfo("node/node").external_attr >> 16 & 0o111:
            raise ValueError("Native Node must be executable")
    return data


def build(source, out, *, runner=None):
    """Validate native Node and exact Playwright pin; produce deterministic ZIP + sidecar."""
    os_name, arch = target()
    if os_name != "macos":
        raise ValueError("Native framework release requires a macOS build host")
    source, out = Path(source), Path(out)
    with tempfile.TemporaryDirectory(prefix="autostation-native-") as temporary:
        stage = Path(temporary) / "framework"
        stage_framework(source, framework_tree_digest(source), stage, os_name, arch, runner=runner)
        version = (stage / "VERSION").read_text().strip()
        platform = f"{os_name}-{arch}"
        (stage / "platform.json").write_text(json.dumps({"platform": platform}, sort_keys=True) + "\n")
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?", version):
            raise ValueError("Invalid framework VERSION")
        relative = f"artifacts/components/execution-framework-{version}-{platform}.zip"
        artifact = out / relative
        artifact.parent.mkdir(parents=True, exist_ok=True)
        if artifact.exists() or Path(str(artifact) + ".json").exists():
            raise ValueError("Refusing to overwrite an existing native artifact")
        with zipfile.ZipFile(artifact, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for path in sorted(stage.rglob("*")):
                if not path.is_file():
                    continue
                info = zipfile.ZipInfo(path.relative_to(stage).as_posix(), (2020, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = (0o100755 if path.stat().st_mode & 0o111 else 0o100644) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, path.read_bytes(), compresslevel=9)
        metadata = {"schema_version": 1, "component": "execution-framework", "version": version,
                    "platform": platform, "url": relative, "sha256": sha256(artifact)}
        sidecar = Path(str(artifact) + ".json")
        sidecar.write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n")
        load_metadata(sidecar, out)
        return metadata


def merge(manifest, root, out, new_dir, new_files, *, incoming=False):
    """Merge validated native sidecars; append-only means differing ZIP bytes always fail."""
    root, out = Path(root), Path(out)
    sidecars = sorted((root / "artifacts/components").glob("execution-framework-*-macos-*.zip.json"))
    if incoming and not sidecars:
        raise ValueError("Native release job supplied no artifact metadata")
    for sidecar in sidecars:
        data = load_metadata(sidecar, root)
        versions = manifest.get("components", {}).get("execution-framework", {}).get("versions", {})
        if data["version"] not in versions:
            # Preserve old artifacts during bootstrap; only attach to still-published versions.
            if incoming:
                raise ValueError("Native artifact version does not match a published framework version")
            continue
        record = {k: data[k] for k in ("url", "sha256")}
        variants = versions[data["version"]].setdefault("platform_artifacts", {})
        if data["platform"] in variants and variants[data["platform"]] != record:
            raise ValueError("Native platform release is immutable; bump execution-framework VERSION")
        for relative in (data["url"], data["url"] + ".json"):
            source, dest = root / relative, out / relative
            if dest.exists() and sha256(dest) != sha256(source):
                raise ValueError("Native artifact bytes are immutable; bump execution-framework VERSION")
            if not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, dest)
                if incoming and new_dir:
                    new = Path(new_dir) / relative
                    new.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, new)
                    new_files.append(relative)
        variants[data["platform"]] = record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(build(args.source, args.out), sort_keys=True))
    except (ValueError, OSError, KeyError, TypeError, zipfile.BadZipFile, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"native framework release: {exc}\n")


if __name__ == "__main__":
    main()
