"""CP0: kiểm môi trường trước buổi học. Chạy: python3 check_setup.py"""
import socket
import sys

ok = True
if sys.version_info < (3, 11):
    print(f"  ✗ cần Python 3.11+, đang dùng {sys.version.split()[0]}"); ok = False
else:
    print(f"  ✓ Python {sys.version.split()[0]}")
try:
    from vlab import provider, gateway  # noqa: F401
    print("  ✓ import vlab")
except Exception as e:  # pragma: no cover
    print(f"  ✗ import vlab lỗi: {e}"); ok = False
try:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); s.close()
    print("  ✓ mở được cổng localhost")
except OSError as e:
    print(f"  ✗ không mở được cổng localhost: {e}"); ok = False
print("\nSẵn sàng." if ok else "\nChưa sẵn sàng, xem docs/TROUBLESHOOTING.md.")
sys.exit(0 if ok else 1)
