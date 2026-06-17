# -*- coding: utf-8 -*-
"""
مدیریت تعاملی داده‌های Postgres — دیدن / حذف / ویرایش
======================================================
اجرا:
    python manage_postgres.py
"""
import json
import psycopg2
from psycopg2.extras import Json

# ─────────────────────────────────────────── تنظیمات اتصال
DB_HOST = "localhost"
DB_PORT = 5432
DB_NAME = "ai_assistant"
DB_USER = "user"
DB_PASSWORD = "password"

TABLE_NAME = "product_tables"


def get_connection():
    return psycopg2.connect(
        host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
        user=DB_USER, password=DB_PASSWORD,
    )


def fetch_rows(cur, product=None, table=None):
    """خواندن ردیف‌ها، با فیلتر اختیاری روی محصول یا نام جدول."""
    query = f"SELECT id, product, table_name, row_index, row_data FROM {TABLE_NAME}"
    conditions, params = [], []
    if product:
        conditions.append("product = %s")
        params.append(product)
    if table:
        conditions.append("table_name = %s")
        params.append(table)
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    query += " ORDER BY product, table_name, row_index"
    cur.execute(query, params)
    return cur.fetchall()


def show_rows(rows):
    """نمایش مرتب ردیف‌ها با شماره."""
    if not rows:
        print("  (هیچ ردیفی پیدا نشد)")
        return
    print("\n" + "-" * 75)
    print(f"{'#':<4} {'id':<6} {'table':<28} {'row_data'}")
    print("-" * 75)
    for display_num, (row_id, product, table_name, row_index, row_data) in enumerate(rows, start=1):
        data_str = json.dumps(row_data, ensure_ascii=False)
        if len(data_str) > 40:
            data_str = data_str[:37] + "..."
        print(f"{display_num:<4} {row_id:<6} {table_name:<28} {data_str}")
    print("-" * 75)
    print(f"تعداد کل: {len(rows)} ردیف")


def delete_row(conn, row_id):
    with conn:
        with conn.cursor() as cur:
            cur.execute(f"DELETE FROM {TABLE_NAME} WHERE id = %s;", (row_id,))
    print(f"✓ ردیف با id={row_id} حذف شد.")


def edit_row(conn, row_id):
    """ویرایش یک فیلد داخل row_data."""
    with conn.cursor() as cur:
        cur.execute(f"SELECT row_data FROM {TABLE_NAME} WHERE id = %s;", (row_id,))
        result = cur.fetchone()
    if not result:
        print(f"✗ ردیفی با id={row_id} پیدا نشد.")
        return

    row_data = result[0]
    keys = list(row_data.keys())

    print(f"\nفیلدهای ردیف id={row_id}:")
    for i, k in enumerate(keys, start=1):
        print(f"  {i}) {k} = {row_data[k]}")

    choice = input("شماره‌ی فیلدی که می‌خواهی عوض کنی (یا Enter برای انصراف): ").strip()
    if not choice.isdigit() or not (1 <= int(choice) <= len(keys)):
        print("انصراف.")
        return

    field = keys[int(choice) - 1]
    new_value = input(f"مقدار جدید برای '{field}': ")
    row_data[field] = new_value

    with conn:
        with conn.cursor() as cur:
            cur.execute(
                f"UPDATE {TABLE_NAME} SET row_data = %s WHERE id = %s;",
                (Json(row_data), row_id),
            )
    print(f"✓ ردیف id={row_id} به‌روزرسانی شد.")


def main():
    conn = get_connection()
    print("=" * 75)
    print("مدیریت داده‌های Postgres")
    print("=" * 75)

    while True:
        with conn.cursor() as cur:
            rows = fetch_rows(cur)
        show_rows(rows)

        print("\nدستورها:")
        print("  d <شماره>  → حذف ردیف   (مثلاً: d 3)")
        print("  e <شماره>  → ویرایش ردیف (مثلاً: e 3)")
        print("  r          → تازه‌سازی لیست")
        print("  q          → خروج")

        cmd = input("\nدستور: ").strip().lower()

        if cmd == "q":
            print("خداحافظ.")
            break
        elif cmd == "r":
            continue
        elif cmd.startswith("d ") or cmd.startswith("e "):
            parts = cmd.split()
            if len(parts) != 2 or not parts[1].isdigit():
                print("✗ فرمت اشتباه. مثال: d 3")
                continue
            display_num = int(parts[1])
            if not (1 <= display_num <= len(rows)):
                print(f"✗ شماره باید بین 1 و {len(rows)} باشد.")
                continue
            row_id = rows[display_num - 1][0]   # ستون id واقعی

            if cmd.startswith("d "):
                confirm = input(f"مطمئنی ردیف #{display_num} (id={row_id}) حذف شود؟ (y/n): ").strip().lower()
                if confirm == "y":
                    delete_row(conn, row_id)
                else:
                    print("لغو شد.")
            else:
                edit_row(conn, row_id)
        else:
            print("✗ دستور ناشناخته.")

    conn.close()


if __name__ == "__main__":
    main()