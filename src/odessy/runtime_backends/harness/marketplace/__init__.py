"""Native DSH bundle marketplace; adapted from DSH's MIT profile reconciliation.

Upstream: apps/cli/src/plugin.ts and dsh-plugin-marketplace 0.5.11
management.js/client.js. Notices accompany this module. Browsing reads metadata;
only explicit mutations write the Odessy-owned profile. No package code is
imported into the service process.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

from odessy.runtime_backends.harness.config import default_home
from odessy.runtime_backends.harness.pin import PINNED_VERSION, verify_version
from odessy.runtime_backends.harness.resources import (
    OWN_BUNDLE_PACKAGE, compose_profile, executable_declaration,
)

REGISTRY = "https://registry.npmjs.org"
COMMUNITY_INDEX = "https://dshopen.org/index.json"
CATALOG_VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?")
PACKAGE_NAME = re.compile(r"^(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*$")
CALCULATOR = "@qqiqiq/dsh-calculator"
CALCULATOR_VERSION = "1.2.0"
CALCULATOR_INTEGRITY = "sha512-DSL8QweHfM78255F2Hz1X1j1lrw6proQv7ChnnyyKlyT5jCpOq1BEHNUOQaK73DrTKrOJ3gOFxGB+9t0ywO8xQ=="
MAX_BYTES = 4 * 1024 * 1024


class MarketplaceError(ValueError):
    """An operation that did not change the active bundle list."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise MarketplaceError("Catalog redirects are not supported")


def _fetch(url: str, limit: int = MAX_BYTES) -> bytes:
    parsed = urlsplit(url)
    if not (url == COMMUNITY_INDEX or (parsed.scheme == "https" and parsed.netloc == "registry.npmjs.org")):
        raise MarketplaceError("Plugin metadata and bundles must come from an approved source")
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "Odessy-Plugins/0.5.1"})
    with build_opener(_NoRedirect).open(request, timeout=20) as response:
        content = response.read(limit + 1)
    if len(content) > limit:
        raise MarketplaceError("Registry response exceeds the download limit")
    return content


def _json(url: str):
    return json.loads(_fetch(url))


def _name(name: str) -> str:
    if not isinstance(name, str) or len(name) > 214 or not PACKAGE_NAME.fullmatch(name):
        raise MarketplaceError("Enter an npm package name")
    return name


def compatibility(meta: dict) -> tuple[bool, str]:
    """Report tested support separately from an author's declared requirements."""
    dsh = meta.get("dsh") or {}
    if not isinstance(dsh, dict) or not isinstance(dsh.get("bundle"), dict) or not dsh["bundle"].get("patch"):
        return False, "This package does not declare a native dsh.bundle.patch"
    if dsh.get("client"):
        return False, "Requires DSH's browser plugin loader, React and client services; Flutter cannot load this panel"
    if meta.get("dependencies") or meta.get("peerDependencies") or meta.get("optionalDependencies"):
        return False, "Package dependencies require separate runtime qualification; this preview installs dependency-free bundles"
    if meta.get("scripts"):
        return False, "Package scripts require separate review; this preview never runs install scripts"
    if meta.get("name") == CALCULATOR and meta.get("version") == CALCULATOR_VERSION:
        return True, f"Native calculator candidate for DSH {PINNED_VERSION}; verify in a new chat after installation"
    required = (meta.get("engines") or {}).get("dsh", "not declared")
    return False, f"Not qualified against Odessy's DSH {PINNED_VERSION}. Author requires: {required}"


def _index_text(value):
    if isinstance(value, dict):
        value = value.get("en")
    return value.strip() if isinstance(value, str) else ""


def _version_key(value):
    match = CATALOG_VERSION.fullmatch(value) if isinstance(value, str) and len(value) <= 80 else None
    if match is None:
        return ()
    prerelease = match[4]
    return (int(match[1]), int(match[2]), int(match[3]), prerelease is None,
            tuple((0, int(part)) if part.isascii() and part.isdecimal() else (1, part)
                  for part in (prerelease or "").split(".")))


def _public_index_rows(document):
    """Read the format-1 metadata needed for Discover; never fetch icons or archive files."""
    if not isinstance(document, dict) or document.get("format") != 1 or not isinstance(document.get("plugins"), list):
        raise MarketplaceError("The community catalog is not a supported index")
    rows, seen = [], set()
    for plugin in document["plugins"]:
        if not isinstance(plugin, dict):
            continue
        name = plugin.get("name")
        if not isinstance(name, str) or len(name) > 214 or not PACKAGE_NAME.fullmatch(name) or name in seen:
            continue
        versions = plugin.get("versions")
        if not isinstance(versions, list):
            continue
        # Only public-npm entries can be resolved by the preview's details and install routes.
        versions = [v for v in versions if isinstance(v, dict) and _version_key(v.get("version"))
                    and isinstance(v.get("source"), dict) and v["source"].get("type") == "npm"
                    and isinstance(v["source"].get("registry", REGISTRY), str)
                    and v["source"].get("registry", REGISTRY).rstrip("/") == REGISTRY]
        if not versions:
            continue
        stable = [v for v in versions if _version_key(v["version"])[3]]
        latest = max(stable or versions, key=lambda v: _version_key(v["version"]))
        seen.add(name)
        rows.append({"name": name, "title": _index_text(plugin.get("title"))[:120],
                     "author": _index_text(plugin.get("author"))[:120],
                     "description": _index_text(plugin.get("description"))[:1000],
                     "version": latest["version"]})
    return rows


def _matches_installation(plugin, record):
    expected = record.get("files") if isinstance(record, dict) else None
    if not isinstance(expected, dict) or not expected:
        return False
    if plugin.is_symlink() or not plugin.resolve().is_relative_to(plugin.parent.parent.resolve()):
        return False
    actual = {}
    for path in plugin.rglob("*"):
        if path.is_symlink() or not path.resolve().is_relative_to(plugin.resolve()):
            return False
        if path.is_file():
            relative = path.relative_to(plugin).as_posix()
            if relative not in expected or path.stat().st_size > MAX_BYTES:
                return False
            actual[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    return actual == expected


def reviewed_native_tools(profile_dir: Path) -> frozenset[str]:
    """Return tool names from an enabled, verified marketplace installation only."""
    try:
        manifest = json.loads((profile_dir / "package.json").read_text(encoding="utf-8"))
        bundles = manifest["dsh"]["profile"]["bundles"]
        if CALCULATOR not in bundles:
            return frozenset()
        record = manifest["odessyMarketplace"][CALCULATOR]
        plugin = profile_dir / "node_modules" / CALCULATOR
        if (record["version"] == CALCULATOR_VERSION and record["integrity"] == CALCULATOR_INTEGRITY
                and _matches_installation(plugin, record)):
            return frozenset({"calculate"})
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return frozenset()


class Marketplace:
    """Catalog metadata and serialized changes to one Odessy-owned ACP profile."""

    def __init__(self, *, home=None, executable=None, fetch=_fetch, read_json=_json):
        self.home = Path(home or os.environ.get("ODESSY_HARNESS_HOME") or default_home()).resolve()
        self.profile = os.environ.get("ODESSY_HARNESS_PROFILE", "acp") or "acp"
        if not re.fullmatch(r"[A-Za-z0-9_-]+", self.profile):
            raise MarketplaceError("The active Harness profile name is invalid")
        runtime_dir = os.environ.get("ODESSY_HARNESS_RUNTIME_DIR", "")
        self.executable = str(executable or os.environ.get("ODESSY_HARNESS_EXE") or
                              (Path(runtime_dir) / executable_declaration()["file"] if runtime_dir else ""))
        self._fetch, self._json = fetch, read_json
        self._lock = threading.Lock()
        self._index_lock = threading.Lock()
        self._index_cache = None

    @property
    def directory(self):
        return self.home / "profiles" / self.profile

    def catalog(self, query=""):
        if len(query) > 100:
            raise MarketplaceError("Search must be 100 characters or fewer")
        if query.startswith("@") or PACKAGE_NAME.fullmatch(query or "") and "dsh" in query:
            try:
                detail = self.details(query)
                return {"items": [detail], "source": REGISTRY, "source_label": "Public npm registry", "runtime": PINNED_VERSION}
            except Exception:
                pass
        # DSH itself ships no default index. Odessy starts with one published community
        # index and also accepts exact public npm package names, including the calculator.
        try:
            with self._index_lock:
                now = time.monotonic()
                if self._index_cache is None or now >= self._index_cache[0]:
                    self._index_cache = (now + 300, _public_index_rows(self._json(COMMUNITY_INDEX)))
                rows = self._index_cache[1]
            words = query.casefold().split()
            matches = [row for row in rows if all(word in " ".join(
                row[key] for key in ("name", "title", "author", "description")).casefold() for word in words)]
            if matches or not query:
                return {"items": matches[:40], "source": COMMUNITY_INDEX,
                        "source_label": "Open Plugin Market", "runtime": PINNED_VERSION}
        except (OSError, ValueError, TypeError):
            pass
        data = self._json(REGISTRY + "/-/v1/search?" + urlencode({"text": "dsh-plugin " + query, "size": 30}))
        return {"items": [{"name": p["name"], "version": p.get("version", ""),
                           "description": p.get("description", "")} for row in data.get("objects", [])
                          if isinstance(p := row.get("package"), dict) and p.get("name")],
                "source": REGISTRY, "source_label": "Public npm registry", "runtime": PINNED_VERSION}

    def details(self, name, version="latest"):
        _name(name)
        if not re.fullmatch(r"[0-9A-Za-z.+_-]+", version):
            raise MarketplaceError("Invalid package version")
        meta = self._json(REGISTRY + "/" + quote(name, safe="") + "/" + quote(version, safe=""))
        supported, reason = compatibility(meta)
        return {"name": meta["name"], "version": meta["version"],
                "description": str(meta.get("description", "")), "license": str(meta.get("license", "Unspecified")),
                "runtime": PINNED_VERSION, "required_runtime": str((meta.get("engines") or {}).get("dsh", "Not declared")),
                "installable": supported, "compatibility": reason,
                "bundle": bool((meta.get("dsh") or {}).get("bundle")), "source": REGISTRY}

    def inventory(self):
        path = self.directory / "package.json"
        manifest = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        bundles = manifest.get("dsh", {}).get("profile", {}).get("bundles", [])
        records = manifest.get("odessyMarketplace", {})
        return {"profile": self.profile, "runtime": PINNED_VERSION,
                "configured": bool(self.executable),
                "items": [{"name": name, "version": record["version"], "enabled": name in bundles}
                          for name, record in records.items()],
                "restart": "Changes apply to new Harness chats. Close and reopen existing chats; running sessions keep their loaded plugins."}

    def _runtime(self):
        if not self.executable:
            raise MarketplaceError("The pinned Harness runtime is not configured")
        verify_version([self.executable], env=os.environ)

    def install(self, name, version):
        _name(name)
        if not isinstance(version, str) or not re.fullmatch(r"[0-9A-Za-z.+_-]+", version):
            raise MarketplaceError("Invalid package version")
        with self._lock:
            self._runtime()
            meta = self._json(REGISTRY + "/" + quote(name, safe="") + "/" + quote(version, safe=""))
            allowed, reason = compatibility(meta)
            if not allowed:
                raise MarketplaceError(reason)
            if (meta.get("dist") or {}).get("integrity") != CALCULATOR_INTEGRITY:
                raise MarketplaceError("The published archive does not match the reviewed calculator")
            archive = self._fetch(meta["dist"]["tarball"])
            digest = "sha512-" + base64.b64encode(hashlib.sha512(archive).digest()).decode()
            if digest != CALCULATOR_INTEGRITY:
                raise MarketplaceError("Plugin archive integrity verification failed")
            # All preflight writes are in a private home. The active profile is untouched.
            with tempfile.TemporaryDirectory(prefix="odessy-plugin-") as temporary:
                stage_home = Path(temporary)
                stage_profile = stage_home / "profiles" / self.profile
                active = self.directory / "package.json"
                before = active.read_bytes() if active.exists() else None
                if self.directory.exists():
                    shutil.copytree(self.directory, stage_profile, symlinks=False)
                compose_profile(stage_profile, profile=self.profile)
                manifest_path = stage_profile / "package.json"
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                if name in manifest.get("dependencies", {}) or name in manifest.get("dsh", {}).get("profile", {}).get("bundles", []):
                    raise MarketplaceError("This package is already installed; use Enable or Disable")
                plugin = stage_profile / "node_modules" / name
                if plugin.exists():
                    raise MarketplaceError("A package already exists at this location")
                self._extract(archive, plugin)
                actual = json.loads((plugin / "package.json").read_text(encoding="utf-8"))
                if actual.get("name") != name or actual.get("version") != version or not compatibility(actual)[0]:
                    raise MarketplaceError("Archive package metadata does not match the selection")
                patch = plugin / str(actual["dsh"]["bundle"]["patch"])
                if not patch.resolve().is_relative_to(plugin.resolve()) or not patch.is_file():
                    raise MarketplaceError("The bundle patch is missing or outside the package")
                files = {str(p.relative_to(plugin).as_posix()): hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in plugin.rglob("*") if p.is_file()}
                record = {"version": version, "integrity": digest, "files": files}
                manifest.setdefault("dependencies", {})[name] = version
                manifest["dsh"]["profile"]["bundles"].append(name)
                manifest.setdefault("odessyMarketplace", {})[name] = record
                manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
                env = {**os.environ, "DSH_HOME": str(stage_home)}
                result = subprocess.run([self.executable, "--profile", self.profile, "--dump-config"], env=env,
                                        capture_output=True, timeout=40, creationflags=0x08000000 if os.name == "nt" else 0)
                if result.returncode:
                    raise MarketplaceError("The pinned runtime rejected the staged bundle composition")
                # Preserve concurrent operator edits; never publish a stale profile snapshot.
                active = self.directory / "package.json"
                if (active.read_bytes() if active.exists() else None) != before:
                    raise MarketplaceError("The profile changed during installation; retry")
                if before is not None:
                    original = json.loads(before)
                    staged_original = json.loads(before)
                    staged_original.setdefault("dependencies", {})[name] = version
                    staged_original["dsh"]["profile"]["bundles"].append(name)
                    staged_original.setdefault("odessyMarketplace", {})[name] = record
                    manifest = staged_original
                    if OWN_BUNDLE_PACKAGE not in original["dsh"]["profile"]["bundles"]:
                        raise MarketplaceError("The active profile is missing Odessy's bridge")
                else:
                    compose_profile(self.directory, profile=self.profile)
                    before = active.read_bytes()
                target = self.directory / "node_modules" / name
                if target.exists():
                    raise MarketplaceError("The plugin destination is already occupied")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(plugin, target)
                if active.read_bytes() != before:
                    raise MarketplaceError("The profile changed during installation; retry")
                self._commit(active, manifest)
            return self.inventory()

    @staticmethod
    def _extract(archive, destination):
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as bundle:
            members = bundle.getmembers()
            if len(members) > 500 or sum(m.size for m in members) > MAX_BYTES:
                raise MarketplaceError("Plugin archive exceeds extraction limits")
            for member in members:
                path = PurePosixPath(member.name)
                if (not path.parts or path.parts[0] != "package" or ".." in path.parts or
                        "\\" in member.name or ":" in member.name or not (member.isfile() or member.isdir())):
                    raise MarketplaceError("Plugin archive contains unsafe paths or links")
                relative = Path(*path.parts[1:])
                if not relative.parts:
                    continue
                target = destination / relative
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with bundle.extractfile(member) as source:
                        target.write_bytes(source.read())

    @staticmethod
    def _commit(path, manifest):
        fd, filename = tempfile.mkstemp(prefix=".marketplace-", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(manifest, stream, indent=2)
                stream.write("\n")
            os.replace(filename, path)
        finally:
            Path(filename).unlink(missing_ok=True)

    def set_enabled(self, name, enabled):
        _name(name)
        with self._lock:
            path = self.directory / "package.json"
            manifest = json.loads(path.read_text(encoding="utf-8"))
            record = manifest.get("odessyMarketplace", {}).get(name)
            if name != CALCULATOR or not record or record.get("integrity") != CALCULATOR_INTEGRITY:
                raise MarketplaceError("Only marketplace-managed bundles can be changed")
            bundles = manifest["dsh"]["profile"]["bundles"]
            if OWN_BUNDLE_PACKAGE not in bundles:
                raise MarketplaceError("The profile is missing Odessy's built-in bridge")
            if enabled and name not in bundles:
                self._runtime()
                plugin = self.directory / "node_modules" / name
                actual = json.loads((plugin / "package.json").read_text(encoding="utf-8"))
                if not _matches_installation(plugin, record):
                    raise MarketplaceError("The installed plugin was changed; enabling was refused")
                if not compatibility(actual)[0]:
                    raise MarketplaceError("The installed plugin is no longer a supported bundle")
                bundles.append(name)
            elif not enabled:
                bundles[:] = [item for item in bundles if item != name]
            self._commit(path, manifest)
            return self.inventory()
