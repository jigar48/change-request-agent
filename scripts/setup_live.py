"""Copy the demo shop into workspace/live as its own git repository."""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "shop"
LIVE = ROOT / "workspace" / "live"


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True)


def setup_live(target: Path, reset: bool = False) -> None:
    if target.exists() and any(target.iterdir()):
        if not reset:
            raise FileExistsError(f"{target} already exists. Use --reset to replace it.")
        # Empty the folder instead of deleting it, so a running container keeps its mount.
        for child in target.iterdir():
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()

    shutil.copytree(
        SOURCE, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__")
    )
    (target / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    git(target, "init", "--quiet", "--initial-branch=main")
    # A demo identity, stored only in this repo, keeps personal details out of its history.
    git(target, "config", "user.name", "Demo Shop")
    git(target, "config", "user.email", "demo@shop.example")
    git(target, "config", "commit.gpgsign", "false")
    git(target, "add", "--all")
    git(target, "commit", "--quiet", "-m", "Initial shop")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reset", action="store_true", help="discard workspace/live and start again"
    )
    args = parser.parse_args()
    try:
        setup_live(LIVE, reset=args.reset)
    except FileExistsError as error:
        print(error, file=sys.stderr)
        return 1
    print(f"Live shop ready in {LIVE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
