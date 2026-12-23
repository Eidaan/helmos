"""Every server runs the versions that were tested: the lock files and pyproject.toml agree."""

import re
import tomllib
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

BACKEND = Path(__file__).resolve().parents[1]


def _pins(path: Path) -> dict[str, str]:
    found = re.findall(r"^([A-Za-z0-9._-]+)(?:\[[^\]]*\])?==([^\s;\\]+)", path.read_text(), re.M)
    return {canonicalize_name(n): v for n, v in found}


def test_what_vercel_and_the_server_install_is_what_was_tested():
    lock, dev = _pins(BACKEND / "requirements.lock"), _pins(BACKEND / "requirements-dev.lock")
    vercel = _pins(BACKEND.parent / "requirements.txt")
    for dep in tomllib.loads((BACKEND / "pyproject.toml").read_text())["project"]["dependencies"]:
        r = Requirement(dep)
        name = canonicalize_name(r.name)
        assert name in lock and r.specifier.contains(lock[name]), f"{dep}: run backend/lock.sh"
        assert name in vercel or name == "uvicorn", f"{dep} is missing from requirements.txt"
    assert lock.items() <= dev.items()
    assert vercel.items() <= lock.items()
    text = (BACKEND / "requirements.lock").read_text()
    assert text.count("--hash=sha256:") >= len(lock)
