# -*- coding: utf-8 -*-
"""
تنظیمات کلی سیستم اتوماسیون استخراج داده برای LLM
====================================================
تمام مسیرها و پارامترهای قابل تغییر در این فایل قرار دارند.
"""
from pathlib import Path

# مسیر پایه = پوشه‌ای که فایل‌های کد در آن قرار دارند
BASE_DIR = Path(__file__).resolve().parent

# پوشه‌ی ورودی؛ هر دو نام «raw_data» و «raw data» به‌صورت خودکار شناسایی می‌شوند
RAW_DATA_DIR_CANDIDATES = ["raw_data", "raw data"]

# پوشه‌ی خروجی (همان ساختار raw data + فایل‌های json + merged.json در هر محصول)
OUTPUT_DIR = BASE_DIR / "output"

# پوشه‌ی ai_pipeline برای ثبت آیدی عکس‌هایی که متنی در آن‌ها تشخیص داده نشد
AI_PIPELINE_DIR = BASE_DIR / "ai_pipeline"
NO_TEXT_IMAGES_FILE = AI_PIPELINE_DIR / "no_text_images.txt"

# فایل ثبت آیدی فایل‌های پردازش‌شده (برای جلوگیری از پردازش تکراری)
PROCESSED_IDS_FILE = BASE_DIR / "processed_ids.txt"

# نام فایل ادغام‌شده‌ی هر محصول
MERGED_FILE_NAME = "merged.json"

# ------------------------------------------------------------------ OCR
# زبان‌های OCR؛ اگر بسته‌ی زبان فارسی Tesseract نصب نباشد به‌صورت خودکار به eng برمی‌گردد
OCR_LANGUAGES = "fas+eng"

# اگر Tesseract در PATH نیست، مسیر کامل آن را اینجا بدهید؛ مثال ویندوز:
# TESSERACT_CMD = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
TESSERACT_CMD = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

# حداقل طول متن OCR‌شده برای اینکه «متن تشخیص داده شد» محسوب شود
MIN_OCR_TEXT_LEN = 3

# کیفیت رندر صفحه برای OCR کامل صفحات اسکن‌شده‌ی PDF
PDF_FULLPAGE_OCR_DPI = 200

# ------------------------------------------------------------------ توکن
# انکودینگ tiktoken برای شمارش توکن فایل‌های merged
TOKEN_ENCODING = "cl100k_base"

# ------------------------------------------------------------------ پسوندها
PDF_EXTENSIONS = {".pdf"}
WORD_EXTENSIONS = {".docx"}
EXCEL_EXTENSIONS = {".xlsx", ".xlsm"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}
