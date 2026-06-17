# -*- coding: utf-8 -*-
"""
لایه‌ی OCR بر پایه‌ی Tesseract (pytesseract)
=============================================
- زبان پیش‌فرض fas+eng است؛ اگر بسته‌ی زبانی نصب نباشد به‌صورت خودکار به eng برمی‌گردد.
- اگر خود Tesseract نصب نباشد، مراحل OCR با هشدار رد می‌شوند
  (به‌جز فایل‌های Image که بدون OCR قابل پردازش نیستند).
"""
import io
import logging
import statistics

import numpy as np
from PIL import Image
import pytesseract

import config
import tables

logger = logging.getLogger(__name__)

_tesseract_ok: bool | None = None
_resolved_lang: str | None = None


def tesseract_available() -> bool:
    """بررسی یک‌باره‌ی در دسترس بودن Tesseract."""
    global _tesseract_ok
    if _tesseract_ok is None:
        if config.TESSERACT_CMD:
            pytesseract.pytesseract.tesseract_cmd = config.TESSERACT_CMD
        try:
            pytesseract.get_tesseract_version()
            _tesseract_ok = True
        except Exception:
            _tesseract_ok = False
            logger.error(
                "Tesseract not found! OCR steps will be skipped. "
                "Install Tesseract OCR (with 'fas' language) or set "
                "TESSERACT_CMD in config.py"
            )
    return _tesseract_ok


def _resolve_language() -> str:
    """انتخاب زبان‌های واقعاً نصب‌شده از بین زبان‌های درخواستی."""
    global _resolved_lang
    if _resolved_lang is not None:
        return _resolved_lang

    requested = [l.strip() for l in config.OCR_LANGUAGES.split("+") if l.strip()]
    try:
        available = set(pytesseract.get_languages(config=""))
        usable = [l for l in requested if l in available]
        _resolved_lang = "+".join(usable) if usable else "eng"
        missing = [l for l in requested if l not in available]
        if missing:
            logger.warning(
                "Tesseract language(s) not installed: %s -> using '%s'",
                ",".join(missing), _resolved_lang,
            )
    except Exception as exc:
        logger.warning("Could not query Tesseract languages (%s) -> using 'eng'", exc)
        _resolved_lang = "eng"
    return _resolved_lang


# اگر OCR با تنظیماتِ پیش‌فرض (psm خودکار) متنِ کوتاه‌تر از این مقدار برگرداند،
# با --psm 6 (یک بلوکِ یکدست) هم تلاش می‌شود و نتیجه‌ی طولانی‌تر نگه داشته
# می‌شود؛ برخی عکس‌ها (مثلاً جدول‌های بدون کادرِ کامل) با psm خودکار تشخیص
# داده نمی‌شوند ولی با psm 6 کاملاً خوانده می‌شوند.
_PSM_RETRY_CONFIG = "--psm 6"
_PSM_RETRY_MIN_LEN = 60


def ocr_pil_image(image: Image.Image) -> str:
    """OCR روی یک تصویر PIL؛ در صورت خطا رشته‌ی خالی برمی‌گرداند."""
    if not tesseract_available():
        return ""
    try:
        # تبدیل به RGB همیشه انجام می‌شود، حتی اگر تصویر از قبل RGB باشد: این کار
        # ویژگیِ image.format را پاک می‌کند تا pytesseract به‌جای ذخیره‌ی دوباره با
        # فرمتِ اصلیِ فایل (مثلاً JPEG، که فشرده‌سازیِ افت‌دار را یک بار دیگر روی
        # تصویرِ از‌قبل‌فشرده اعمال می‌کند و کیفیت را برای OCR کاهش می‌دهد) آن را
        # به‌صورت PNG بدون افت ذخیره کند.
        image = image.convert("RGB")
        lang = _resolve_language()
        text = pytesseract.image_to_string(image, lang=lang).strip()
        if len(text) < _PSM_RETRY_MIN_LEN:
            retry = pytesseract.image_to_string(image, lang=lang, config=_PSM_RETRY_CONFIG).strip()
            if len(retry) > len(text):
                text = retry
        return text
    except Exception as exc:
        logger.warning("OCR failed: %s", exc)
        return ""


def ocr_image_bytes(data: bytes) -> str:
    """OCR روی بایت‌های خام تصویر (تصاویر داخل PDF / Word)."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            return ocr_pil_image(img)
    except Exception as exc:
        logger.warning("Could not open embedded image for OCR: %s", exc)
        return ""


def ocr_image_file(path) -> str:
    """OCR روی فایل تصویری مستقل."""
    with Image.open(path) as img:
        img.load()
        return ocr_pil_image(img)


def has_meaningful_text(text: str) -> bool:
    """آیا متن OCR‌شده آن‌قدر هست که «تشخیص داده شد» محسوب شود؟"""
    return len(text.strip()) >= config.MIN_OCR_TEXT_LEN


# ---------------------------------------------------------------------------
# تشخیص جدول در تصاویر بر اساس مختصاتِ سلول‌های Tesseract
# ---------------------------------------------------------------------------
_MIN_TABLE_CELLS = 6
_MIN_TABLE_ROWS = 2
_MIN_TABLE_COLS = 2


def _words_from_image_data(data) -> list[dict]:
    """تبدیل خروجی image_to_data به لیست کلمات همراه با مختصات."""
    words = []
    for i in range(len(data["text"])):
        text = (data["text"][i] or "").strip()
        if not text:
            continue
        left, top = int(data["left"][i]), int(data["top"][i])
        words.append({
            "text": text,
            "left": left,
            "top": top,
            "right": left + int(data["width"][i]),
            "bottom": top + int(data["height"][i]),
            "height": int(data["height"][i]),
            "block": data["block_num"][i],
            "par": data["par_num"][i],
            "line": data["line_num"][i],
            "word": data["word_num"][i],
        })
    return words


def _words_to_cells(words: list[dict]) -> list[dict]:
    """
    گروه‌بندی کلمات به «سلول‌ها»: Tesseract معمولاً هر خانه‌ی جدول را
    (به‌خاطر فاصله‌ی سفیدِ اطرافش) یک block/paragraph جدا تشخیص می‌دهد؛
    خط‌های چندتایی داخل یک خانه (line_num متفاوت با همان block/par) به
    همان سلول می‌چسبند.
    """
    groups: dict[tuple, list[dict]] = {}
    for w in words:
        groups.setdefault((w["block"], w["par"]), []).append(w)

    cells = []
    for ws in groups.values():
        ws.sort(key=lambda w: (w["line"], w["word"]))
        cells.append({
            "left": min(w["left"] for w in ws),
            "top": min(w["top"] for w in ws),
            "right": max(w["right"] for w in ws),
            "bottom": max(w["bottom"] for w in ws),
            "text": " ".join(w["text"] for w in ws),
        })
    return cells


def _cluster_1d(values: list[float], tolerance: float) -> list[float]:
    """
    خوشه‌بندی یک‌بعدی: مقادیر را مرتب می‌کند و هر مقدار را که فاصله‌اش از
    میانگین خوشه‌ی جاری کمتر از tolerance باشد به همان خوشه می‌چسباند؛
    در غیر این صورت خوشه‌ی جدید می‌سازد. خروجی: میانگین هر خوشه (مرتب‌شده).
    """
    clusters: list[list[float]] = []
    for v in sorted(values):
        if clusters and v - (sum(clusters[-1]) / len(clusters[-1])) <= tolerance:
            clusters[-1].append(v)
        else:
            clusters.append([v])
    return [sum(c) / len(c) for c in clusters]


def _grid_from_cells(cells: list[dict], words: list[dict]) -> list[list[str]] | None:
    """
    سلول‌ها (هر کدام یک block/paragraph از Tesseract) را بر اساس مرکز
    عمودی/افقی به ردیف‌ها/ستون‌ها خوشه‌بندی می‌کند و ستون‌های بدون تیتر با
    محتوای تکراری (نویز خط‌های جدول) را حذف می‌کند.
    """
    heights = [w["height"] for w in words if w["height"] > 0]
    median_h = statistics.median(heights) if heights else 12
    tol_y = max(median_h * 0.6, 4)
    tol_x = max(median_h * 1.2, 10)

    row_centers = _cluster_1d([(c["top"] + c["bottom"]) / 2 for c in cells], tol_y)
    col_centers = _cluster_1d([(c["left"] + c["right"]) / 2 for c in cells], tol_x)

    if len(row_centers) < _MIN_TABLE_ROWS or len(col_centers) < _MIN_TABLE_COLS:
        return None

    def nearest(value, centers):
        return min(range(len(centers)), key=lambda i: abs(centers[i] - value))

    n_rows, n_cols = len(row_centers), len(col_centers)
    grid = [["" for _ in range(n_cols)] for _ in range(n_rows)]
    for cell in cells:
        r = nearest((cell["top"] + cell["bottom"]) / 2, row_centers)
        c = nearest((cell["left"] + cell["right"]) / 2, col_centers)
        grid[r][c] = f"{grid[r][c]} {cell['text']}".strip()

    # حذف ستون‌های بدون تیتر که محتوای تکراری/یکسان دارند (نویز خط‌های جدول)
    keep_cols = []
    for c in range(n_cols):
        if not grid[0][c]:
            values = [grid[r][c] for r in range(1, n_rows) if grid[r][c]]
            if len(values) >= 2:
                most_common = max(values.count(v) for v in set(values))
                if most_common / len(values) >= 0.5:
                    continue
        keep_cols.append(c)
    grid = [[row[c] for c in keep_cols] for row in grid]

    grid = tables.clean_grid(grid)
    if not grid or len(grid) < _MIN_TABLE_ROWS or len(grid[0]) < _MIN_TABLE_COLS:
        return None
    return grid


def _words_to_positions(words: list[dict]) -> list[dict]:
    """تبدیلِ خروجیِ _words_from_image_data به قالبِ x0/x1/top/bottom/text
    که tables.detect_tables_by_word_positions انتظار دارد."""
    return [
        {"text": w["text"], "x0": w["left"], "x1": w["right"], "top": w["top"], "bottom": w["bottom"]}
        for w in words
    ]


def _detect_grids_from_words(words: list[dict]) -> list[list[list[str]]]:
    """
    دو روشِ تشخیصِ جدول را به‌ترتیب امتحان می‌کند:
      ۱) بر اساس سلول‌های block/paragraph (مناسبِ جدول‌هایی که Tesseract هر
         خانه را جدا تشخیص می‌دهد).
      ۲) بر اساس موقعیتِ کلمات (مناسبِ جدول‌هایی که Tesseract چند ردیف را در
         یک بلوک ادغام کرده، مثلِ جدول‌های بدون کادرِ کامل).
    """
    cells = _words_to_cells(words)
    if len(cells) >= _MIN_TABLE_CELLS:
        grid = _grid_from_cells(cells, words)
        if grid:
            return [grid]

    return tables.detect_tables_by_word_positions(_words_to_positions(words))


# اگر روش‌های بالا روی کلماتِ psm پیش‌فرض چیزی پیدا نکنند و تعدادِ کلماتِ
# پیدا‌شده کم باشد، با --psm 6 (یک بلوکِ یکدست) دوباره OCR می‌شود؛ برخی
# عکس‌ها (جدول‌های بدون کادرِ کامل یا با پس‌زمینه‌ی تیره) با psm پیش‌فرض
# تقریباً هیچ کلمه‌ای برنمی‌گردانند ولی با psm 6 کامل خوانده می‌شوند.
_FEW_WORDS_THRESHOLD = 20


# ---------------------------------------------------------------------------
# تشخیصِ جدول بر اساسِ خط‌هایِ کادر (آخرین تلاش وقتی Tesseract نمی‌تواند سلول‌ها
# یا کلماتِ جدول را به‌درستی تشخیص دهد - مثلاً جدول‌هایی با کادرِ کاملِ مشکی و
# فونتِ تایپ‌رایتری که OCR متنِ داخلِ سلول‌ها را با خطوطِ کادر قاطی می‌کند)
# ---------------------------------------------------------------------------
_GRID_LINE_DARK_LEVEL = 150   # پیکسلِ خاکستریِ کمتر از این مقدار «تیره» محسوب می‌شود
_GRID_LINE_FRACTION = 0.5     # نسبتِ پیکسلِ تیره در یک ردیف/ستون برای تشخیصِ آن به‌عنوانِ خطِ کادر
_GRID_LINE_MERGE_GAP = 1      # ایندکس‌هایِ پیوسته (با این فاصله) به یک خطِ واحد ادغام می‌شوند
_GRID_CELL_INSET = 4          # فاصله‌ی برش از خطِ کادر تا شروعِ متنِ سلول (برای حذفِ خودِ خط)
_GRID_MIN_CELL_PX = 8         # کمترین عرض/ارتفاعِ قابلِ قبول برای OCR یک سلول
_GRID_CELL_PSM_CONFIGS = ("--psm 7", "--psm 6", "--psm 8")


def _cluster_line_indices(indices, max_gap: int = _GRID_LINE_MERGE_GAP) -> list[int]:
    """
    ادغامِ ایندکس‌هایِ پیوسته (پیکسل‌هایِ یک خطِ ضخیم) به یک مرزِ واحد
    (میانگینِ هر گروه، گردشده). خروجی: مرزهایِ خط به‌ترتیبِ صعودی.
    """
    if len(indices) == 0:
        return []
    groups = [[int(indices[0])]]
    for idx in indices[1:]:
        idx = int(idx)
        if idx - groups[-1][-1] <= max_gap:
            groups[-1].append(idx)
        else:
            groups.append([idx])
    return [round(sum(g) / len(g)) for g in groups]


def _detect_grid_lines(image: Image.Image) -> tuple[list[int], list[int]] | None:
    """
    تشخیصِ خط‌هایِ افقی/عمودیِ کادرِ جدول از طریقِ نسبتِ پیکسل‌هایِ تیره در هر
    ردیف/ستون از تصویر.

    حداقل ۳ خطِ افقی (۲ ردیف) و ۴ خطِ عمودی (۳ ستون) لازم است. حداقلِ ۳ ستون
    عمداً سخت‌گیرانه است: یک «گرید» با تنها ۲ ستون اغلب در واقع یک جدول نیست
    بلکه حاشیه/خط‌کشِ صفحه در سندهایِ متنیِ معمولی است (مثلاً خط‌هایِ زیرِ
    پاراگراف‌ها به‌همراه یک خطِ حاشیه‌ی عمودی) که نباید به‌اشتباه به‌عنوانِ
    جدول گزارش شود.
    """
    gray = np.asarray(image.convert("L"))
    h, w = gray.shape
    if h < _GRID_MIN_CELL_PX * 2 or w < _GRID_MIN_CELL_PX * 2:
        return None

    dark = gray < _GRID_LINE_DARK_LEVEL
    row_lines = np.where(dark.mean(axis=1) > _GRID_LINE_FRACTION)[0]
    col_lines = np.where(dark.mean(axis=0) > _GRID_LINE_FRACTION)[0]

    row_bounds = _cluster_line_indices(row_lines)
    col_bounds = _cluster_line_indices(col_lines)
    if len(row_bounds) < 3 or len(col_bounds) < 4:
        return None
    return row_bounds, col_bounds


def _ocr_cell_text(cell: Image.Image, lang: str) -> str:
    """
    OCR یک سلولِ تکی (برشِ کوچکِ تک‌خطی) با چند psm مختلف؛ اولین نتیجه‌ی
    غیرخالی برگردانده می‌شود (برخی سلول‌ها فقط با psm خاصی خوانده می‌شوند).
    """
    for cfg in _GRID_CELL_PSM_CONFIGS:
        try:
            text = pytesseract.image_to_string(cell, lang=lang, config=cfg).strip()
        except Exception:
            continue
        if text:
            return text
    return ""


def _grid_from_lines(image: Image.Image, row_bounds: list[int], col_bounds: list[int], lang: str) -> list[list[str]] | None:
    """
    با استفاده از مرزهایِ خطوطِ کادرِ شناسایی‌شده، هر سلول را جدا کرده و
    به‌صورتِ مستقل OCR می‌کند؛ مناسبِ جدول‌هایی با کادرِ کاملِ مشخص که
    Tesseract نمی‌تواند آن‌ها را به کلمات/سلول‌هایِ معنادار تفکیک کند.
    """
    inset = _GRID_CELL_INSET
    grid = []
    for r in range(len(row_bounds) - 1):
        y0, y1 = row_bounds[r] + inset, row_bounds[r + 1] - inset
        if y1 - y0 < _GRID_MIN_CELL_PX:
            continue
        row = []
        for c in range(len(col_bounds) - 1):
            x0, x1 = col_bounds[c] + inset, col_bounds[c + 1] - inset
            if x1 - x0 < _GRID_MIN_CELL_PX:
                row.append("")
                continue
            cell = image.crop((x0, y0, x1, y1))
            row.append(_ocr_cell_text(cell, lang))
        grid.append(row)

    grid = tables.clean_grid(grid)
    if not grid or len(grid) < _MIN_TABLE_ROWS or len(grid[0]) < _MIN_TABLE_COLS:
        return None
    return grid


def _detect_grid_by_lines(image: Image.Image, lang: str) -> list[list[list[str]]]:
    """
    آخرین تلاش برایِ تشخیصِ جدول: بر اساسِ خط‌هایِ کادرِ تصویر (نه کلماتِ
    OCR‌شده). برایِ تصاویرِ بدونِ چنین کادری، _detect_grid_lines سریعاً None
    برمی‌گرداند و هزینه‌ی اضافه‌ای ندارد.
    """
    bounds = _detect_grid_lines(image)
    if not bounds:
        return []
    grid = _grid_from_lines(image, bounds[0], bounds[1], lang)
    return [grid] if grid else []


def detect_table_grid(image: Image.Image, lang: str | None = None) -> list[list[list[str]]]:
    """
    تشخیص جدول در یک تصویر با ترکیبِ چند روش:
      ۱) سلول‌های block/paragraph یا موقعیتِ کلماتِ Tesseract (psm پیش‌فرض)
      ۲) همان، با یک تلاشِ دوم با --psm 6 (وقتی کلماتِ پیش‌فرض خیلی کم باشند)
      ۳) تشخیصِ خط‌هایِ کادر و OCR جدا برایِ هر سلول (آخرین تلاش)
    خروجی: لیستی از صفر یا چند گرید خام (آماده برای tables.table_to_llm_json).
    """
    if not tesseract_available():
        return []
    lang = lang or _resolve_language()
    try:
        # دلیلِ تبدیلِ همیشگی به RGB: همان توضیحِ ocr_pil_image (پاک‌کردنِ
        # image.format تا pytesseract به‌جای JPEG افت‌دار، PNG بدون افت بسازد).
        image = image.convert("RGB")
        data = pytesseract.image_to_data(image, lang=lang, output_type=pytesseract.Output.DICT)
    except Exception as exc:
        logger.warning("image_to_data failed: %s", exc)
        return []

    words = _words_from_image_data(data)
    grids = _detect_grids_from_words(words)

    if not grids and len(words) < _FEW_WORDS_THRESHOLD:
        try:
            retry_data = pytesseract.image_to_data(image, lang=lang, config=_PSM_RETRY_CONFIG, output_type=pytesseract.Output.DICT)
            retry_words = _words_from_image_data(retry_data)
            # با --psm 6 کل تصویر یک «بلوک» یکدست در نظر گرفته می‌شود، بنابراین
            # گروه‌بندیِ block/paragraph دیگر معنای ستونی ندارد؛ فقط روشِ مبتنی
            # بر موقعیتِ کلمات (Strategy B) به‌کار می‌رود.
            grids = tables.detect_tables_by_word_positions(_words_to_positions(retry_words))
        except Exception as exc:
            logger.warning("image_to_data (psm6 retry) failed: %s", exc)

    if not grids:
        grids = _detect_grid_by_lines(image, lang)

    return grids


def detect_tables_in_file(path) -> list[list[list[str]]]:
    """تشخیص جدول در یک فایل تصویری مستقل (برای process_image)."""
    if not tesseract_available():
        return []
    try:
        with Image.open(path) as img:
            img.load()
            return detect_table_grid(img)
    except Exception as exc:
        logger.warning("Table detection failed for '%s': %s", path, exc)
        return []
