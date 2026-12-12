import json
import os
import random
import re
from typing import Dict, List, Set

from fipi_client import FipiClient, FipiTask
from generator import BASE_DIR, KNOWN_ZIDS, SLOT_SPECS, _passes_filter

DOCS_DIR = os.path.join(BASE_DIR, "docs")
DOCS_IMAGES_DIR = os.path.join(DOCS_DIR, "images")
BANK_JSON = os.path.join(DOCS_DIR, "bank.json")


def _task_to_dict(t: FipiTask) -> Dict:
    return {
        "qid": t.qid,
        "body_html": t.body_html,
        "variants_html": t.variants_html,
        "group_num": t.group_num,
        "zid": t.zid,
    }


def main():
    os.makedirs(DOCS_DIR, exist_ok=True)
    os.makedirs(DOCS_IMAGES_DIR, exist_ok=True)

    client = FipiClient()
    client.init_session()

    # 1. Discover & fetch practical blocks 1-5
    zids: Set[str] = set(KNOWN_ZIDS)
    for _ in range(3):
        _, ts = client.fetch_random_page(theme="3.3,1.2,7.5", qkind="ILI_STD_SHORT", pagesize=20)
        for t in ts:
            if t.zid:
                zids.add(t.zid)

    blocks: List[Dict] = []
    all_img_urls: Set[str] = set()

    for zid in sorted(zids):
        try:
            shared_html, shared_imgs, tasks = client.fetch_zid_group(zid)
        except Exception:
            continue
        if not shared_html or not tasks:
            continue
        by_num: Dict[str, List[Dict]] = {}
        for t in tasks:
            if t.group_num in (1, 2, 3, 4, 5):
                by_num.setdefault(str(t.group_num), []).append(_task_to_dict(t))
                all_img_urls.update(t.image_urls)
        if all(str(n) in by_num for n in (1, 2, 3, 4, 5)):
            all_img_urls.update(shared_imgs)
            blocks.append({
                "zid": zid,
                "shared_html": shared_html,
                "tasks": by_num,
            })
            print(f"Block {zid}: OK ({sum(len(v) for v in by_num.values())} tasks)")

    # 2. Fetch tasks for slots 6-25 (2 pages per theme/slot)
    slots: Dict[str, List[Dict]] = {}
    for spec in SLOT_SPECS:
        num = str(spec["num"])
        flt = spec.get("filter")
        themes = [th.strip() for th in spec["theme"].split(",") if th.strip()]
        seen_qids: Set[str] = set()
        pool: List[Dict] = []

        for th in themes[:3]:
            for _ in range(2):
                try:
                    _, tasks = client.fetch_random_page(theme=th, qkind=spec["qkind"], pagesize=15)
                except Exception:
                    continue
                for t in tasks:
                    if t.qid in seen_qids or t.group_num in (1, 2, 3, 4, 5):
                        continue
                    if _passes_filter(t, flt):
                        seen_qids.add(t.qid)
                        pool.append(_task_to_dict(t))
                        all_img_urls.update(t.image_urls)

        slots[num] = pool
        print(f"Slot {num} ({spec['label']}): {len(pool)} tasks")

    # 3. Download all referenced images
    print(f"Downloading {len(all_img_urls)} images...")
    for url in sorted(all_img_urls):
        try:
            client.download_image(url, DOCS_IMAGES_DIR)
        except Exception:
            pass

    with open(BANK_JSON, "w", encoding="utf-8") as f:
        json.dump({"blocks": blocks, "slots": slots}, f, ensure_ascii=False)

    size_kb = os.path.getsize(BANK_JSON) // 1024
    print(f"Done! bank.json size: {size_kb} KB, blocks: {len(blocks)}")


if __name__ == "__main__":
    main()
