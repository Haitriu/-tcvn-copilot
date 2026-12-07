import argparse
from getpass import getpass

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.admin import UserCreate, insert_user
from app.auth.models import User, lock_auth_state
from app.core.config import get_settings
from app.core.db import init_db, make_engine


def main() -> None:
    parser = argparse.ArgumentParser(description="Tạo quản trị viên đầu tiên")
    parser.add_argument("--username", required=True, help="Tên đăng nhập")
    args = parser.parse_args()
    settings = get_settings()
    password = settings.admin_password
    try:
        data = UserCreate(
            username=args.username,
            password=password if password is not None else getpass("Mật khẩu quản trị viên: "),
            role="admin",
        )
        user = data.new_user()
    except ValidationError:
        parser.exit(1, "Tên đăng nhập không hợp lệ\n")
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")

    engine = make_engine(settings.database_url)
    try:
        init_db(engine)
        with Session(engine) as db, db.begin():
            lock_auth_state(db, "admin")
            if db.scalar(select(User.id).where(User.role == "admin").limit(1)) is not None:
                parser.exit(1, "Đã có tài khoản quản trị viên\n")
            insert_user(db, user, actor_id=None)
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    finally:
        engine.dispose()
    print("Đã tạo quản trị viên đầu tiên")


if __name__ == "__main__":
    main()
