#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p data/drawing/anti/{raw,normalized}
.venv/bin/python docs/drawing/collect_sources.py || echo "Có nguồn chưa thu được, kiểm tra errors.json và tiếp tục với dữ liệu sẵn có."
agy --mode accept-edits -p 'Đọc AGENTS.md và docs/drawing/ANTI.md. Thực hiện một đợt thu thập và chuẩn hóa theo phân công Anti. Kiểm tra các lô đã có để tránh trùng. Chỉ ghi trong data/drawing/anti, không thay đổi lô cũ. Báo mã lô, số nguồn, số bản ghi, hạn chế và kết quả kiểm tra. Nếu thiếu nguồn hãy ghi rõ vào STATUS.md.'
