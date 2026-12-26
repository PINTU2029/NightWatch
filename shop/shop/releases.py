"""A tiny but real deploy system: every deploy is a folder of source, a diff, and up/down migrations."""
import difflib
import hashlib
import importlib.util
import json
import shutil
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from . import settings as S

MODULES = ("cache", "catalog", "orders", "pricing", "checkout")


@dataclass
class Deploy:
    id: str
    version: str
    author: str
    message: str
    diff: str
    files: list[str]
    migration_up: list[str]
    migration_down: list[str]
    deployed_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    kind: str = "deploy"

    def public(self) -> dict:
        return dict(self.__dict__)


class Releases:
    def __init__(self):
        self.dir = S.RELEASES_DIR
        shutil.rmtree(self.dir, ignore_errors=True)
        self.history: list[Deploy] = []
        self.patch = 0

    def path(self, version: str) -> Path:
        return self.dir / version

    @property
    def current(self) -> Deploy:
        return self.history[-1]

    def files(self, version: str) -> dict[str, str]:
        return {p.name: p.read_text() for p in sorted(self.path(version).iterdir()) if p.is_file()}

    def create(self, author: str, message: str, files: dict[str, str], up=(), down=(), kind="deploy") -> Deploy:
        version = f"v2.14.{self.patch}"
        self.patch += 1
        old = self.files(self.current.version) if self.history else {}
        diff = []
        for name in sorted(files):
            if old and files[name] != old.get(name, ""):
                diff += difflib.unified_diff(old.get(name, "").splitlines(), files[name].splitlines(),
                                             f"a/{name}", f"b/{name}", lineterm="", n=3)
        if up:
            diff += ["--- /dev/null", f"+++ b/migrations/{version}.sql"] + [f"+{s};" for s in up]
        changed = [n for n in files if old and files[n] != old.get(n)] + ([f"migrations/{version}.sql"] if up else [])
        p = self.path(version)
        p.mkdir(parents=True)
        for name, text in files.items():
            (p / name).write_text(text)
        stamp = datetime.now(timezone.utc).isoformat()
        d = Deploy(hashlib.sha1(f"{version}{message}{stamp}".encode()).hexdigest()[:7], version, author, message,
                   "\n".join(diff), changed, list(up), list(down), kind=kind)
        self.history.append(d)
        return d

    def load(self, version: str) -> tuple[SimpleNamespace, dict]:
        mods = {}
        for name in MODULES:
            file = self.path(version) / f"{name}.py"
            spec = importlib.util.spec_from_file_location(f"release_{version.replace('.', '_')}_{name}", file)
            mod = importlib.util.module_from_spec(spec)
            sys.dont_write_bytecode = True
            spec.loader.exec_module(mod)
            mods[name] = mod
        return SimpleNamespace(**mods), json.loads((self.path(version) / "config.json").read_text())

    def before(self, deploy_id: str) -> tuple[Deploy, list[Deploy]]:
        """Last release before `deploy_id`, plus every deploy that has to be undone, newest first."""
        i = next((i for i, d in enumerate(self.history) if d.id == deploy_id), None)
        if not i:
            raise KeyError(deploy_id)
        return self.history[i - 1], [d for d in reversed(self.history[i:])]
