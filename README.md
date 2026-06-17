# سیستم اتوماسیون استخراج داده برای LLM

این پروژه فایل‌های `PDF`، `Word`، `Excel` و `Image` هر محصول را از پوشه‌ی `raw data` می‌خواند، داده‌های آن‌ها (متن، متنِ داخل عکس‌ها با OCR و جداول) را استخراج می‌کند و خروجی را به‌صورت JSON با ساختاری قابل فهم برای LLM در پوشه‌ی `output` ذخیره می‌کند. داخل پوشه‌ی هر محصول یک فایل `merged.json` ساخته می‌شود و در پایان هر اجرا، تعداد توکن merged هر محصول در ترمینال چاپ می‌شود.

---

## ۱) ساختار پوشه‌ها

```
پروژه/
├── main.py            ← فایل اجرایی اصلی
├── config.py          ← همه‌ی تنظیمات (مسیرها، زبان OCR، ...)
├── processors.py      ← پردازشگرهای PDF / Word / Excel / Image
├── tables.py          ← تشخیص نوع جدول و تبدیل به JSON
├── ocr.py             ← لایه‌ی OCR (Tesseract)
├── tracker.py         ← مدیریت processed_ids و عکس‌های بدون متن
├── tokens.py          ← شمارش توکن
├── requirements.txt
│
├── raw_data/          ← ورودی (نام «raw data» با فاصله هم خودکار شناسایی می‌شود)
│   ├── Product A/
│   │   ├── datasheet.pdf
│   │   ├── manual.docx
│   │   └── specs.xlsx
│   └── Product B/
│       └── label.jpg
│
├── output/            ← خروجی (خودکار ساخته می‌شود)
│   ├── Product A/
│   │   ├── datasheet.pdf.json
│   │   ├── manual.docx.json
│   │   ├── specs.xlsx.json
│   │   └── merged.json        ← ادغام همه‌ی JSONهای این محصول
│   └── Product B/
│       ├── label.jpg.json
│       └── merged.json
│
├── ai_pipeline/
│   └── no_text_images.txt     ← آیدی عکس‌هایی که متنی در آن‌ها پیدا نشد
│
└── processed_ids.txt          ← آیدی فایل‌های پردازش‌شده (جلوگیری از پردازش تکراری)
```

داده‌های هر محصول **کاملاً جدا** پردازش و merge می‌شوند و هیچ‌وقت با محصول دیگری مخلوط نمی‌شوند.

---

## ۲) نصب

### الف) کتابخانه‌های پایتون

```bash
pip install -r requirements.txt
```

### ب) نصب Tesseract OCR (برای خواندن متن عکس‌ها)

- **ویندوز:** نصب‌کننده را از صفحه‌ی [UB-Mannheim/tesseract](https://github.com/UB-Mannheim/tesseract/wiki) دانلود کنید و هنگام نصب، زبان **Persian (fas)** را هم تیک بزنید. سپس اگر در PATH نیست، در `config.py` مقدار زیر را تنظیم کنید:
  ```python
  TESSERACT_CMD = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
  ```
- **لینوکس (Ubuntu/Debian):**
  ```bash
  sudo apt install tesseract-ocr tesseract-ocr-fas tesseract-ocr-eng
  ```
- **مک:**
  ```bash
  brew install tesseract tesseract-lang
  ```

اگر بسته‌ی زبان فارسی نصب نباشد، سیستم به‌صورت خودکار با هشدار به `eng` برمی‌گردد. اگر خود Tesseract نصب نباشد، متن و جداول PDF/Word/Excel همچنان استخراج می‌شوند ولی مراحل OCR رد می‌شوند و فایل‌های Image با خطا کنار گذاشته می‌شوند (تا در اجرای بعدی دوباره امتحان شوند).

---

## ۳) اجرا

```bash
python main.py
```

نمونه‌ی خروجی ترمینال:

```
12:01:05 | INFO    | ---- Product 'Product A' | 3 file(s) ----
12:01:09 | INFO    | OK Product A/datasheet.pdf
12:01:10 | INFO    | OK Product A/manual.docx
12:01:10 | INFO    | OK Product A/specs.xlsx

====================================================
TOKEN REPORT  (merged.json per product)
====================================================
Product A = 2300 tokens
Product B = 870 tokens
====================================================
processed: 4 | skipped: 0 | failed: 0 | unsupported: 0
```

---

## ۴) مسیر پردازش هر نوع فایل

| نوع | مراحل |
|------|--------|
| **PDF** | الف) استخراج متن صفحات — ب) OCR همه‌ی عکس‌های داخل PDF (و OCR کامل صفحات اسکن‌شده‌ی بدون لایه‌ی متنی) — ج) استخراج جداول با طبقه‌بندی سه‌گانه |
| **Word (.docx)** | استخراج متن سند + استخراج جداول + OCR عکس‌های داخل سند (اگر متنی پیدا نشود اتفاقی نمی‌افتد) |
| **Excel (.xlsx / .xlsm)** | هر شیت به‌عنوان یک جدول با همان طبقه‌بندی سه‌گانه‌ی جداول ذخیره می‌شود |
| **Image** | OCR عکس؛ اگر متن/جدول تشخیص داده شد در JSON ذخیره می‌شود، وگرنه آیدی عکس در `ai_pipeline/no_text_images.txt` ثبت می‌شود (مثلاً برای ارسال بعدی به مدل Vision) |

---

## ۵) ساختار JSON خروجی (قابل فهم برای LLM)

### JSON هر فایل

```json
{
  "id": "Product A/datasheet.pdf",
  "file_name": "datasheet.pdf",
  "file_type": "pdf",
  "product": "Product A",
  "processed_at": "2026-06-12T12:01:09",
  "content": {
    "texts": [
      { "type": "text", "source": "page_1", "content": "متن صفحه‌ی اول ..." }
    ],
    "ocr_texts": [
      { "type": "ocr_text", "source": "page_2_image_1", "content": "متن داخل عکس ..." }
    ],
    "tables": [ "← نمونه‌ها در ادامه" ]
  }
}
```

### سه نوع جدول

**۱) تیتر در ردیف اول (`header_row`):**

```json
{
  "type": "table",
  "source": "page_3_table_1",
  "structure": "header_row",
  "description": "Table whose headers are in the FIRST ROW. Each item in 'records' is one data row mapped as {header: value}.",
  "headers": ["نام مدل", "ولتاژ", "توان"],
  "records": [
    { "نام مدل": "A-100", "ولتاژ": "220V", "توان": "1500W" },
    { "نام مدل": "A-200", "ولتاژ": "110V", "توان": "900W" }
  ],
  "row_count": 3,
  "column_count": 3
}
```

**۲) تیتر در ستون اول (`header_column`):**

```json
{
  "structure": "header_column",
  "headers": ["مشخصه", "وزن", "ابعاد"],
  "records": [
    { "مشخصه": "مدل A", "وزن": "5kg", "ابعاد": "30x40" },
    { "مشخصه": "مدل B", "وزن": "7kg", "ابعاد": "35x45" }
  ]
}
```

**۳) بدون تیتر / دوستونی (`key_value`):**

```json
{
  "structure": "key_value",
  "pairs": {
    "وزن": "5 کیلوگرم",
    "رنگ": "نقره‌ای",
    "گارانتی": "۲۴ ماه"
  }
}
```

هر جدول یک فیلد `description` انگلیسی دارد که نوع ساختار را برای LLM توضیح می‌دهد؛ بنابراین LLM بدون هیچ دستور اضافه‌ای می‌فهمد داده‌ها را چگونه بخواند.

### JSON عکس‌ها

```json
{
  "id": "Product B/label.jpg",
  "file_type": "image",
  "content": {
    "text_detected": true,
    "ocr_texts": [ { "type": "ocr_text", "source": "image", "content": "..." } ],
    "texts": [], "tables": []
  }
}
```

اگر `text_detected` برابر `false` باشد، آیدی عکس در `ai_pipeline/no_text_images.txt` ثبت شده است.

### فایل merged هر محصول

```json
{
  "product": "Product A",
  "generated_at": "2026-06-12T12:01:11",
  "total_documents": 3,
  "documents": [ "← JSON کامل تک‌تک فایل‌های همین محصول" ]
}
```

---

## ۶) جلوگیری از پردازش تکراری (processed_ids)

برای هر فایلی که JSON آن با موفقیت ذخیره شود، یک خط در `processed_ids.txt` ثبت می‌شود:

```
Product A/datasheet.pdf|9a0c1f2e...   ←  آیدی فایل + هش MD5 محتوا
```

- در اجراهای بعدی، فایل‌های ثبت‌شده **skip** می‌شوند ولی چون JSONشان از قبل در `output` هست، باز هم در `merged.json` حضور دارند.
- چون هش محتوا هم ذخیره می‌شود، اگر **محتوای فایل تغییر کند** به‌صورت خودکار دوباره پردازش می‌شود.
- برای پردازش مجدد همه‌چیز از صفر، کافی است `processed_ids.txt` و پوشه‌ی `output` را پاک کنید.

---

## ۷) نکات و محدودیت‌ها

- فرمت‌های قدیمی `.doc` و `.xls` پشتیبانی نمی‌شوند؛ آن‌ها را به `.docx` و `.xlsx` تبدیل کنید (در لاگ هشدار داده می‌شود).
- متن جداول PDF ممکن است هم در متن صفحه و هم در بخش `tables` دیده شود؛ این موضوع برای LLM مشکلی ایجاد نمی‌کند چون بخش `tables` ساختارمند است.
- تشخیص «جدول» داخل عکس‌های خام، به‌صورت متن OCR‌شده‌ی همان عکس ذخیره می‌شود.
- فایل‌هایی که مستقیم داخل `raw data` (خارج از پوشه‌ی محصول) باشند نادیده گرفته می‌شوند و هشدار داده می‌شود.
- همه‌ی تنظیمات (زبان OCR، مسیر Tesseract، حداقل طول متن OCR، انکودینگ توکن و ...) در `config.py` قابل تغییرند.
