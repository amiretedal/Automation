# -*- coding: utf-8 -*-
"""
تشخیص نوع جدول و تبدیل آن به ساختار JSON قابل فهم برای LLM
============================================================
سه نوع جدول (مطابق فایل شرح اتوماسیون) پشتیبانی می‌شود:

1) header_row    : تیترها در ردیف اول هستند و ردیف‌های بعدی مقادیرند.
2) header_column : تیترها در ستون اول هستند و ستون‌های بعدی مقادیرند.
3) key_value     : جدول تیتر ندارد (مثلاً دوستونی کلید/مقدار).

خروجی هر جدول یک dict است که هم ساختار را توضیح می‌دهد و هم داده‌ها را
به‌صورت record‌های نام‌گذاری‌شده نگه می‌دارد تا LLM به‌راحتی آن را بفهمد.
"""
import re
import statistics

PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"
_DIGIT_TRANSLATION = {ord(ch): str(i) for i, ch in enumerate(PERSIAN_DIGITS)}
_DIGIT_TRANSLATION.update({ord(ch): str(i) for i, ch in enumerate(ARABIC_DIGITS)})

STRUCTURE_DESCRIPTIONS = {
    "header_row": (
        "Table whose headers are in the FIRST ROW. "
        "Each item in 'records' is one data row mapped as {header: value}."
    ),
    "header_column": (
        "Table whose headers are in the FIRST COLUMN. "
        "Each item in 'records' is one data column mapped as {header: value}."
    ),
    "key_value": (
        "Table without headers. Stored as simple key/value pairs "
        "(first column = key, second column = value)."
    ),
}


def normalize_digits(text: str) -> str:
    """تبدیل ارقام فارسی/عربی به انگلیسی برای تشخیص درست اعداد."""
    return text.translate(_DIGIT_TRANSLATION)


def _cell_to_str(cell) -> str:
    if cell is None:
        return ""
    if isinstance(cell, float) and cell.is_integer():
        return str(int(cell))
    return str(cell).strip()


def _is_numeric(value: str) -> bool:
    text = normalize_digits(str(value).strip())
    if not text:
        return False
    for ch in (",", "٬", " ", "%", "٪"):
        text = text.replace(ch, "")
    try:
        float(text)
        return True
    except ValueError:
        return False


def clean_grid(rows):
    """
    یکسان‌سازی جدول خام:
      - None -> رشته‌ی خالی
      - هم‌طول کردن ردیف‌ها
      - حذف ردیف‌ها و ستون‌های کاملاً خالی
    """
    if not rows:
        return []
    grid = [[_cell_to_str(c) for c in row] for row in rows]
    width = max((len(r) for r in grid), default=0)
    if width == 0:
        return []
    grid = [r + [""] * (width - len(r)) for r in grid]
    grid = [r for r in grid if any(c for c in r)]
    if not grid:
        return []
    keep_cols = [j for j in range(width) if any(row[j] for row in grid)]
    if not keep_cols:
        return []
    return [[row[j] for j in keep_cols] for row in grid]


def _text_ratio(cells):
    filled = [c for c in cells if c]
    if not filled:
        return 0.0
    return sum(1 for c in filled if not _is_numeric(c)) / len(filled)


def _numeric_ratio(cells):
    filled = [c for c in cells if c]
    if not filled:
        return 0.0
    return sum(1 for c in filled if _is_numeric(c)) / len(filled)


def _homogeneity(cells) -> float:
    """یکدستی نوع داده‌ی سلول‌ها (همه عددی یا همه متنی = ۱)."""
    filled = [c for c in cells if c]
    if not filled:
        return 1.0
    numeric = _numeric_ratio(filled)
    return max(numeric, 1.0 - numeric)


def _mean(values) -> float:
    values = list(values)
    return sum(values) / len(values) if values else 0.0


def classify_table(grid) -> str:
    """تشخیص خودکار نوع جدول بر اساس الگوی متنی/عددی سلول‌ها."""
    n_rows, n_cols = len(grid), len(grid[0])
    first_row = grid[0]
    first_col = [r[0] for r in grid]
    cells_below_first_row = [c for r in grid[1:] for c in r]
    cells_right_of_first_col = [c for r in grid for c in r[1:]]

    first_row_textness = _text_ratio(first_row)
    first_col_textness = _text_ratio(first_col)

    # جدول دوستونی: پیش‌فرضِ دسته‌ی سوم (بدون تیتر / کلید-مقدار) است،
    # مگر اینکه ردیف اول کاملاً شبیه تیتر و بقیه‌ی داده‌ها عددی باشند.
    if n_cols == 2:
        looks_like_header_row = (
            n_rows > 2
            and first_row_textness == 1.0
            and _numeric_ratio(cells_below_first_row) >= 0.5
        )
        return "header_row" if looks_like_header_row else "key_value"

    if n_rows == 1:
        return "header_row"

    if first_row_textness >= 0.8 and first_col_textness >= 0.8:
        # هر دو شبیه تیترند؛ اول یکدستیِ نوع داده را مقایسه می‌کنیم:
        # در جدول با تیترِ ردیفی، «ستون‌ها» یکدست‌اند و
        # در جدول با تیترِ ستونی، «ردیف‌ها» یکدست‌اند.
        n = len(grid)
        row_header_score = _mean(
            _homogeneity([grid[i][j] for i in range(1, n)]) for j in range(n_cols)
        )
        col_header_score = _mean(
            _homogeneity(grid[i][1:]) for i in range(n)
        )
        if row_header_score > col_header_score:
            return "header_row"
        if col_header_score > row_header_score:
            return "header_column"
        # همچنان مبهم -> سمتی که داده‌هایش «عددی‌تر» است بدنه‌ی جدول است
        below_numeric = _numeric_ratio(cells_below_first_row)
        right_numeric = _numeric_ratio(cells_right_of_first_col)
        return "header_row" if below_numeric >= right_numeric else "header_column"

    if first_row_textness >= 0.8:
        return "header_row"
    if first_col_textness >= 0.8:
        return "header_column"

    return "header_row"


def _dedupe_headers(headers, prefix: str):
    """نام‌گذاری تیترهای خالی و یکتا‌سازی تیترهای تکراری."""
    seen, result = {}, []
    for index, header in enumerate(headers):
        name = header.strip() if header and header.strip() else f"{prefix}_{index + 1}"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 1
        result.append(name)
    return result


def table_to_llm_json(raw_rows, forced_structure: str | None = None):
    """
    ورودی : جدول خام (لیستِ ردیف‌ها)
    خروجی : dict قابل فهم برای LLM یا None اگر جدول خالی باشد.
    """
    grid = clean_grid(raw_rows)
    if not grid or not grid[0]:
        return None

    structure = forced_structure or classify_table(grid)

    if structure == "header_column":
        headers = _dedupe_headers([row[0] for row in grid], "row")
        records = [
            {headers[i]: grid[i][j] for i in range(len(grid))}
            for j in range(1, len(grid[0]))
        ]
        data = {"headers": headers, "records": records}

    elif structure == "key_value":
        pairs = {}
        for row in grid:
            key = row[0]
            if not key:
                continue
            value = " | ".join(c for c in row[1:] if c) if len(row) > 1 else ""
            if key in pairs and pairs[key] != value:
                if isinstance(pairs[key], list):
                    pairs[key].append(value)
                else:
                    pairs[key] = [pairs[key], value]
            else:
                pairs[key] = value
        data = {"pairs": pairs}

    else:  # header_row
        headers = _dedupe_headers(grid[0], "column")
        records = [
            {headers[i]: row[i] for i in range(len(headers))}
            for row in grid[1:]
        ]
        data = {"headers": headers, "records": records}

    return {
        "structure": structure,
        "description": STRUCTURE_DESCRIPTIONS[structure],
        **data,
        "row_count": len(grid),
        "column_count": len(grid[0]),
    }


# ---------------------------------------------------------------------------
# تشخیص جدول در PDF بر اساس موقعیتِ کلماتِ صفحه
# ===========================================================================
# برای زمانی که pdfplumber.extract_tables() به‌خاطر نبودِ خط‌کشی چیزی پیدا
# نمی‌کند (مثلاً بخش‌های «مشخصات فنی» به‌صورت دو ستونِ برچسب/مقدار بدون جدول
# واقعی). صفحه ابتدا بر اساس فاصله‌ی عمودیِ غیرعادی بین خط‌ها به «بلوک» تقسیم
# می‌شود تا بخش‌های مختلفِ صفحه با چیدمان‌های متفاوت با هم قاطی نشوند؛ سپس
# داخل هر بلوک، ستون‌ها بر اساس موقعیت افقیِ تکرارشونده‌ی شروعِ کلمات پیدا
# می‌شوند.
# ---------------------------------------------------------------------------
_MIN_BLOCK_LINES = 3
_HAS_DIGIT_RE = re.compile(r"\d")
# توکن‌هایی که فقط از کاراکترهای خط/کادرِ جدول تشکیل شده‌اند (نتیجه‌ی اشتباهِ
# OCR در خوانشِ خطوطِ جدول به‌عنوانِ کلمه)؛ این‌ها قبل از پردازش حذف می‌شوند.
_BORDER_TOKEN_RE = re.compile(r"^[|¦│‖┃_=~-]+$")


def _group_words_into_lines(words, y_tol):
    """گروه‌بندی کلمات به «خط»ها بر اساس top (با تلورانسِ متناسب با اندازه‌ی متن)."""
    ordered = sorted(words, key=lambda w: (w["top"], w["x0"]))
    lines = []
    for w in ordered:
        if lines and abs(w["top"] - lines[-1][0]["top"]) <= y_tol:
            lines[-1].append(w)
        else:
            lines.append([w])
    for line in lines:
        line.sort(key=lambda w: w["x0"])
    return lines


def _split_into_blocks(lines, gap_floor):
    """
    جداکردن خط‌ها به «بلوک»های مستقل بر اساس فاصله‌ی عمودیِ غیرعادی بین
    خط‌های متوالی (هر بخش/جدول مستقل از بقیه تحلیل می‌شود).
    """
    if len(lines) < 2:
        return [lines] if lines else []
    gaps = [lines[i][0]["top"] - lines[i - 1][0]["top"] for i in range(1, len(lines))]
    positive = sorted(g for g in gaps if g > 0)
    threshold = max(positive[len(positive) // 2] * 2.5, gap_floor) if positive else gap_floor

    blocks, current = [], [lines[0]]
    for i in range(1, len(lines)):
        if gaps[i - 1] > threshold:
            blocks.append(current)
            current = []
        current.append(lines[i])
    blocks.append(current)
    return blocks


def _cluster_column_starts(lines, gap_threshold, col_tol):
    """
    شروعِ هر «بخش» در هر خط (اولین کلمه + کلمه‌ای که بعد از فاصله‌ی بزرگ
    می‌آید) را جمع کرده و این مقادیر را خوشه‌بندی می‌کند.
    خروجی: [(x_میانگین, تعداد_تکرار), ...]
    """
    starts = []
    for line in lines:
        starts.append(line[0]["x0"])
        last_x1 = line[0]["x1"]
        for w in line[1:]:
            if w["x0"] - last_x1 > gap_threshold:
                starts.append(w["x0"])
            last_x1 = w["x1"]

    clusters = []
    for x in sorted(starts):
        if clusters and x - (sum(clusters[-1]) / len(clusters[-1])) <= col_tol:
            clusters[-1].append(x)
        else:
            clusters.append([x])
    return [(sum(c) / len(c), len(c)) for c in clusters]


def _assign_row(line, boundaries, col_tol):
    """تخصیص کلمات یک خط به ستون‌ها بر اساس نزدیک‌ترین مرزِ ستون در سمتِ چپ."""
    cells = [""] * len(boundaries)
    for w in line:
        idx = 0
        for i, b in enumerate(boundaries):
            if w["x0"] >= b - col_tol:
                idx = i
        cells[idx] = f"{cells[idx]} {w['text']}".strip()
    return cells


def _merge_continuation_rows(rows):
    """
    ردیف‌هایی که ستون اول (کلید) آن‌ها خالی است را به مقدارِ ردیف قبلی
    می‌چسباند؛ برای جمع‌کردن مقادیرِ چندخطی که کلید جدا ندارند
    (مثل چند خطِ توضیحات زیرِ یک عنوان).
    """
    merged = []
    for row in rows:
        if merged and not row[0] and any(row[1:]):
            for j in range(1, len(row)):
                if row[j]:
                    merged[-1][j] = (
                        f"{merged[-1][j]} {row[j]}" if merged[-1][j] else row[j]
                    )
        else:
            merged.append(list(row))
    return merged


def detect_tables_by_word_positions(words):
    """
    تشخیص جدول از روی موقعیتِ کلمات (خروجی pdfplumber.Page.extract_words()
    یا pytesseract.image_to_data تبدیل‌شده به همان قالب: x0/x1/top/bottom/text).

    برای PDF: جایگزینِ extract_tables() وقتی چیزی پیدا نمی‌کند.
    برای OCR تصویر: جایگزینِ گروه‌بندیِ block/paragraph وقتی Tesseract
    چند ردیف/سلولِ جدول را در یک بلوکِ واحد ادغام کرده باشد.

    تلورانس‌ها متناسب با اندازه‌ی متن (median ارتفاعِ کلمات) محاسبه می‌شوند
    تا هم برای مختصاتِ PDF (واحد: point) و هم برای مختصاتِ تصویر
    (واحد: pixel) کار کند.

    خروجی: لیستی از گریدهای تمیز (هر کدام آماده برای table_to_llm_json).
    """
    words = [w for w in words if not _BORDER_TOKEN_RE.match(w["text"])]
    if not words:
        return []

    heights = [w["bottom"] - w["top"] for w in words if w["bottom"] > w["top"]]
    median_h = statistics.median(heights) if heights else 10.0
    y_tol = max(median_h * 0.5, 2.0)
    col_tol = max(median_h * 1.3, 4.0)
    gap_floor = max(median_h * 1.5, 8.0)
    gap_threshold = max(median_h * 1.5, 15.0)

    lines = _group_words_into_lines(words, y_tol)
    if len(lines) < _MIN_BLOCK_LINES:
        return []

    grids = []
    for block in _split_into_blocks(lines, gap_floor):
        if len(block) < _MIN_BLOCK_LINES:
            continue

        clusters = _cluster_column_starts(block, gap_threshold, col_tol)
        # یک ستون فقط وقتی واقعی است که شروعِ آن در نیمیِ خط‌های بلوک تکرار
        # شده باشد؛ این از تشخیصِ اشتباهِ متنِ چندستونیِ تبلیغاتی (که فقط
        # تصادفاً در چند خط هم‌تراز شده) به‌عنوانِ جدول جلوگیری می‌کند.
        min_repeat = max(3, len(block) * 0.5)
        boundaries = sorted(x for x, count in clusters if count >= min_repeat)
        if len(boundaries) < 2:
            continue

        rows = [_assign_row(line, boundaries, col_tol) for line in block]
        rows = _merge_continuation_rows(rows)

        grid = clean_grid(rows)
        if not grid or len(grid) < _MIN_BLOCK_LINES or len(grid[0]) < 2:
            continue

        if len(grid[0]) == 2:
            # برای جدول‌های دوستونی، برای جلوگیری از تشخیص اشتباهِ متنِ
            # عادیِ دوستونی به‌عنوان جدول، ستون دوم باید حداقل تا حدی
            # شامل مقادیرِ عددی/دارای رقم باشد (مشخصاتِ فنی، اندازه‌ها و...).
            rest = [c for row in grid for c in row[1:] if c]
            if not rest:
                continue
            digit_ratio = sum(1 for c in rest if _HAS_DIGIT_RE.search(c)) / len(rest)
            if digit_ratio < 0.4:
                continue

        grids.append(grid)

    return grids
