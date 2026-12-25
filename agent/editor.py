"""The only three operations the editing agent has. Every path is checked here, in code."""

from collections.abc import Callable
from pathlib import Path, PurePosixPath

from agent.config import ALLOWED_FOLDERS


class EditError(Exception):
    """The edit was refused. The message is safe to show to the agent."""


class Editor:
    def __init__(self, root: Path, log: Callable[[str, str], None] = lambda kind, detail: None):
        self.root = root.resolve()
        self.log = log

    def list_files(self) -> list[str]:
        files = []
        for folder in ALLOWED_FOLDERS:
            for path in sorted((self.root / folder).rglob("*")):
                if path.is_file() and not path.is_symlink():
                    files.append(path.relative_to(self.root).as_posix())
        return files

    def read_file(self, path: str) -> str:
        file = self._resolve(path)
        try:
            return file.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            raise EditError(f"{path} is not a text file") from None

    def replace_text(self, path: str, old: str, new: str) -> None:
        text = self.read_file(path)
        count = text.count(old) if old else 0
        if count != 1:
            raise EditError(f"The text to replace must appear exactly once in {path}, found {count}")
        self._resolve(path).write_text(text.replace(old, new), encoding="utf-8")
        self.log("edited", path)

    def _resolve(self, path: str) -> Path:
        parts = PurePosixPath(path).parts
        if (
            "\0" in path
            or len(parts) < 2
            or parts[0] not in ALLOWED_FOLDERS
            or ".." in parts
        ):
            self._refuse(path, f"only files in {', '.join(ALLOWED_FOLDERS)} are allowed")
        file = self.root
        for part in parts:
            file = file / part
            if file.is_symlink():
                self._refuse(path, "symlinks are not allowed")
        if not file.is_file():
            raise EditError(f"{path} does not exist")
        return file

    def _refuse(self, path: str, reason: str):
        self.log("path_refused", path)
        raise EditError(f"{path!r} refused: {reason}")
