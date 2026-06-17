# -*- coding: utf-8 -*-
"""
LLM Pipeline — ارسال merged.json هر محصول به LLM و دریافت خروجی ساختارمند
===========================================================================
اجرا:
    python llm_pipeline.py

جریان کار:
  1) همه‌ی merged.json های داخل output/ خوانده می‌شوند
  2) هر کدام با prompt تعریف‌شده به LLM ارسال می‌شوند
  3) خروجی LLM به 4 فایل JSON جدا تبدیل می‌شود:
       qdrant_data.json    ← متن‌ها و vector embedding candidates
       postgres_data.json  ← داده‌های جدولی و عددی
       neo4j_data.json     ← روابط و گراف‌ها
       minio_data.json     ← داده‌های تصویری
  4) فایل‌ها در output/<product>/llm_output/ ذخیره می‌شوند
"""

import hashlib
import json
import logging
import sys
from pathlib import Path
from datetime import datetime

from openai import OpenAI

# ─────────────────────────────────────────── تنظیمات
BASE_DIR        = Path(__file__).resolve().parent
OUTPUT_DIR      = BASE_DIR / "output"
LLM_OUTPUT_DIR  = "llm_output"   # زیرپوشه درون هر پوشه‌ی محصول

# فایل ردیابی fingerprint محصولاتی که قبلاً به LLM فرستاده شده‌اند.
# اگر merged.json یک محصول تغییر نکرده باشد، دوباره به LLM فرستاده نمی‌شود.
LLM_PROCESSED_FILE = BASE_DIR / "llm_processed.json"

GAPGPT_API_KEY  = "sk-6yq55rbHTg0Ga0myukJBfMzCQsETzMCrUXqlM8JfbDxh2Fck"   # ← کلید API خود را اینجا بگذارید
GAPGPT_BASE_URL = "https://api.gapgpt.app/v1"
MODEL_NAME      = "gpt-4o"

# حداکثر توکن پاسخ LLM
MAX_TOKENS = 8000

# اگر True باشد، حتی محصولات بدون تغییر هم دوباره به LLM فرستاده می‌شوند.
FORCE_REPROCESS = False

# ─────────────────────────────────────────── لاگ
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("llm_pipeline")


# ─────────────────────────────────────────── System Prompt
# این prompt به LLM می‌گوید داده‌ها را چطور دسته‌بندی کند.
# می‌توانی این متن را کاملاً جایگزین prompt دلخواه خودت کنی.
SYSTEM_PROMPT = """
You are a data classification expert. Your job is to analyze product data extracted from documents 
and organize it into 4 structured JSON outputs for different databases.

You will receive a JSON object containing extracted data from product documents (texts, OCR results, tables).

You MUST respond with ONLY a valid JSON object (no explanation, no markdown, no extra text) 
in EXACTLY this structure:

{
  "qdrant_data": {
    "description": "Text chunks suitable for vector embedding and semantic search",
    "chunks": [
      {
        "id": "unique_id",
        "text": "text content to be embedded",
        "metadata": {
          "source": "source file/page",
          "type": "text|ocr_text",
          "product": "product name"
        }
      }
    ]
  },
  "postgres_data": {
    "description": "Structured tabular and numerical data",
    "tables": [
      {
        "table_name": "descriptive_name",
        "source": "source file/sheet",
        "columns": ["col1", "col2"],
        "rows": [
          ["val1", "val2"]
        ]
      }
    ]
  },
  "neo4j_data": {
    "description": "Graph relationships between entities",
    "nodes": [
      {
        "id": "unique_id",
        "label": "Product|Feature|Specification|Component",
        "properties": {"name": "...", "value": "..."}
      }
    ],
    "relationships": [
      {
        "from_id": "node_id_1",
        "to_id": "node_id_2",
        "type": "HAS_FEATURE|HAS_SPEC|PART_OF|RELATED_TO",
        "properties": {}
      }
    ]
  },
  "minio_data": {
    "description": "Image references and visual content metadata",
    "images": [
      {
        "id": "unique_id",
        "source": "source file/page",
        "ocr_text": "text extracted from image if any",
        "metadata": {
          "product": "product name",
          "page": "page number if applicable"
        }
      }
    ]
  }
}

Rules:
- All text chunks in qdrant_data should be meaningful paragraphs or sentences, not single words
- All numerical/tabular data goes to postgres_data
- Extract entity relationships for neo4j (product → features, specifications, components)
- Image sources from OCR go to minio_data
- Keep original language of the data (Persian or English as found)
- Use snake_case for all keys
- Never include null values; use empty string "" or empty array [] instead
"""


# ─────────────────────────────────────────── User Prompt
# این بخش را می‌توانی با prompt دلخواه خودت جایگزین کنی.
# {product_name} و {json_data} به‌صورت خودکار جایگزین می‌شوند.
USER_PROMPT_TEMPLATE = """
Analyze the following extracted data for product "{product_name}" and classify it into the 4 database outputs as instructed.

Product data:
{json_data}

Remember: respond ONLY with the JSON object, nothing else.
"""


# ─────────────────────────────────────────── ردیابی (Tracker)

def hash_merged(merged_path: Path) -> str:
    """MD5 محتوای merged.json — اثر انگشت برای تشخیص تغییر."""
    md5 = hashlib.md5()
    with open(merged_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            md5.update(chunk)
    return md5.hexdigest()


def load_llm_processed() -> dict:
    """
    بارگذاری وضعیت محصولاتی که قبلاً پردازش شده‌اند.
    ساختار: { "product_name": "md5_hash_of_merged.json", ... }
    """
    if not LLM_PROCESSED_FILE.exists():
        return {}
    try:
        with open(LLM_PROCESSED_FILE, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception as exc:
        logger.warning("Could not read '%s' (%s) -> starting fresh", LLM_PROCESSED_FILE, exc)
        return {}


def save_llm_processed(processed: dict) -> None:
    """ذخیره‌ی وضعیت ردیابی."""
    with open(LLM_PROCESSED_FILE, "w", encoding="utf-8") as fh:
        json.dump(processed, fh, ensure_ascii=False, indent=2)


def needs_processing(product_name: str, merged_path: Path,
                     processed: dict) -> tuple[bool, str]:
    """
    آیا این محصول باید (دوباره) به LLM فرستاده شود؟
    خروجی: (نیاز دارد یا نه، fingerprint فعلی)
    """
    current_hash = hash_merged(merged_path)

    if FORCE_REPROCESS:
        return True, current_hash

    previous_hash = processed.get(product_name)
    if previous_hash == current_hash:
        # همچنین مطمئن می‌شویم خروجی‌های قبلی هنوز روی دیسک هستند
        output_dir = OUTPUT_DIR / product_name / LLM_OUTPUT_DIR
        expected = ["qdrant_data.json", "postgres_data.json",
                    "neo4j_data.json", "minio_data.json"]
        if all((output_dir / f).exists() for f in expected):
            return False, current_hash
        # اگر فایلی پاک شده، دوباره پردازش می‌کنیم
        logger.info("Output files missing for '%s' -> reprocessing", product_name)
    return True, current_hash


# ─────────────────────────────────────────── توابع اصلی

def load_merged_json(product_dir: Path) -> dict | None:
    """بارگذاری merged.json یک محصول."""
    merged_path = product_dir / "merged.json"
    if not merged_path.exists():
        logger.warning("merged.json not found in '%s'", product_dir)
        return None
    try:
        with open(merged_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as exc:
        logger.error("Could not read '%s': %s", merged_path, exc)
        return None


def call_llm(client: OpenAI, product_name: str, merged_data: dict) -> dict | None:
    """ارسال داده به LLM و دریافت خروجی JSON."""
    json_data = json.dumps(merged_data, ensure_ascii=False, indent=2)

    user_message = USER_PROMPT_TEMPLATE.format(
        product_name=product_name,
        json_data=json_data,
    )

    logger.info("Sending '%s' to LLM (%d chars)...", product_name, len(json_data))

    try:
        response = client.chat.completions.create(
            model=MODEL_NAME,
            max_tokens=MAX_TOKENS,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user",   "content": user_message},
            ],
            temperature=0.1,   # دقت بالا، خلاقیت کم
        )
    except Exception as exc:
        logger.error("LLM API call failed for '%s': %s", product_name, exc)
        return None

    raw_text = response.choices[0].message.content.strip()

    # حذف backtick های markdown اگر LLM آنها را اضافه کرده باشد
    if raw_text.startswith("```"):
        lines = raw_text.splitlines()
        raw_text = "\n".join(
            line for line in lines
            if not line.strip().startswith("```")
        ).strip()

    try:
        result = json.loads(raw_text)
        logger.info("LLM response parsed successfully for '%s'", product_name)
        return result
    except json.JSONDecodeError as exc:
        logger.error("LLM response is not valid JSON for '%s': %s", product_name, exc)
        # ذخیره‌ی پاسخ خام برای بررسی
        raw_path = OUTPUT_DIR / product_name / LLM_OUTPUT_DIR / "raw_response.txt"
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path.write_text(raw_text, encoding="utf-8")
        logger.info("Raw LLM response saved to '%s'", raw_path)
        return None


def save_db_outputs(product_name: str, llm_output: dict) -> None:
    """ذخیره‌ی 4 فایل JSON جدا برای هر دیتابیس."""
    output_dir = OUTPUT_DIR / product_name / LLM_OUTPUT_DIR
    output_dir.mkdir(parents=True, exist_ok=True)

    db_keys = {
        "qdrant_data":   "qdrant_data.json",
        "postgres_data": "postgres_data.json",
        "neo4j_data":    "neo4j_data.json",
        "minio_data":    "minio_data.json",
    }

    for key, filename in db_keys.items():
        data = llm_output.get(key, {})
        if not data:
            logger.warning("'%s' key missing in LLM output for product '%s'", key, product_name)
            continue

        # اضافه کردن metadata
        envelope = {
            "product": product_name,
            "database": key.replace("_data", ""),
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "data": data,
        }

        dest = output_dir / filename
        with open(dest, "w", encoding="utf-8") as f:
            json.dump(envelope, f, ensure_ascii=False, indent=2)
        logger.info("Saved: %s", dest)


def process_product(client: OpenAI, product_dir: Path) -> bool:
    """پردازش کامل یک محصول: خواندن → LLM → ذخیره."""
    product_name = product_dir.name

    merged_data = load_merged_json(product_dir)
    if merged_data is None:
        return False

    llm_output = call_llm(client, product_name, merged_data)
    if llm_output is None:
        return False

    save_db_outputs(product_name, llm_output)
    return True


def main() -> None:
    if GAPGPT_API_KEY == "YOUR_GAPGPT_API_KEY":
        logger.error("Please set your GAPGPT_API_KEY in llm_pipeline.py")
        sys.exit(1)

    if not OUTPUT_DIR.exists():
        logger.error("Output directory not found: %s", OUTPUT_DIR)
        sys.exit(1)

    # پیدا کردن همه‌ی پوشه‌های محصول داخل output/
    product_dirs = sorted(
        d for d in OUTPUT_DIR.iterdir()
        if d.is_dir() and (d / "merged.json").exists()
    )

    if not product_dirs:
        logger.warning("No product folders with merged.json found in '%s'", OUTPUT_DIR)
        sys.exit(0)

    logger.info("Found %d product(s): %s", len(product_dirs), [d.name for d in product_dirs])

    processed = load_llm_processed()
    client = OpenAI(base_url=GAPGPT_BASE_URL, api_key=GAPGPT_API_KEY)

    results = {}   # product_name -> "processed" | "skipped" | "failed"
    for product_dir in product_dirs:
        product_name = product_dir.name
        merged_path = product_dir / "merged.json"

        need, current_hash = needs_processing(product_name, merged_path, processed)
        if not need:
            logger.info("SKIP (unchanged) '%s'", product_name)
            results[product_name] = "skipped"
            continue

        logger.info("==== Processing product: %s ====", product_name)
        success = process_product(client, product_dir)

        if success:
            # فقط وقتی موفق شد، fingerprint ثبت می‌شود
            processed[product_name] = current_hash
            save_llm_processed(processed)
            results[product_name] = "processed"
        else:
            results[product_name] = "failed"

    # گزارش نهایی
    print()
    print("=" * 52)
    print("LLM PIPELINE REPORT")
    print("=" * 52)
    status_label = {
        "processed": "✓ PROCESSED",
        "skipped":   "– SKIPPED (unchanged)",
        "failed":    "✗ FAILED",
    }
    for product_name, status in results.items():
        print(f"{product_name:20s} {status_label[status]}")
        if status == "processed":
            output_path = OUTPUT_DIR / product_name / LLM_OUTPUT_DIR
            for f in sorted(output_path.glob("*.json")):
                size_kb = f.stat().st_size / 1024
                print(f"    └─ {f.name:30s} {size_kb:.1f} KB")
    print("=" * 52)
    n_proc = sum(1 for s in results.values() if s == "processed")
    n_skip = sum(1 for s in results.values() if s == "skipped")
    n_fail = sum(1 for s in results.values() if s == "failed")
    print(f"processed: {n_proc} | skipped: {n_skip} | failed: {n_fail}")


if __name__ == "__main__":
    main()