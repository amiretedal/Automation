# -*- coding: utf-8 -*-
"""
ردیابی فایل‌های پردازش‌شده + ثبت عکس‌های بدون متن
====================================================
- آیدی هر فایل = مسیر نسبی آن نسبت به پوشه‌ی raw data
- اثر انگشت (fingerprint) = آیدی + هش MD5 محتوای فایل
  بنابراین اگر محتوای فایل تغییر کند، دوباره پردازش می‌شود؛
  در غیر این صورت در اجراهای بعدی رد (skip) می‌شود.
- عکس‌هایی که OCR آن‌ها متنی پیدا نکرد، آیدی‌شان در
  ai_pipeline/no_text_images.txt ثبت می‌شود.
"""
import hashlib
from datetime import datetime
from pathlib import Path

import config


def make_file_id(path: Path, raw_root: Path) -> str:
    """آیدی یکتا و خوانا: مسیر نسبی فایل داخل raw data."""
    return path.relative_to(raw_root).as_posix()


def make_fingerprint(path: Path, raw_root: Path) -> str:
    """آیدی + MD5 محتوا؛ این مقدار در processed_ids.txt ذخیره می‌شود."""
    md5 = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            md5.update(chunk)
    return f"{make_file_id(path, raw_root)}|{md5.hexdigest()}"


def load_processed_ids() -> set:
    if not config.PROCESSED_IDS_FILE.exists():
        return set()
    with open(config.PROCESSED_IDS_FILE, "r", encoding="utf-8") as fh:
        return {line.strip() for line in fh if line.strip()}


def mark_processed(fingerprint: str) -> None:
    config.PROCESSED_IDS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(config.PROCESSED_IDS_FILE, "a", encoding="utf-8") as fh:
        fh.write(fingerprint + "\n")


def register_no_text_image(image_id: str) -> None:
    """ثبت آیدی عکسی که هیچ متنی در آن تشخیص داده نشد."""
    config.AI_PIPELINE_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().isoformat(timespec="seconds")
    with open(config.NO_TEXT_IMAGES_FILE, "a", encoding="utf-8") as fh:
        fh.write(f"{image_id}\t{timestamp}\n")
