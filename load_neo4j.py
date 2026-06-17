# -*- coding: utf-8 -*-
"""
Neo4j Loader — بارگذاری node ها و relationship ها در Neo4j
============================================================
فایل neo4j_data.json هر محصول را می‌خواند و گرافش را در Neo4j می‌سازد.

اجرا:
    python load_neo4j.py
"""
import json
import sys
from pathlib import Path

from neo4j import GraphDatabase

# ─────────────────────────────────────────── تنظیمات اتصال (از docker-compose)
NEO4J_URI      = "bolt://localhost:7687"
NEO4J_USER     = "neo4j"
NEO4J_PASSWORD = "password"

# ─────────────────────────────────────────── مسیرها
BASE_DIR   = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"


def sanitize_label(label: str) -> str:
    """
    Label در Neo4j نمی‌تواند فاصله یا کاراکتر خاص داشته باشد.
    حروف، عدد و _ را نگه می‌داریم؛ بقیه را به _ تبدیل می‌کنیم.
    """
    safe = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in label)
    # label باید با حرف شروع شود
    if safe and not safe[0].isalpha():
        safe = "N_" + safe
    return safe or "Node"


def sanitize_rel_type(rel_type: str) -> str:
    """نوع رابطه هم مثل label باید تمیز باشد (معمولاً حروف بزرگ)."""
    safe = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in rel_type)
    return safe.upper() or "RELATED_TO"


def load_product_graph(session, neo4j_json_path: Path) -> tuple[int, int]:
    """یک فایل neo4j_data.json را می‌خواند و گرافش را می‌سازد."""
    with open(neo4j_json_path, "r", encoding="utf-8") as f:
        payload = json.load(f)

    product = payload.get("product", "unknown")
    data    = payload.get("data", {})
    nodes         = data.get("nodes", [])
    relationships = data.get("relationships", [])

    # --- ساخت node ها
    # از MERGE استفاده می‌کنیم تا اجرای دوباره، node تکراری نسازد.
    # هر node یک فیلد product هم می‌گیرد تا محصولات از هم جدا بمانند.
    for node in nodes:
        node_id    = node.get("id")
        label      = sanitize_label(node.get("label", "Node"))
        properties = dict(node.get("properties", {}))
        properties["product"] = product   # برچسب محصول برای جداسازی

        session.run(
            f"""
            MERGE (n:{label} {{node_id: $node_id}})
            SET n += $properties
            """,
            node_id=node_id, properties=properties,
        )

    # --- ساخت relationship ها
    for rel in relationships:
        from_id  = rel.get("from_id")
        to_id    = rel.get("to_id")
        rel_type = sanitize_rel_type(rel.get("type", "RELATED_TO"))
        rel_props = dict(rel.get("properties", {}))

        # node ها را با node_id پیدا می‌کنیم (بدون توجه به label)
        session.run(
            f"""
            MATCH (a {{node_id: $from_id}})
            MATCH (b {{node_id: $to_id}})
            MERGE (a)-[r:{rel_type}]->(b)
            SET r += $rel_props
            """,
            from_id=from_id, to_id=to_id, rel_props=rel_props,
        )

    print(f"  [{product}] {len(nodes)} node و {len(relationships)} رابطه ساخته شد ✓")
    return len(nodes), len(relationships)


def main() -> None:
    if not OUTPUT_DIR.exists():
        print(f"✗ پوشه‌ی output پیدا نشد: {OUTPUT_DIR}")
        sys.exit(1)

    neo4j_files = sorted(OUTPUT_DIR.glob("*/llm_output/neo4j_data.json"))
    if not neo4j_files:
        print(f"✗ هیچ neo4j_data.json ای در {OUTPUT_DIR} پیدا نشد")
        sys.exit(0)

    print("=" * 55)
    print("NEO4J LOADER")
    print("=" * 55)

    try:
        driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
        driver.verify_connectivity()
    except Exception as exc:
        print(f"✗ اتصال به Neo4j ناموفق بود: {exc}")
        print("  مطمئن شو کانتینر neo4j در Docker بالا است و رمز درست است.")
        sys.exit(1)

    total_nodes, total_rels = 0, 0
    try:
        with driver.session() as session:
            # برای اینکه node ها با node_id سریع پیدا شوند، یک index می‌سازیم
            session.run(
                "CREATE INDEX node_id_index IF NOT EXISTS FOR (n:Product) ON (n.node_id)"
            )
            for nf in neo4j_files:
                n, r = load_product_graph(session, nf)
                total_nodes += n
                total_rels  += r
    finally:
        driver.close()

    print("=" * 55)
    print(f"تمام شد. مجموع {total_nodes} node و {total_rels} رابطه در Neo4j ساخته شد.")
    print(f"می‌توانی در داشبورد ببینی: http://localhost:7474")
    print("=" * 55)


if __name__ == "__main__":
    main()