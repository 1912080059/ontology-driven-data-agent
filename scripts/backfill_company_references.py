"""Fill missing demo company references and add ordinary lookup indexes."""
import argparse
import re
import sys
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ontology_backend"))
from db_config import get_db_config  # noqa: E402
from seed_yuyi_db import SEEDS  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True)
    parser.add_argument("--apply", action="store_true", help="Write missing references and add ordinary indexes")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", args.database):
        raise ValueError("Invalid database identifier")

    cfg = {**get_db_config(), "database": args.database}
    conn = pymysql.connect(**cfg, charset="utf8mb4", autocommit=False)
    try:
        with conn.cursor() as cur:
            wanted = {row["id"]: row for row in SEEDS["company"]}
            cur.execute("SELECT id, legal_person_id, industry_id FROM company")
            existing = {row[0]: row[1:] for row in cur.fetchall()}
            missing_companies = sorted(set(wanted) - set(existing))
            if missing_companies:
                raise RuntimeError(f"Missing baseline companies: {missing_companies}")
            updates = [company_id for company_id, values in existing.items()
                       if company_id in wanted and (not values[0] or not values[1])]
            print(f"database={args.database} companies_needing_backfill={len(updates)} apply={args.apply}")
            if not args.apply:
                return

            for table in ("industry", "person"):
                for row in SEEDS[table]:
                    if table == "person" and row["id"] == "per001":
                        continue
                    if table == "industry" and row["id"] in {"ind001", "ind002"}:
                        continue
                    cur.execute(f"SELECT name FROM `{table}` WHERE id=%s", (row["id"],))
                    found = cur.fetchone()
                    if found and found[0] != row["name"]:
                        raise RuntimeError(f"Conflicting {table} id: {row['id']}")
                    if not found:
                        cur.execute(f"INSERT INTO `{table}` (id, name) VALUES (%s, %s)", (row["id"], row["name"]))

            for company_id in updates:
                row = wanted[company_id]
                cur.execute(
                    "UPDATE company SET legal_person_id=COALESCE(legal_person_id,%s), "
                    "industry_id=COALESCE(industry_id,%s) WHERE id=%s",
                    (row["legal_person_id"], row["industry_id"], company_id),
                )
            for field, parent in (("legal_person_id", "person"), ("industry_id", "industry")):
                cur.execute(
                    f"SELECT COUNT(*) FROM company c LEFT JOIN `{parent}` p ON c.`{field}`=p.id "
                    f"WHERE c.`{field}` IS NOT NULL AND p.id IS NULL"
                )
                if cur.fetchone()[0]:
                    raise RuntimeError(f"Orphan references remain in company.{field}")
            conn.commit()

            cur.execute(
                "SELECT column_name FROM information_schema.statistics "
                "WHERE table_schema=%s AND table_name='company' AND seq_in_index=1",
                (args.database,),
            )
            indexed = {row[0] for row in cur.fetchall()}
            for field in ("legal_person_id", "industry_id"):
                if field not in indexed:
                    cur.execute(f"ALTER TABLE company ADD INDEX `idx_{field}` (`{field}`)")
                    print(f"added_index=company.{field}")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()
