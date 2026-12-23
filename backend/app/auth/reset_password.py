"""Đặt lại mật khẩu từ máy chủ, dùng khi chính quản trị viên quên mật khẩu."""

import argparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.admin import reset_password
from app.auth.models import User
from app.core.config import get_settings
from app.core.db import init_db, make_engine


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username", required=True, help="Tên đăng nhập")
    args = parser.parse_args()
    engine = make_engine(get_settings().database_url)
    try:
        init_db(engine)
        with Session(engine) as db, db.begin():
            user = db.scalar(select(User).where(User.username == args.username))
            if user is None:
                parser.exit(1, "Không tìm thấy người dùng\n")
            password = reset_password(db, user, None)
    finally:
        engine.dispose()
    print(f"Mật khẩu mới (chỉ hiện một lần): {password}")


if __name__ == "__main__":
    main()
