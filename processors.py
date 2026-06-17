# -*- coding: utf-8 -*-
"""
پردازشگرهای چهار نوع فایل: PDF / Word / Excel / Image
========================================================
هر پردازشگر یک dict با ساختار زیر برمی‌گرداند که در main.py
داخل پاکت (envelope) نهایی JSON قرار می‌گیرد:

{
    "texts":     [ {type, source, content}, ... ],   # متن‌های مستقیم
    "ocr_texts": [ {type, source, content}, ... ],   # متن‌های حاصل از OCR
    "tables":    [ {type, source, structure, ...}, ... ]
}
"""
import logging

import fitz  # PyMuPDF
import pdfplumber
from docx import Document
from openpyxl import load_workbook

import config
import ocr
import tables
import tracker

logger = logging.getLogger(__name__)


def _empty_content() -> dict:
    return {"texts": [], "ocr_texts": [], "tables": []}


# ====================================================================== PDF
def process_pdf(path, file_id):
    """
    مسیر PDF طبق شرح اتوماسیون:
      الف) استخراج متن صفحات
      ب)  OCR تصاویر داخل PDF (+ OCR کامل صفحات اسکن‌شده‌ی بدون لایه‌ی متنی)
      ج)  استخراج جداول و تبدیل به ساختار قابل فهم برای LLM
    """
    content = _empty_content()

    # --- الف و ب) متن صفحات + OCR تصاویر (PyMuPDF)
    with fitz.open(path) as doc:
        for page_number, page in enumerate(doc, start=1):
            page_text = page.get_text("text").strip()
            if page_text:
                content["texts"].append({
                    "type": "text",
                    "source": f"page_{page_number}",
                    "content": page_text,
                })

            images = page.get_images(full=True)
            for image_number, image_info in enumerate(images, start=1):
                xref = image_info[0]
                try:
                    extracted = doc.extract_image(xref)
                except Exception as exc:
                    logger.warning(
                        "Could not extract image %s on page %s of '%s': %s",
                        image_number, page_number, path.name, exc,
                    )
                    continue
                text = ocr.ocr_image_bytes(extracted["image"])
                if ocr.has_meaningful_text(text):
                    content["ocr_texts"].append({
                        "type": "ocr_text",
                        "source": f"page_{page_number}_image_{image_number}",
                        "content": text,
                    })

            # صفحه‌ی اسکن‌شده بدون لایه‌ی متنی و بدون تصویر embedded
            # -> رندر کل صفحه و OCR
            if not page_text and not images:
                try:
                    pixmap = page.get_pixmap(dpi=config.PDF_FULLPAGE_OCR_DPI)
                    text = ocr.ocr_image_bytes(pixmap.tobytes("png"))
                except Exception as exc:
                    logger.warning(
                        "Full-page OCR failed on page %s of '%s': %s",
                        page_number, path.name, exc,
                    )
                    text = ""
                if ocr.has_meaningful_text(text):
                    content["ocr_texts"].append({
                        "type": "ocr_text",
                        "source": f"page_{page_number}_full_page",
                        "content": text,
                    })

    # --- ج) جداول (pdfplumber)
    try:
        with pdfplumber.open(path) as pdf:
            for page_number, page in enumerate(pdf.pages, start=1):
                raw_tables = page.extract_tables() or []
                if not raw_tables:
                    # برخی جدول‌ها خط‌کشی ندارند (مثلاً بخش‌های مشخصات فنی
                    # به‌صورت برچسب/مقدار) و extract_tables چیزی پیدا
                    # نمی‌کند؛ در این حالت از روی موقعیتِ کلمات تشخیص می‌دهیم.
                    words = page.extract_words(use_text_flow=False, keep_blank_chars=False)
                    raw_tables = tables.detect_tables_by_word_positions(words)

                for table_number, raw_table in enumerate(raw_tables, start=1):
                    table_json = tables.table_to_llm_json(raw_table)
                    if table_json:
                        content["tables"].append({
                            "type": "table",
                            "source": f"page_{page_number}_table_{table_number}",
                            **table_json,
                        })
    except Exception as exc:
        logger.warning("Table extraction failed for '%s': %s", path.name, exc)

    return content


# ====================================================================== Word
def process_word(path, file_id):
    """
    مسیر Word طبق شرح اتوماسیون:
      ۱) استخراج متن سند
      ۲) استخراج جداول
      ۳) OCR تصاویر داخل سند؛ اگر متنی تشخیص داده شد ذخیره می‌شود،
         اگر نشد «اتفاقی نمی‌افتد».
    """
    content = _empty_content()
    document = Document(str(path))

    paragraphs = [p.text.strip() for p in document.paragraphs if p.text.strip()]
    if paragraphs:
        content["texts"].append({
            "type": "text",
            "source": "document_body",
            "content": "\n".join(paragraphs),
        })

    for table_number, table in enumerate(document.tables, start=1):
        raw_table = [[cell.text for cell in row.cells] for row in table.rows]
        table_json = tables.table_to_llm_json(raw_table)
        if table_json:
            content["tables"].append({
                "type": "table",
                "source": f"table_{table_number}",
                **table_json,
            })

    image_number = 0
    for rel in document.part.rels.values():
        if "image" not in rel.reltype:
            continue
        image_number += 1
        try:
            blob = rel.target_part.blob
        except Exception as exc:
            logger.warning(
                "Could not read image %s in '%s': %s", image_number, path.name, exc
            )
            continue
        text = ocr.ocr_image_bytes(blob)
        if ocr.has_meaningful_text(text):
            content["ocr_texts"].append({
                "type": "ocr_text",
                "source": f"image_{image_number}",
                "content": text,
            })
        # اگر متنی تشخیص داده نشود، طبق شرح: اتفاقی نمی‌افتد.

    return content


# ====================================================================== Excel
def process_excel(path, file_id):
    """
    مسیر Excel طبق شرح اتوماسیون:
    هر شیت به‌عنوان یک جدول خوانده می‌شود و با همان طبقه‌بندی سه‌گانه‌ی
    جداول (header_row / header_column / key_value) ذخیره می‌شود.
    """
    content = _empty_content()
    workbook = load_workbook(filename=str(path), data_only=True, read_only=True)
    try:
        for sheet in workbook.worksheets:
            raw_rows = [list(row) for row in sheet.iter_rows(values_only=True)]
            table_json = tables.table_to_llm_json(raw_rows)
            if table_json:
                content["tables"].append({
                    "type": "table",
                    "source": f"sheet_{sheet.title}",
                    **table_json,
                })
    finally:
        workbook.close()
    return content


# ====================================================================== Image
def process_image(path, file_id):
    """
    مسیر Image طبق شرح اتوماسیون:
      ۱) OCR عکس
      ۲) اگر متن/جدولی تشخیص داده شد -> ذخیره در JSON
      ۳) اگر تشخیص داده نشد -> ثبت آیدی عکس در ai_pipeline/no_text_images.txt
    """
    if not ocr.tesseract_available():
        # بدون OCR نمی‌توان عکس را پردازش کرد؛ خطا می‌دهیم تا فایل
        # «پردازش‌شده» علامت نخورد و در اجرای بعدی دوباره امتحان شود.
        raise RuntimeError(
            "Tesseract OCR is not available; image files cannot be processed."
        )

    content = _empty_content()
    text = ocr.ocr_image_file(path)

    if ocr.has_meaningful_text(text):
        content["text_detected"] = True
        content["ocr_texts"].append({
            "type": "ocr_text",
            "source": "image",
            "content": text,
        })

        for table_number, raw_table in enumerate(ocr.detect_tables_in_file(path), start=1):
            table_json = tables.table_to_llm_json(raw_table)
            if table_json:
                content["tables"].append({
                    "type": "table",
                    "source": f"image_table_{table_number}",
                    **table_json,
                })
    else:
        content["text_detected"] = False
        tracker.register_no_text_image(file_id)
        logger.info(
            "No text detected in image '%s' -> id saved to %s",
            file_id, config.NO_TEXT_IMAGES_FILE.name,
        )

    return content
