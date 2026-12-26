"""Tải tệp mô hình e5-small từ Hugging Face vào DATA_DIR/models. Chạy: python -m app.retrieval.model_files

Tệp là bản chuyển sang ONNX của intfloat/multilingual-e5-small (giấy phép MIT), ghim theo phiên bản và mã SHA-256.
"""

import hashlib
from pathlib import Path

import httpx

from app.retrieval.embed import e5_directory

SOURCE = "https://huggingface.co/Xenova/multilingual-e5-small/resolve/761b726dd34fb83930e26aab4e9ac3899aa1fa78"
FILES = {
    "model.onnx": (f"{SOURCE}/onnx/model_uint8.onnx", "ee13574a23e4384619a172d4c0c8c6b825528fde30258c56130d5e3efcc9c8f1"),
    "tokenizer.json": (f"{SOURCE}/tokenizer.json", "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"),
}


def fetch(client: httpx.Client, directory: Path | None = None) -> bool:
    """Tải các tệp còn thiếu. Trả về True nếu có tải. Tệp sai mã SHA-256 bị bỏ, không bao giờ được dùng."""
    directory = directory or e5_directory()
    directory.mkdir(parents=True, exist_ok=True)
    fetched = False
    for name, (url, sha256) in FILES.items():
        target = directory / name
        if target.is_file():
            continue
        part, digest = target.with_suffix(".part"), hashlib.sha256()
        try:
            with client.stream("GET", url, follow_redirects=True) as response, part.open("wb") as out:
                response.raise_for_status()
                for block in response.iter_bytes(1 << 20):
                    digest.update(block)
                    out.write(block)
            if digest.hexdigest() != sha256:
                raise ValueError(f"Tệp mô hình {name} không đúng mã SHA-256")
            part.replace(target)
        finally:
            part.unlink(missing_ok=True)
        fetched = True
    return fetched


def main() -> int:
    try:
        with httpx.Client(timeout=60) as client:
            fetched = fetch(client)
    except (httpx.HTTPError, OSError, ValueError) as error:
        print(f"Chưa tải được mô hình tìm theo nghĩa: {error}")
        return 1
    print("Đã tải mô hình tìm theo nghĩa." if fetched else "Đã có mô hình tìm theo nghĩa.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
