"""A temporary folder for cookie files that does not outlive a crash."""
import tempfile
from pathlib import Path

TEMP_ROOT = Path(tempfile.gettempdir()) / "video-downloader-helper"


class SessionFolder:
    """Temporary folder for cookie files, deleted on close, or by the next start after a crash."""

    def __init__(self, root=TEMP_ROOT):
        root.mkdir(parents=True, exist_ok=True)
        for old in root.iterdir():
            self._remove(old)
        self.path = Path(tempfile.mkdtemp(dir=root))
        # Windows refuses to delete an open file, which is how other helpers know this folder is in use.
        self._lock = open(self.path / "in-use.lock", "w")

    @staticmethod
    def _remove(folder):
        try:
            (folder / "in-use.lock").unlink(missing_ok=True)
            for file in folder.iterdir():
                file.unlink()
            folder.rmdir()
        except OSError:
            pass  # another running helper owns it

    def close(self):
        self._lock.close()
        self._remove(self.path)
