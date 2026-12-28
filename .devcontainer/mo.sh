#!/usr/bin/env bash
# Chạy mỗi lần máy bật: lấy bản mới nhất rồi mở hệ thống ở chế độ nền.
set -euo pipefail
cd "$(dirname "$(realpath "$0")")/.."
mkdir -p data/drawing-demo
log=data/drawing-demo/khoi-dong.log
# Đang chạy rồi thì thôi: mở lần hai sẽ xóa mất nhật ký có địa chỉ.
if pgrep -f '^bash bat-drawing\.sh' > /dev/null; then exit 0; fi
# Chỉ lấy bản mới khi đang ở main và chưa sửa gì. Mất mạng thì chạy bản đang có.
if [[ "$(git branch --show-current)" == main && -z "$(git status --porcelain)" ]]; then
    timeout 60 git pull --ff-only --quiet || echo "Chưa lấy được bản mới, chạy bản đang có."
fi
nohup setsid bash bat-drawing.sh > "$log" 2>&1 < /dev/null &
# Lần đầu: tải văn bản pháp luật chính thức. Chủ hệ thống tự bấm kích hoạt trong mục Chỉ mục & Eval.
done_file=data/drawing-demo/da-nap-phap-ly
if [[ ! -e "$done_file" ]] && ! pgrep -f nap-phap-ly.sh > /dev/null; then
    nohup setsid bash -c "until grep -q 'Mật khẩu thử' '$log'; do sleep 3; done; bash nap-phap-ly.sh && touch '$done_file'" \
        > data/drawing-demo/phap-ly.log 2>&1 < /dev/null &
fi
# Chờ tiến trình nền tách hẳn khỏi cửa sổ lệnh, nếu không nó có thể bị tắt theo khi bước này kết thúc.
for _ in {1..20}; do [[ -s "$log" ]] && break; sleep 0.5; done
