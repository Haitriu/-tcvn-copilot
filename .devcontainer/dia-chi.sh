#!/usr/bin/env bash
# In địa chỉ và mật khẩu khi hệ thống đã sẵn sàng. Hệ thống chưa chạy thì tự chuẩn bị và mở, nên chạy lại lúc nào cũng được.
cd "$(dirname "$(realpath "$0")")/.." || exit 1
log=data/drawing-demo/khoi-dong.log
running() { pgrep -f '^bash bat-drawing\.sh' > /dev/null; }
ready() { running && grep -q "Mật khẩu thử" "$log" 2>/dev/null; }
preparing() { pgrep -f '^bash .*chuan-bi\.sh' > /dev/null; }

echo "Đang mở hệ thống. Lần đầu mất vài phút, xin chờ…"
for _ in {1..300}; do preparing || break; sleep 2; done
if ! running; then
    # Bước tự động lúc bật máy chưa chạy hoặc bị ngắt.
    if ! command -v uv > /dev/null || [[ ! -e .venv/bin/python || ! -e frontend/node_modules/.package-lock.json ]]; then
        echo "Đang cài thư viện…"
        bash .devcontainer/chuan-bi.sh || { echo "Chưa cài được thư viện, lỗi ở ngay trên. Kiểm tra mạng rồi chạy lại: bash .devcontainer/dia-chi.sh"; exit 1; }
    fi
    bash .devcontainer/mo.sh
fi
for _ in {1..300}; do
    if ready || ! running; then break; fi
    sleep 2
done
if ready; then
    printf '\n  ĐÃ SẴN SÀNG. Chạm vào địa chỉ này để mở:\n\n  %s\n\n  Tài khoản: demo\n  Mật khẩu:  %s\n\n' \
        "$(grep -m1 '^http' "$log")" "$(cat data/drawing-demo/password)"
    echo "  Đăng nhập xong thì đổi mật khẩu ở mục Tài khoản nếu muốn."
    [[ -e data/drawing-demo/da-nap-phap-ly ]] || echo "  Văn bản pháp luật đang được tải, khoảng hai mươi phút nữa duyệt dùng ở mục Chỉ mục & Eval."
    exit 0
fi
echo "Chưa mở được. Dòng cuối của nhật ký:"
tail -n 15 "$log" 2>/dev/null
echo "Chạy lại: bash .devcontainer/dia-chi.sh. Vẫn lỗi thì chụp màn hình này gửi người đưa bạn liên kết."
exit 1
