# -*- coding: utf-8 -*-
"""
Postgres Loader — بارگذاری جداول در PostgreSQL
================================================
فایل postgres_data.json هر محصول را می‌خواند و ردیف‌های هر جدول را
در یک جدول انعطاف‌پذیر ذخیره می‌کند.

اجرا:
    python load_postgres.py
"""
import json
import sys
from pathlib import Path

import psycopg2
from psycopg2.extras import Json, execute_values

# ─────────────────────────────────────────── تنظیمات اتصال (از docker-compose)
DB_HOST = "localhost"
DB_PORT = 5432
DB_NAME = "ai_assistant"
DB_USER = "user"
DB_PASSWORD = "password"

# ─────────────────────────────────────────── مسیرها
BASE_DIR   = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"

# نام جدول مقصد در Postgres
TABLE_NAME = "product_tables"


def get_connection():
    return psycopg2.connect(
        host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
        user=DB_USER, password=DB_PASSWORD,
    )


def ensure_table(cur) -> None:
    """
    یک جدول انعطاف‌پذیر می‌سازد که ردیف‌های هر جدولِ هر محصول را نگه می‌دارد.
    هر ردیف از فایل JSON = یک سطر در اینجا، با خودِ داده به‌صورت JSONB.
    """
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS {TABLE_NAME} (
            id           SERIAL PRIMARY KEY,
            product      TEXT NOT NULL,
            table_name   TEXT NOT NULL,
            source       TEXT,
            row_index    INTEGER,
            columns      JSONB,
            row_data     JSONB,
            UNIQUE (product, table_name, row_index)
        );
    """)
    print(f"  جدول '{TABLE_NAME}' آماده است")


def load_product_tables(cur, postgres_json_path: Path) -> int:
    """یک فایل postgres_data.json را می‌خواند و ردیف‌هایش را insert می‌کند."""
    with open(postgres_json_path, "r", encoding="utf-8") as f:
        payload = json.load(f)

    product = payload.get("product", "unknown")
    tables = payload.get("data", {}).get("tables", [])
    if not tables:
        print(f"  [{product}] هیچ جدولی پیدا نشد")
        return 0

    rows_to_insert = []
    for table in tables:
        table_name = table.get("table_name", "unnamed")
        source     = table.get("source", "")
        columns    = table.get("columns", [])
        rows       = table.get("rows", [])

        for row_index, row in enumerate(rows):
            # هر ردیف را به‌صورت {نام ستون: مقدار} نگه می‌داریم
            row_dict = {}
            for col_index, value in enumerate(row):
                col_name = columns[col_index] if col_index < len(columns) else f"col_{col_index+1}"
                row_dict[col_name] = value

            rows_to_insert.append((
                product,
                table_name,
                source,
                row_index,
                Json(columns),
                Json(row_dict),
            ))

    # insert گروهی؛ اگر ردیف تکراری بود (همان product/table/row_index) به‌روزرسانی می‌شود
    execute_values(cur, f"""
        INSERT INTO {TABLE_NAME}
            (product, table_name, source, row_index, columns, row_data)
        VALUES %s
        ON CONFLICT (product, table_name, row_index)
        DO UPDATE SET
            source   = EXCLUDED.source,
            columns  = EXCLUDED.columns,
            row_data = EXCLUDED.row_data;
    """, rows_to_insert)

    print(f"  [{product}] {len(rows_to_insert)} ردیف از {len(tables)} جدول ذخیره شد ✓")
    return len(rows_to_insert)


def main() -> None:
    if not OUTPUT_DIR.exists():
        print(f"✗ پوشه‌ی output پیدا نشد: {OUTPUT_DIR}")
        sys.exit(1)

    postgres_files = sorted(OUTPUT_DIR.glob("*/llm_output/postgres_data.json"))
    if not postgres_files:
        print(f"✗ هیچ postgres_data.json ای در {OUTPUT_DIR} پیدا نشد")
        sys.exit(0)

    print("=" * 55)
    print("POSTGRES LOADER")
    print("=" * 55)

    try:
        conn = get_connection()
    except Exception as exc:
        print(f"✗ اتصال به Postgres ناموفق بود: {exc}")
        print("  مطمئن شو کانتینر postgres در Docker بالا است.")
        sys.exit(1)

    total = 0
    try:
        with conn:
            with conn.cursor() as cur:
                ensure_table(cur)
                for pf in postgres_files:
                    total += load_product_tables(cur, pf)
    finally:
        conn.close()

    print("=" * 55)
    print(f"تمام شد. مجموع {total} ردیف در جدول '{TABLE_NAME}' ذخیره شد.")
    print("=" * 55)


if __name__ == "__main__":
    main()