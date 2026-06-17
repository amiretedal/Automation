# -*- coding: utf-8 -*-
"""
Qdrant Loader — بارگذاری chunk های متنی در Qdrant با embedding از gapgpt
==========================================================================
این اسکریپت فایل qdrant_data.json هر محصول را می‌خواند، متن هر chunk را
به بردار تبدیل می‌کند و در Qdrant ذخیره می‌کند.

اجرا:
    python load_qdrant.py
"""
import json
import sys
import uuid
from pathlib import Path

from openai import OpenAI
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct

# ─────────────────────────────────────────── کلید API
# کلید جدیدت را اینجا بگذار (کلید قبلی را در پنل gapgpt باطل کن):
EMBED_API_KEY = "sk-nXUkBakOgqQRlSaE17Qt0c0DlmHxN8FRfVyAV3mMsEjMp5Mm"

# ─────────────────────────────────────────── تنظیمات
BASE_DIR   = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"

QDRANT_URL = "http://localhost:6333"

# نام collection — همه‌ی محصولات در یک collection می‌روند و با
# فیلتر روی فیلد product از هم جدا می‌شوند.
COLLECTION_NAME = "product_texts"

# ─────────────────────────────────────────── تنظیمات embedding (قابل تعویض)
# اگر بعداً خواستی به Ollama سوییچ کنی، فقط تابع embed_texts را عوض کن.
EMBED_BASE_URL = "https://api.gapgpt.app/v1"
EMBED_MODEL    = "text-embedding-3-small"
EMBED_DIM      = 1536   # ابعاد text-embedding-3-small

_client = None


def get_embed_client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(base_url=EMBED_BASE_URL, api_key=EMBED_API_KEY)
    return _client


def embed_texts(texts: list[str]) -> list[list[float]]:
    """
    لیستی از متن می‌گیرد و لیستی از بردار برمی‌گرداند.
    این تنها نقطه‌ای است که به gapgpt وصل می‌شود؛
    برای تعویض با Ollama فقط همین تابع را بازنویسی کن.
    """
    client = get_embed_client()
    response = client.embeddings.create(model=EMBED_MODEL, input=texts)
    # ترتیب خروجی با ترتیب ورودی یکی است
    return [item.embedding for item in response.data]


# ─────────────────────────────────────────── Qdrant

def ensure_collection(qdrant: QdrantClient) -> None:
    """اگر collection وجود ندارد بسازش (با ابعاد و فاصله‌ی درست)."""
    existing = [c.name for c in qdrant.get_collections().collections]
    if COLLECTION_NAME in existing:
        print(f"  collection '{COLLECTION_NAME}' از قبل وجود دارد")
        return
    qdrant.create_collection(
        collection_name=COLLECTION_NAME,
        vectors_config=VectorParams(size=EMBED_DIM, distance=Distance.COSINE),
    )
    print(f"  collection '{COLLECTION_NAME}' ساخته شد (dim={EMBED_DIM}, cosine)")


def stable_point_id(chunk_id: str) -> str:
    """
    Qdrant برای id نقطه یا عدد می‌خواهد یا UUID.
    id متنی ما (مثل V_Shapes/...) را به UUID پایدار تبدیل می‌کنیم
    تا اجرای دوباره، همان نقطه را به‌روزرسانی کند نه اینکه تکراری بسازد.
    """
    return str(uuid.uuid5(uuid.NAMESPACE_URL, chunk_id))


def load_product_chunks(qdrant: QdrantClient, qdrant_json_path: Path) -> int:
    """یک فایل qdrant_data.json را می‌خواند و chunk هایش را آپلود می‌کند."""
    with open(qdrant_json_path, "r", encoding="utf-8") as f:
        payload = json.load(f)

    product = payload.get("product", "unknown")
    chunks = payload.get("data", {}).get("chunks", [])
    if not chunks:
        print(f"  [{product}] هیچ chunk ای پیدا نشد")
        return 0

    # متن‌های همه‌ی chunk ها را یکجا می‌فرستیم (سریع‌تر و کم‌هزینه‌تر)
    texts = [c["text"] for c in chunks]
    print(f"  [{product}] ساخت embedding برای {len(texts)} chunk ...")
    vectors = embed_texts(texts)

    points = []
    for chunk, vector in zip(chunks, vectors):
        points.append(PointStruct(
            id=stable_point_id(chunk["id"]),
            vector=vector,
            payload={
                "original_id": chunk["id"],
                "text": chunk["text"],
                "product": chunk.get("metadata", {}).get("product", product),
                "source": chunk.get("metadata", {}).get("source", ""),
                "type": chunk.get("metadata", {}).get("type", "text"),
            },
        ))

    qdrant.upsert(collection_name=COLLECTION_NAME, points=points)
    print(f"  [{product}] {len(points)} نقطه در Qdrant ذخیره شد ✓")
    return len(points)


def main() -> None:
    if EMBED_API_KEY.startswith("sk-کلید") or not EMBED_API_KEY:
        print("✗ کلید API را بالای فایل (EMBED_API_KEY) بگذار.")
        sys.exit(1)

    if not OUTPUT_DIR.exists():
        print(f"✗ پوشه‌ی output پیدا نشد: {OUTPUT_DIR}")
        sys.exit(1)

    # پیدا کردن همه‌ی qdrant_data.json ها
    qdrant_files = sorted(OUTPUT_DIR.glob("*/llm_output/qdrant_data.json"))
    if not qdrant_files:
        print(f"✗ هیچ qdrant_data.json ای در {OUTPUT_DIR} پیدا نشد")
        sys.exit(0)

    print("=" * 55)
    print("QDRANT LOADER")
    print("=" * 55)

    qdrant = QdrantClient(url=QDRANT_URL)
    ensure_collection(qdrant)

    total = 0
    for qf in qdrant_files:
        total += load_product_chunks(qdrant, qf)

    print("=" * 55)
    print(f"تمام شد. مجموع {total} نقطه در collection '{COLLECTION_NAME}' ذخیره شد.")
    print(f"می‌توانی در داشبورد ببینی: {QDRANT_URL}/dashboard")
    print("=" * 55)


if __name__ == "__main__":
    main()