# -*- coding: utf-8 -*-
"""
Load All — اجرای همه‌ی لودرهای دیتابیس پشت سر هم
=================================================
هر لودر را به‌صورت یک فرایند جدا اجرا می‌کند. اگر یکی خطا داد،
رد می‌شود و بقیه ادامه پیدا می‌کنند؛ در پایان گزارش کامل چاپ می‌شود.

اجرا:
    python load_all.py
"""
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

# لیست لودرها به‌ترتیب اجرا.
# برای اضافه کردن MinIO بعداً، فقط یک سطر به این لیست اضافه کن:
#   ("MinIO", "load_minio.py"),
LOADERS = [
    ("Qdrant",   "load_qdrant.py"),
    ("Postgres", "load_postgres.py"),
    ("Neo4j",    "load_neo4j.py"),
]


def run_loader(name: str, script: str) -> bool:
    """یک لودر را اجرا می‌کند. خروجی: موفق بود یا نه."""
    script_path = BASE_DIR / script
    if not script_path.exists():
        print(f"✗ فایل '{script}' پیدا نشد -> رد شد")
        return False

    print("\n" + "#" * 60)
    print(f"#  اجرای لودر: {name}  ({script})")
    print("#" * 60)

    # همان پایتونی که این فایل را اجرا می‌کند، لودر را هم اجرا می‌کند
    result = subprocess.run([sys.executable, str(script_path)])

    if result.returncode == 0:
        print(f"\n✓ لودر {name} با موفقیت تمام شد")
        return True
    else:
        print(f"\n✗ لودر {name} با خطا تمام شد (کد خروج {result.returncode}) -> ادامه می‌دهیم")
        return False


def main() -> None:
    print("=" * 60)
    print("LOAD ALL — اجرای همه‌ی لودرهای دیتابیس")
    print("=" * 60)

    results = {}
    for name, script in LOADERS:
        results[name] = run_loader(name, script)

    # ─────────────────────────── گزارش نهایی
    print("\n" + "=" * 60)
    print("گزارش نهایی")
    print("=" * 60)
    for name, ok in results.items():
        status = "✓ موفق" if ok else "✗ ناموفق"
        print(f"  {name:12s} {status}")
    print("=" * 60)

    n_ok   = sum(1 for ok in results.values() if ok)
    n_fail = sum(1 for ok in results.values() if not ok)
    print(f"موفق: {n_ok} | ناموفق: {n_fail}")
    print("=" * 60)


if __name__ == "__main__":
    main()