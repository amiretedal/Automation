# -*- coding: utf-8 -*-
"""
سیستم اتوماسیون استخراج داده از فایل‌ها و تولید JSON قابل فهم برای LLM
========================================================================
اجرا:
    python main.py

جریان کار:
  1) پوشه‌ی raw data (یا raw_data) خوانده می‌شود؛ هر زیرپوشه = یک محصول.
  2) فایل‌های هر محصول کاملاً جدا از محصولات دیگر پردازش می‌شوند
     (PDF / Word / Excel / Image) و JSON هر فایل در
     output/<نام محصول>/ با همان ساختار پوشه‌ای ذخیره می‌شود.
  3) فایل‌هایی که قبلاً پردازش شده‌اند (ثبت‌شده در processed_ids.txt) رد می‌شوند.
  4) در پایان، همه‌ی JSONهای هر محصول در merged.json همان محصول ادغام می‌شوند.
  5) تعداد توکن merged.json هر محصول در ترمینال چاپ می‌شود:
         product A = 2300 tokens
"""
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

import config
import processors
import tokens
import tracker

logger = logging.getLogger("automation")

# نگاشت پسوند -> (نوع فایل، تابع پردازشگر)
FILE_TYPE_ROUTES = [
    (config.PDF_EXTENSIONS, "pdf", processors.process_pdf),
    (config.WORD_EXTENSIONS, "word", processors.process_word),
    (config.EXCEL_EXTENSIONS, "excel", processors.process_excel),
    (config.IMAGE_EXTENSIONS, "image", processors.process_image),
]

UNSUPPORTED_HINTS = {
    ".doc": "legacy .doc is not supported -> convert it to .docx first",
    ".xls": "legacy .xls is not supported -> convert it to .xlsx first",
}


def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(message)s",
        datefmt="%H:%M:%S",
    )


def find_raw_data_dir() -> Path:
    """پیدا کردن پوشه‌ی ورودی؛ هر دو نام raw_data و raw data پشتیبانی می‌شود."""
    for name in config.RAW_DATA_DIR_CANDIDATES:
        candidate = config.BASE_DIR / name
        if candidate.is_dir():
            return candidate
    default = config.BASE_DIR / config.RAW_DATA_DIR_CANDIDATES[0]
    default.mkdir(parents=True, exist_ok=True)
    logger.warning("Raw data folder not found -> created empty folder: %s", default)
    return default


def resolve_route(extension: str):
    for extensions, file_type, handler in FILE_TYPE_ROUTES:
        if extension in extensions:
            return file_type, handler
    return None, None


def save_json(data: dict, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with open(destination, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)


def process_single_file(path: Path, raw_root: Path, product_name: str,
                        output_product_dir: Path) -> str:
    """پردازش یک فایل و ذخیره‌ی JSON آن؛ خروجی: 'processed' یا 'unsupported'."""
    file_id = tracker.make_file_id(path, raw_root)
    extension = path.suffix.lower()
    file_type, handler = resolve_route(extension)

    if handler is None:
        hint = UNSUPPORTED_HINTS.get(extension, f"extension '{extension}' is not supported")
        logger.warning("SKIP (unsupported) %s -> %s", file_id, hint)
        return "unsupported"

    content = handler(path, file_id)

    document = {
        "id": file_id,
        "file_name": path.name,
        "file_type": file_type,
        "product": product_name,
        "processed_at": datetime.now().isoformat(timespec="seconds"),
        "content": content,
    }

    # حفظ ساختار پوشه‌ای داخل محصول (اگر زیرپوشه داشته باشد)
    relative_inside_product = path.relative_to(raw_root / product_name)
    json_path = output_product_dir / relative_inside_product.parent / f"{path.name}.json"
    save_json(document, json_path)
    return "processed"


def merge_product(product_name: str, output_product_dir: Path) -> int:
    """
    ادغام همه‌ی JSONهای یک محصول در merged.json همان محصول.
    خروجی: تعداد توکن فایل merged.
    نکته: فایل‌های skip‌شده هم چون JSONشان از قبل وجود دارد در merge می‌آیند.
    """
    documents = []
    for json_file in sorted(output_product_dir.rglob("*.json")):
        if json_file.name == config.MERGED_FILE_NAME:
            continue
        try:
            with open(json_file, "r", encoding="utf-8") as fh:
                documents.append(json.load(fh))
        except Exception as exc:
            logger.error("Could not read '%s' during merge: %s", json_file, exc)

    documents.sort(key=lambda d: d.get("id", ""))

    merged = {
        "product": product_name,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "total_documents": len(documents),
        "documents": documents,
    }

    save_json(merged, output_product_dir / config.MERGED_FILE_NAME)

    merged_text = json.dumps(merged, ensure_ascii=False)
    return tokens.count_tokens(merged_text)


def process_product(product_dir: Path, raw_root: Path, processed_ids: set) -> dict:
    """پردازش کامل و مستقل یک محصول (بدون مخلوط شدن با محصولات دیگر)."""
    product_name = product_dir.name
    output_product_dir = config.OUTPUT_DIR / product_name
    output_product_dir.mkdir(parents=True, exist_ok=True)

    stats = {"processed": 0, "skipped": 0, "failed": 0, "unsupported": 0}

    files = sorted(p for p in product_dir.rglob("*") if p.is_file())
    logger.info("---- Product '%s' | %d file(s) ----", product_name, len(files))

    for path in files:
        file_id = tracker.make_file_id(path, raw_root)

        try:
            fingerprint = tracker.make_fingerprint(path, raw_root)
        except Exception as exc:
            logger.error("FAILED (fingerprint) %s: %s", file_id, exc)
            stats["failed"] += 1
            continue

        if fingerprint in processed_ids:
            logger.info("SKIP (already processed) %s", file_id)
            stats["skipped"] += 1
            continue

        try:
            result = process_single_file(path, raw_root, product_name, output_product_dir)
        except Exception as exc:
            logger.error("FAILED %s: %s", file_id, exc)
            stats["failed"] += 1
            continue

        if result == "unsupported":
            stats["unsupported"] += 1
            continue

        # فقط وقتی JSON با موفقیت ذخیره شد، آیدی در processed_ids ثبت می‌شود
        tracker.mark_processed(fingerprint)
        processed_ids.add(fingerprint)
        stats["processed"] += 1
        logger.info("OK %s", file_id)

    return stats


def main() -> None:
    setup_logging()

    raw_root = find_raw_data_dir()
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    config.AI_PIPELINE_DIR.mkdir(parents=True, exist_ok=True)

    product_dirs = sorted(d for d in raw_root.iterdir() if d.is_dir())
    if not product_dirs:
        logger.warning(
            "No product folders found inside '%s'. "
            "Put each product's files in its own subfolder.", raw_root,
        )
        sys.exit(0)

    loose_files = [f for f in raw_root.iterdir() if f.is_file()]
    if loose_files:
        logger.warning(
            "%d file(s) directly inside '%s' were ignored; "
            "files must be inside product folders.",
            len(loose_files), raw_root.name,
        )

    processed_ids = tracker.load_processed_ids()

    token_report: dict[str, int] = {}
    totals = {"processed": 0, "skipped": 0, "failed": 0, "unsupported": 0}

    # هر محصول کاملاً مستقل پردازش و merge می‌شود تا داده‌ها مخلوط نشوند
    for product_dir in product_dirs:
        stats = process_product(product_dir, raw_root, processed_ids)
        for key in totals:
            totals[key] += stats[key]
        token_report[product_dir.name] = merge_product(
            product_dir.name, config.OUTPUT_DIR / product_dir.name
        )

    # ------------------------------------------------ گزارش توکن در ترمینال
    print()
    print("=" * 52)
    print("TOKEN REPORT  (merged.json per product)")
    print("=" * 52)
    for product_name, token_count in token_report.items():
        print(f"{product_name} = {token_count} tokens")
    print("=" * 52)
    print(
        f"processed: {totals['processed']} | skipped: {totals['skipped']} | "
        f"failed: {totals['failed']} | unsupported: {totals['unsupported']}"
    )


if __name__ == "__main__":
    main()
