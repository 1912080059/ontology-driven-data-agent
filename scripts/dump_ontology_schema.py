# -*- coding: utf-8 -*-
"""导出本体对象类 -> 表名 -> 列名清单，供人工编写 gold SQL 时查阅。"""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
onto = json.loads((ROOT / "ontology_backend" / "SupplyChain（供应链）.json").read_text(encoding="utf-8"))

lines = []
for obj in onto["object_types"]:
    cols = ", ".join(p["name"] for p in obj["data_properties"])
    lines.append(f'{obj["name"]} [{obj["data_source"]["name"]}]: {cols}')

lines.append("")
lines.append("=== 关系 ===")
id2name = {o["id"]: o["name"] for o in onto["object_types"]}
for rel in onto["relation_types"]:
    rule = rel["mapping_rules"][0]
    lines.append(
        f'{rel["name"]}: {id2name[rel["source_object_type_id"]]}.{rule["source_property"]["name"]}'
        f' -> {id2name[rel["target_object_type_id"]]}.{rule["target_property"]["name"]}'
    )

print("\n".join(lines))
