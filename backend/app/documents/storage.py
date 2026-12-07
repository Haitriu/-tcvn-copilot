from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO, Protocol


class FileStorage(Protocol):
    def stage(self) -> AbstractContextManager[tuple[BinaryIO, Callable[[Path], None]]]: ...


class LocalFileStorage:
    def __init__(self, upload_dir: Path) -> None:
        self.upload_dir = upload_dir

    @contextmanager
    def stage(self) -> Iterator[tuple[BinaryIO, Callable[[Path], None]]]:
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=self.upload_dir, prefix=".upload-", delete=False) as stream:
            temporary_path = Path(stream.name)

            def publish(destination: Path) -> None:
                destination.parent.mkdir(parents=True, exist_ok=True)
                stream.close()
                temporary_path.replace(destination)

            try:
                yield stream, publish
            finally:
                stream.close()
                temporary_path.unlink(missing_ok=True)


class FakeFileStorage:
    def __init__(self) -> None:
        self.files: dict[Path, bytes] = {}

    @contextmanager
    def stage(self) -> Iterator[tuple[BinaryIO, Callable[[Path], None]]]:
        with BytesIO() as stream:
            def publish(destination: Path) -> None:
                self.files[destination] = stream.getvalue()

            yield stream, publish
