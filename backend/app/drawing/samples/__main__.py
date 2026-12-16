from argparse import ArgumentParser
from pathlib import Path

from . import DEFAULT_DIR, generate

if __name__ == "__main__":
    parser = ArgumentParser(description="Sinh dữ liệu mẫu cao tốc")
    parser.add_argument("--out", type=Path, default=DEFAULT_DIR)
    generate(parser.parse_args().out)
