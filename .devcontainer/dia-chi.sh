#!/usr/bin/env bash
# In địa chỉ và mật khẩu khi hệ thống đã sẵn sàng.
cd "$(dirname "$(realpath "$0")")/.." || exit 1
log=data/drawing-demo/khoi-dong.log
echo "Đang mở hệ thống. Lần đầu mất vài phút, xin chờ…"
for _ in {1..300}; do
    if grep -q "Mật khẩu thử" "$log" 2>/dev/null; then break; fi
    if ! pgrep -f bat-drawing.sh > /dev/null && [[ -s "$log" ]]; then break; fi
    sleep 2
done
if grep -q "Mật khẩu thử" "$log" 2>/dev/null; then
    printf '\n  ĐÃ SẴN SÀNG. Chạm vào địa chỉ này để mở:\n\n  %s\n\n  Tài khoản: demo\n  Mật khẩu:  %s\n\n' \
        "$(grep -m1 '^http' "$log")" "$(cat data/drawing-demo/password)"
    echo "  Đăng nhập xong thì đổi mật khẩu ở mục Tài khoản nếu muốn."
    [[ -e data/drawing-demo/da-nap-phap-ly ]] || echo "  Văn bản pháp luật đang được tải, khoảng hai mươi phút nữa duyệt dùng ở mục Chỉ mục & Eval."
    exit 0
fi
echo "Chưa mở được. Dòng cuối của nhật ký:"; tail -n 15 "$log" 2>/dev/null
echo "Thử lại bằng lệnh: bash .devcontainer/mo.sh && bash .devcontainer/dia-chi.sh"
exit 1
