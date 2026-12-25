import subprocess
from pathlib import Path


def git(cwd: Path, *args: str) -> str:
    """Run git in cwd and return its output. Raises with git's message on failure."""
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"git {args[0]} failed: {result.stderr.strip()}")
    return result.stdout
