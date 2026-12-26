#!/bin/sh
# Chạy trong container `backup`: mỗi ngày sao lưu cơ sở dữ liệu và tệp người dùng vào thư mục sao-luu/.
#   (không tham số)     chạy mãi, mỗi ngày một bản, giữ KEEP bản mới nhất
#   mot-lan             sao lưu ngay, in tên bản
#   khoi-phuc <tên>     thay toàn bộ dữ liệu bằng bản đó. api và worker phải đang dừng, xem khoi-phuc.sh
set -eu
umask 077
OUT=/sao-luu
DATA=/data

backup() {
  name=$(date +%Y%m%d-%H%M%S)
  rm -rf "$OUT/.dang-lam"
  mkdir -p "$OUT/.dang-lam"
  # Cơ sở dữ liệu trước, tệp sau: tệp chỉ được thêm nên mọi tệp được nhắc tới đều có trong bản sao.
  pg_dump -Fc -f "$OUT/.dang-lam/db.dump"
  # Không chép models/: tải lại được, và thiếu thì hệ thống tra theo từ.
  tar -C "$DATA" --exclude=./models -czf "$OUT/.dang-lam/data.tar.gz" . || [ $? -eq 1 ]  # 1: có tệp vừa đổi trong lúc đọc
  mv "$OUT/.dang-lam" "$OUT/$name"
  echo "$name"
}

restore() {
  from="$OUT/$1"
  # Đọc thử cả hai tệp trước khi xoá bất cứ thứ gì.
  pg_restore --list "$from/db.dump" >/dev/null
  tar -tzf "$from/data.tar.gz" >/dev/null
  psql -qv ON_ERROR_STOP=1 -c 'DROP SCHEMA public CASCADE' -c 'CREATE SCHEMA public'
  pg_restore -1 --exit-on-error -d "$PGDATABASE" "$from/db.dump"
  find "$DATA" -mindepth 1 -delete
  tar -C "$DATA" -xzf "$from/data.tar.gz"
  echo "Đã khôi phục $1"
}

case "${1:-}" in
  mot-lan) backup ;;
  khoi-phuc) restore "${2:?thiếu tên bản sao lưu}" ;;
  "")
    while :; do
      if [ -z "$(find "$OUT" -mindepth 1 -maxdepth 1 -name '20*' -mmin -1430)" ]; then
        if sh "$0" mot-lan; then  # tiến trình riêng: `set -e` không có tác dụng với hàm gọi trong `if`
          ls -d "$OUT"/20* | sort -r | tail -n +$((${KEEP:-3} + 1)) | while read -r old; do rm -rf "$old"; done
        else
          echo "Sao lưu hỏng, sẽ thử lại sau một giờ."
        fi
      fi
      sleep 3600 & wait $!
    done ;;
  *) echo "Không hiểu tham số: $1"; exit 2 ;;
esac
