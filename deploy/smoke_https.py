"""Chạy trong container api: đăng ký qua HTTPS của Caddy, và kiểm hệ thống ghi đúng IP người dùng chứ không phải IP của Caddy."""

import http.client
import json
import secrets
import socket
import ssl
import time

from app.core.db import SessionLocal
from app.documents.models import AuditLog
from sqlalchemy import select

context = ssl._create_unverified_context()  # chứng chỉ nội bộ của Caddy cho tên miền thử "localhost"
body = json.dumps({"username": "nguoi-thu", "password": secrets.token_hex(12)})
for attempt in range(30):
    try:
        raw = socket.create_connection(("caddy", 443), timeout=5)
        mine = raw.getsockname()[0]
        connection = http.client.HTTPSConnection("localhost", context=context)
        connection.sock = context.wrap_socket(raw, server_hostname="localhost")
        # Địa chỉ giả do người dùng tự gửi phải bị bỏ qua.
        connection.request("POST", "/api/auth/signup", body, {"Content-Type": "application/json", "X-Forwarded-For": "1.2.3.4"})
        response = connection.getresponse()
        break
    except OSError:
        if attempt == 29:
            raise
        time.sleep(1)
answer = json.load(response)
assert response.status == 201 and answer["access_token"], (response.status, answer)
with SessionLocal() as db:
    recorded = db.scalar(select(AuditLog).where(AuditLog.action == "auth.signup")).detail["ip"]
assert recorded == mine, f"IP ghi nhận {recorded}, IP thật {mine}"
print("PASS https: đăng ký được và ghi đúng IP người dùng")
