#!/usr/bin/env bash
# Đưa toàn bộ hệ thống về một bản sao lưu trong thư mục sao-luu/. Dữ liệu hiện tại được sao lưu trước khi thay.
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
. deploy/compose.sh
if [[ -z "${1:-}" ]]; then
  echo "Các bản đang có:"
  "${compose[@]}" exec -T backup ls /sao-luu
  echo "Chạy: bash khoi-phuc.sh <tên bản>"
  exit 1
fi
[[ "$1" =~ ^[0-9]{8}-[0-9]{6}$ ]] || { echo "Tên bản không hợp lệ: $1"; exit 1; }
read -rp "Thay toàn bộ dữ liệu hiện tại bằng bản $1? Gõ 'khoi phuc' để tiếp tục: " answer
[[ "$answer" == "khoi phuc" ]] || { echo "Đã dừng, chưa thay đổi gì."; exit 1; }
"${compose[@]}" stop api worker
trap '"${compose[@]}" start api worker' EXIT
echo "Bản sao của dữ liệu hiện tại: $("${compose[@]}" exec -T backup sh /sao-luu.sh mot-lan)"
"${compose[@]}" exec -T backup sh /sao-luu.sh khoi-phuc "$1"
