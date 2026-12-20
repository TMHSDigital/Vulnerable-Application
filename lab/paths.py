from pathlib import Path


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def runtime_dir() -> Path:
    path = repo_root() / "runtime"
    path.mkdir(exist_ok=True)
    return path
