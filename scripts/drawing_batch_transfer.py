"""Copy a single Drawing batch between trusted local staging directories."""

import argparse
import csv
import hashlib
import re
import shutil
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

REQUIRED = (
    "raw_path", "raw_sha256", "normalized_path", "normalized_sha256",
    "source", "license", "received_at", "transform", "records", "status",
)


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checked_file(root: Path, rel: PurePosixPath) -> Path:
    path = root
    for field in rel.parts:
        path = path / field
        if path.is_symlink():
            raise ValueError(f"Từ chối liên kết tượng trưng: {rel}")
    if not path.is_file():
        raise ValueError(f"Thiếu tệp thường: {rel}")
    return path


def batch_files(root: Path, batch: str) -> dict[PurePosixPath, str]:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", batch):
        raise ValueError("Mã lô không hợp lệ")
    manifest = PurePosixPath("normalized", batch, "manifest.csv")
    manifest_path = checked_file(root, manifest)
    manifest_hash = digest(manifest_path)
    files = {manifest: manifest_hash}
    normalized = set()
    with manifest_path.open(encoding="utf-8-sig", newline="") as stream:
        for number, row in enumerate(csv.DictReader(stream), 2):
            if not all((row.get(key) or "").strip() for key in REQUIRED):
                raise ValueError(f"Dòng {number}: thiếu trường manifest bắt buộc")
            if int(row["records"]) < 1:
                raise ValueError(f"Dòng {number}: số bản ghi không hợp lệ")
            for kind in ("raw", "normalized"):
                value = row[f"{kind}_path"]
                rel = PurePosixPath(value)
                want = row[f"{kind}_sha256"].lower()
                if (value != rel.as_posix() or "\\" in value or ".." in rel.parts
                        or rel.parts[:2] != (kind, batch) or len(rel.parts) < 3 or rel == manifest):
                    raise ValueError(f"Dòng {number}: sai đường dẫn {kind}")
                if kind == "normalized":
                    if rel in normalized:
                        raise ValueError(f"Dòng {number}: trùng tệp chuẩn hóa")
                    normalized.add(rel)
                if files.get(rel, want) != want or digest(checked_file(root, rel)) != want:
                    raise ValueError(f"Dòng {number}: sai SHA-256 tệp {kind}")
                files[rel] = want
    if not normalized or digest(manifest_path) != manifest_hash:
        raise ValueError("Manifest trống hoặc đã thay đổi khi đọc")
    return files


def transfer(source: Path, destination: Path, batch: str) -> None:
    """Validate and copy into a new directory; never mutate an existing batch."""
    source, destination = source.absolute(), destination.absolute()
    if source.is_symlink() or not source.is_dir():
        raise ValueError("Nguồn phải là thư mục cục bộ, không phải liên kết")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Đích đã tồn tại: {destination}")
    if destination.is_relative_to(source):
        raise ValueError("Đích không được nằm trong thư mục nguồn")
    files = batch_files(source, batch)
    with TemporaryDirectory(dir=destination.parent, prefix=".drawing-batch-") as temp:
        stage = Path(temp) / "verified"
        for rel in files:
            target = stage / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(checked_file(source, rel), target)
        if batch_files(stage, batch) != files:
            raise ValueError("Lô bị thay đổi trong quá trình chép")
        # Exclusive mkdir reserves the destination without replacing any existing path.
        destination.mkdir(mode=0o700)
        try:
            stage.replace(destination)
        except OSError:
            destination.rmdir()
            raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("direction", choices=("push", "pull"), help="đẩy/kéo qua thư mục đệm cục bộ")
    parser.add_argument("batch")
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        transfer(args.source, args.destination, args.batch)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Lô không được sao chép: {exc}\n")
    print(f"{args.direction}: đã xác minh và chép lô {args.batch}")


if __name__ == "__main__":
    main()
