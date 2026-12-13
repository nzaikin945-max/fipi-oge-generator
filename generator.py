import argparse
import html as html_lib
import json
import os
import random
import re
from datetime import datetime
from typing import Callable, Dict, List, Optional, Set, Tuple

from fipi_client import FipiClient, FipiTask

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VARIANTS_DIR = os.path.join(BASE_DIR, "variants")
IMAGES_DIR = os.path.join(VARIANTS_DIR, "images")
HISTORY_FILE = os.path.join(BASE_DIR, "used_history.json")

# Pre-seeded with Variant 1 IDs so generated variants never repeat Variant 1
SEED_USED_QIDS = [
    "9C3565", "6FEB96", "9D29EC", "529A49", "98442B",
    "1FC3AA", "9DBC28", "5EC609", "7A8250", "84E3AC",
    "FADB4B", "A2285A", "0831D6", "B3AB64", "1D9426",
    "12F228", "BD132F", "19D522", "C467D2", "1A8DA9",
    "618AAB", "675547", "DBFCAE", "DFBC4D", "E55CD0",
]
SEED_USED_ZIDS = ["EAE764"]

# Known FIPI practical-oriented 1-5 group ZIDs (plus dynamic discovery)
KNOWN_ZIDS = [
    "EAE764", "87F592", "FAF602", "8B3332", "7B4E62",
    "B4B8A8", "D84068", "C204C5", "E6C60D", "8F41C4",
]

# Slot definitions for tasks 6-25
SLOT_SPECS: List[Dict] = [
    {"num": 6, "theme": "1.2,1.3", "qkind": "ILI_STD_SHORT", "label": "Числа и вычисления"},
    {"num": 7, "theme": "6.1", "qkind": "ILI_STD_SELECTONE,ILI_STD_SHORT", "label": "Координатная прямая"},
    {"num": 8, "theme": "2.2,2.4,2.5", "qkind": "ILI_STD_SHORT", "label": "Алгебраические выражения"},
    {"num": 9, "theme": "3.1", "qkind": "ILI_STD_SHORT", "label": "Уравнения"},
    {"num": 10, "theme": "8.2", "qkind": "ILI_STD_SHORT", "label": "Вероятность"},
    {"num": 11, "theme": "5.1", "qkind": "ILI_EXT_ACCORD,ILI_STD_SELECTONE", "label": "Графики функций"},
    {"num": 12, "theme": "2.1", "qkind": "ILI_STD_SHORT", "label": "Расчёты по формулам"},
    {"num": 13, "theme": "3.2", "qkind": "ILI_STD_SELECTONE,ILI_STD_SHORT", "label": "Неравенства"},
    {"num": 14, "theme": "4.1,4.2", "qkind": "ILI_STD_SHORT", "label": "Прогрессии"},
    {"num": 15, "theme": "7.2", "qkind": "ILI_STD_SHORT", "label": "Треугольники"},
    {"num": 16, "theme": "7.4", "qkind": "ILI_STD_SHORT", "label": "Окружность и круг"},
    {"num": 17, "theme": "7.3,7.5", "qkind": "ILI_STD_SHORT", "label": "Четырёхугольники и площади"},
    {"num": 18, "theme": "6.2,7.5", "qkind": "ILI_STD_SHORT", "label": "Фигуры на квадратной решётке", "filter": "grid"},
    {"num": 19, "theme": "7", "qkind": "ILI_STD_SELECTN", "label": "Анализ геометрических высказываний"},
    {"num": 20, "theme": "2.3,2.4,3.1,3.2", "qkind": "ILI_STD_FULL", "label": "Часть 2: алгебра"},
    {"num": 21, "theme": "3.3", "qkind": "ILI_STD_FULL", "label": "Часть 2: текстовая задача"},
    {"num": 22, "theme": "5.1", "qkind": "ILI_STD_FULL", "label": "Часть 2: график функции"},
    {"num": 23, "theme": "7.2,7.3,7.4", "qkind": "ILI_STD_FULL", "label": "Часть 2: геометрия (вычисление)", "filter": "no_prove"},
    {"num": 24, "theme": "7.1,7.2,7.3,7.4", "qkind": "ILI_STD_FULL", "label": "Часть 2: геометрия (доказательство)", "filter": "prove"},
    {"num": 25, "theme": "7.2,7.3,7.4,7.5", "qkind": "ILI_STD_FULL", "label": "Часть 2: геометрия (повыш. сложность)", "filter": "no_prove"},
]


def load_history() -> Dict:
    if os.path.exists(HISTORY_FILE):
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {
        "used_qids": list(SEED_USED_QIDS),
        "used_zids": list(SEED_USED_ZIDS),
        "variants": [],
    }


def save_history(history: Dict) -> None:
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)


def reset_history() -> None:
    history = {"used_qids": [], "used_zids": [], "variants": []}
    save_history(history)


def _passes_filter(task: FipiTask, flt: Optional[str]) -> bool:
    if not flt:
        return True
    txt = re.sub(r"<[^>]+>", " ", task.body_html).lower()
    if flt == "grid":
        return "клетч" in txt or "клетки" in txt
    if flt == "prove":
        return "докажите" in txt
    if flt == "no_prove":
        return "докажите" not in txt
    return True


def _discover_zids(client: FipiClient) -> List[str]:
    found: Set[str] = set(KNOWN_ZIDS)
    for _ in range(3):
        _, tasks = client.fetch_random_page(theme="3.3,1.2,7.5", qkind="ILI_STD_SHORT", pagesize=20)
        for t in tasks:
            if t.zid:
                found.add(t.zid)
    return list(found)


def _pick_practical_block(
    client: FipiClient,
    used_zids: Set[str],
    used_qids: Set[str],
) -> Tuple[str, str, List[str], Dict[int, FipiTask]]:
    candidates = _discover_zids(client)
    random.shuffle(candidates)
    unused_candidates = [z for z in candidates if z not in used_zids]
    ordered = unused_candidates + [z for z in candidates if z in used_zids]

    for zid in ordered:
        shared_html, shared_imgs, tasks = client.fetch_zid_group(zid)
        if not shared_html or not tasks:
            continue
        by_num: Dict[int, List[FipiTask]] = {}
        for t in tasks:
            if t.group_num in (1, 2, 3, 4, 5):
                by_num.setdefault(t.group_num, []).append(t)
        if all(n in by_num for n in (1, 2, 3, 4, 5)):
            picked: Dict[int, FipiTask] = {}
            for n in (1, 2, 3, 4, 5):
                pool = [t for t in by_num[n] if t.qid not in used_qids] or by_num[n]
                picked[n] = random.choice(pool)
            return zid, shared_html, shared_imgs, picked

    raise RuntimeError("Не удалось подобрать блок заданий 1–5 с сайта ФИПИ.")


def _pick_slot_task(
    client: FipiClient,
    spec: Dict,
    used_qids: Set[str],
    max_attempts: int = 8,
) -> FipiTask:
    flt = spec.get("filter")
    fallback: Optional[FipiTask] = None

    themes = [th.strip() for th in spec["theme"].split(",") if th.strip()]

    for _ in range(max_attempts):
        chosen_theme = random.choice(themes)
        _, tasks = client.fetch_random_page(
            theme=chosen_theme,
            qkind=spec["qkind"],
            pagesize=15,
        )
        if not tasks:
            continue
        random.shuffle(tasks)
        for t in tasks:
            if t.qid in used_qids:
                continue
            # Avoid picking 1-5 practical tasks for slots 6-19
            if t.group_num in (1, 2, 3, 4, 5):
                continue
            if _passes_filter(t, flt):
                return t
            if fallback is None and not t.group_num:
                fallback = t

    if fallback is not None:
        return fallback
    raise RuntimeError(f"Не удалось подобрать задание №{spec['num']} ({spec['label']}).")


def generate_variant(
    avoid_repeats: bool = True,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Dict:
    os.makedirs(VARIANTS_DIR, exist_ok=True)
    os.makedirs(IMAGES_DIR, exist_ok=True)

    history = load_history()
    used_qids: Set[str] = set(history.get("used_qids", [])) if avoid_repeats else set()
    used_zids: Set[str] = set(history.get("used_zids", [])) if avoid_repeats else set()

    client = FipiClient()
    if progress_cb:
        progress_cb("Подключение к Открытому банку ФИПИ...")
    client.init_session()

    if progress_cb:
        progress_cb("Подбор практико-ориентированного блока (задания 1–5)...")
    zid, shared_html, shared_imgs, block_tasks = _pick_practical_block(client, used_zids, used_qids)

    all_tasks: Dict[int, FipiTask] = dict(block_tasks)
    for t in block_tasks.values():
        used_qids.add(t.qid)

    for spec in SLOT_SPECS:
        num = spec["num"]
        if progress_cb:
            progress_cb(f"Подбор задания №{num} ({spec['label']})...")
        task = _pick_slot_task(client, spec, used_qids)
        all_tasks[num] = task
        used_qids.add(task.qid)

    # Download all images locally
    if progress_cb:
        progress_cb("Загрузка рисунков и графиков ФИПИ...")
    for url in shared_imgs:
        try:
            client.download_image(url, IMAGES_DIR)
        except Exception:
            pass
    for t in all_tasks.values():
        for url in t.image_urls:
            try:
                client.download_image(url, IMAGES_DIR)
            except Exception:
                pass

    # Determine next variant number
    existing_nums = [
        int(m.group(1))
        for fn in os.listdir(VARIANTS_DIR)
        for m in [re.match(r"variant_(\d+)\.html$", fn)]
        if m
    ]
    next_num = (max(existing_nums) + 1) if existing_nums else 1
    filename = f"variant_{next_num}.html"
    out_path = os.path.join(VARIANTS_DIR, filename)

    html_doc = render_variant_html(next_num, zid, shared_html, all_tasks)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html_doc)

    # Update history
    if avoid_repeats:
        history["used_qids"] = sorted(used_qids)
        history["used_zids"] = sorted(used_zids | {zid})
    meta = {
        "variant_num": next_num,
        "filename": filename,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "zid": zid,
        "qids": {str(k): all_tasks[k].qid for k in range(1, 26)},
    }
    history.setdefault("variants", []).append(meta)
    save_history(history)

    if progress_cb:
        progress_cb(f"Готово! Создан {filename}")
    return meta


def render_reference_materials() -> str:
    """Official OGE Mathematics reference materials (Алгебра и Геометрия)."""
    tens = range(1, 10)
    units = range(0, 10)
    rows = []
    for d in tens:
        cells = "".join(f"<td>{(d * 10 + u) ** 2}</td>" for u in units)
        rows.append(f"<tr><th>{d}</th>{cells}</tr>")
    sq_table = (
        '<table class="ref-sq-table">'
        '<tr><th rowspan="2">Десятки</th><th colspan="10">Единицы</th></tr>'
        '<tr>' + "".join(f"<th>{u}</th>" for u in units) + "</tr>"
        + "".join(rows)
        + "</table>"
    )

    return f"""
    <div class="ref-materials">
      <h2>СПРАВОЧНЫЕ МАТЕРИАЛЫ</h2>
      <div class="ref-grid">
        <div class="ref-col">
          <h3>Алгебра</h3>
          <ul>
            <li>Формула корней квадратного уравнения <math><mi>a</mi><msup><mi>x</mi><mn>2</mn></msup><mo>+</mo><mi>b</mi><mi>x</mi><mo>+</mo><mi>c</mi><mo>=</mo><mn>0</mn></math>:
              <div class="ref-formula">
                <math display="block"><mi>x</mi><mo>=</mo><mfrac><mrow><mo>−</mo><mi>b</mi><mo>±</mo><msqrt><mi>D</mi></msqrt></mrow><mrow><mn>2</mn><mi>a</mi></mrow></mfrac></math>, где <math><mi>D</mi><mo>=</mo><msup><mi>b</mi><mn>2</mn></msup><mo>−</mo><mn>4</mn><mi>a</mi><mi>c</mi></math>.
              </div>
            </li>
            <li>Если квадратный трёхчлен <math><mi>a</mi><msup><mi>x</mi><mn>2</mn></msup><mo>+</mo><mi>b</mi><mi>x</mi><mo>+</mo><mi>c</mi></math> имеет два корня <math><msub><mi>x</mi><mn>1</mn></msub></math> и <math><msub><mi>x</mi><mn>2</mn></msub></math>, то
              <math display="block"><mi>a</mi><msup><mi>x</mi><mn>2</mn></msup><mo>+</mo><mi>b</mi><mi>x</mi><mo>+</mo><mi>c</mi><mo>=</mo><mi>a</mi><mo>(</mo><mi>x</mi><mo>−</mo><msub><mi>x</mi><mn>1</mn></msub><mo>)</mo><mo>(</mo><mi>x</mi><mo>−</mo><msub><mi>x</mi><mn>2</mn></msub><mo>)</mo></math>.
            </li>
            <li>Формула <math><mi>n</mi></math>-го члена арифметической прогрессии (<math><msub><mi>a</mi><mi>n</mi></msub></math>), первый член которой равен <math><msub><mi>a</mi><mn>1</mn></msub></math> и разность равна <math><mi>d</mi></math>:
              <math display="block"><msub><mi>a</mi><mi>n</mi></msub><mo>=</mo><msub><mi>a</mi><mn>1</mn></msub><mo>+</mo><mi>d</mi><mo>(</mo><mi>n</mi><mo>−</mo><mn>1</mn><mo>)</mo></math>.
            </li>
            <li>Формула суммы первых <math><mi>n</mi></math> членов арифметической прогрессии:
              <math display="block"><msub><mi>S</mi><mi>n</mi></msub><mo>=</mo><mfrac><mrow><mo>(</mo><msub><mi>a</mi><mn>1</mn></msub><mo>+</mo><msub><mi>a</mi><mi>n</mi></msub><mo>)</mo><mi>n</mi></mrow><mn>2</mn></mfrac></math>.
            </li>
            <li>Формула <math><mi>n</mi></math>-го члена геометрической прогрессии (<math><msub><mi>b</mi><mi>n</mi></msub></math>), первый член которой равен <math><msub><mi>b</mi><mn>1</mn></msub></math>, а знаменатель равен <math><mi>q</mi></math>:
              <math display="block"><msub><mi>b</mi><mi>n</mi></msub><mo>=</mo><msub><mi>b</mi><mn>1</mn></msub><mo>⋅</mo><msup><mi>q</mi><mrow><mi>n</mi><mo>−</mo><mn>1</mn></mrow></msup></math>.
            </li>
            <li>Формула суммы первых <math><mi>n</mi></math> членов геометрической прогрессии:
              <math display="block"><msub><mi>S</mi><mi>n</mi></msub><mo>=</mo><mfrac><mrow><mo>(</mo><msup><mi>q</mi><mi>n</mi></msup><mo>−</mo><mn>1</mn><mo>)</mo><msub><mi>b</mi><mn>1</mn></msub></mrow><mrow><mi>q</mi><mo>−</mo><mn>1</mn></mrow></mfrac></math>.
            </li>
          </ul>
          <div class="ref-sub">Таблица квадратов двузначных чисел</div>
          {sq_table}
        </div>

        <div class="ref-col">
          <h3>Геометрия</h3>
          <ul>
            <li>Средняя линия треугольника параллельна одной из его сторон и равна половине этой стороны.</li>
            <li>Средняя линия трапеции параллельна основаниям и равна их полусумме.</li>
            <li>Радиус окружности, описанной около правильного треугольника со стороной <math><mi>a</mi></math>: <math><mi>R</mi><mo>=</mo><mfrac><msqrt><mn>3</mn></msqrt><mn>3</mn></mfrac><mi>a</mi></math>.</li>
            <li>Радиус окружности, вписанной в правильный треугольник со стороной <math><mi>a</mi></math>: <math><mi>r</mi><mo>=</mo><mfrac><msqrt><mn>3</mn></msqrt><mn>6</mn></mfrac><mi>a</mi></math>.</li>
            <li>Длина окружности радиуса <math><mi>R</mi></math>: <math><mi>C</mi><mo>=</mo><mn>2</mn><mi>π</mi><mi>R</mi></math>. Площадь круга радиуса <math><mi>R</mi></math>: <math><mi>S</mi><mo>=</mo><mi>π</mi><msup><mi>R</mi><mn>2</mn></msup></math>.</li>
            <li>Площадь параллелограмма: <math><mi>S</mi><mo>=</mo><mi>a</mi><mi>h</mi></math>, или <math><mi>S</mi><mo>=</mo><mi>a</mi><mi>b</mi><mi>sin</mi><mi>γ</mi></math>.</li>
            <li>Площадь треугольника: <math><mi>S</mi><mo>=</mo><mfrac><mn>1</mn><mn>2</mn></mfrac><mi>a</mi><mi>h</mi></math>, или <math><mi>S</mi><mo>=</mo><mfrac><mn>1</mn><mn>2</mn></mfrac><mi>a</mi><mi>b</mi><mi>sin</mi><mi>γ</mi></math>.</li>
            <li>Площадь трапеции: <math><mi>S</mi><mo>=</mo><mfrac><mrow><mi>a</mi><mo>+</mo><mi>b</mi></mrow><mn>2</mn></mfrac><mo>⋅</mo><mi>h</mi></math>.</li>
            <li>Площадь ромба: <math><mi>S</mi><mo>=</mo><mfrac><mn>1</mn><mn>2</mn></mfrac><msub><mi>d</mi><mn>1</mn></msub><msub><mi>d</mi><mn>2</mn></msub></math>.</li>
            <li>Прямоугольный треугольник с катетами <math><mi>a</mi><mo>,</mo><mi>b</mi></math> и гипотенузой <math><mi>c</mi></math>:
              <math><msup><mi>a</mi><mn>2</mn></msup><mo>+</mo><msup><mi>b</mi><mn>2</mn></msup><mo>=</mo><msup><mi>c</mi><mn>2</mn></msup></math>;
              <math><mi>sin</mi><mi>α</mi><mo>=</mo><mfrac><mi>a</mi><mi>c</mi></mfrac></math>,
              <math><mi>cos</mi><mi>α</mi><mo>=</mo><mfrac><mi>b</mi><mi>c</mi></mfrac></math>,
              <math><mi>tg</mi><mi>α</mi><mo>=</mo><mfrac><mi>a</mi><mi>b</mi></mfrac></math>.
            </li>
            <li>Теорема синусов: <math><mfrac><mi>a</mi><mrow><mi>sin</mi><mi>A</mi></mrow></mfrac><mo>=</mo><mfrac><mi>b</mi><mrow><mi>sin</mi><mi>B</mi></mrow></mfrac><mo>=</mo><mfrac><mi>c</mi><mrow><mi>sin</mi><mi>C</mi></mrow></mfrac><mo>=</mo><mn>2</mn><mi>R</mi></math>.</li>
            <li>Теорема косинусов: <math><msup><mi>a</mi><mn>2</mn></msup><mo>=</mo><msup><mi>b</mi><mn>2</mn></msup><mo>+</mo><msup><mi>c</mi><mn>2</mn></msup><mo>−</mo><mn>2</mn><mi>b</mi><mi>c</mi><mi>cos</mi><mi>A</mi></math>.</li>
          </ul>
          <div class="ref-sub">Значения тригонометрических функций</div>
          <table class="ref-trig-table">
            <tr><th><i>&alpha;</i></th><th>30&deg;</th><th>45&deg;</th><th>60&deg;</th></tr>
            <tr><th>sin <i>&alpha;</i></th><td><math><mfrac><mn>1</mn><mn>2</mn></mfrac></math></td><td><math><mfrac><msqrt><mn>2</mn></msqrt><mn>2</mn></mfrac></math></td><td><math><mfrac><msqrt><mn>3</mn></msqrt><mn>2</mn></mfrac></math></td></tr>
            <tr><th>cos <i>&alpha;</i></th><td><math><mfrac><msqrt><mn>3</mn></msqrt><mn>2</mn></mfrac></math></td><td><math><mfrac><msqrt><mn>2</mn></msqrt><mn>2</mn></mfrac></math></td><td><math><mfrac><mn>1</mn><mn>2</mn></mfrac></math></td></tr>
            <tr><th>tg <i>&alpha;</i></th><td><math><mfrac><msqrt><mn>3</mn></msqrt><mn>3</mn></mfrac></math></td><td>1</td><td><math><msqrt><mn>3</mn></msqrt></math></td></tr>
          </table>
        </div>
      </div>
    </div>"""


def render_variant_html(
    variant_num: int,
    zid: str,
    shared_html: str,
    tasks: Dict[int, FipiTask],
) -> str:
    def render_task_block(num: int, is_part2: bool = False) -> str:
        t = tasks[num]
        variants_part = f'<div class="variants-block">{t.variants_html}</div>' if t.variants_html else ""
        answer_line = "" if is_part2 else '<div class="answer-line">Ответ: <span class="answer-box"></span></div>'
        return f"""
        <div class="task" data-qid="{html_lib.escape(t.qid)}" data-guid="{html_lib.escape(t.guid)}" data-qkind="{html_lib.escape(t.qkind_code)}" data-cboxes="{t.checkbox_count}">
          <div class="task-head">
            <div><span class="task-num">{num}</span></div>
            <span class="fipi-id">ФИПИ ID: {html_lib.escape(t.qid)}</span>
          </div>
          <div class="task-body">{t.body_html}</div>
          {variants_part}
          {answer_line}
        </div>"""

    part1_html = "\n".join(render_task_block(n, is_part2=False) for n in range(1, 20))
    part2_html = "\n".join(render_task_block(n, is_part2=True) for n in range(20, 26))

    # Re-insert shared_html before task 1
    tasks_1_5_html = "\n".join(render_task_block(n, is_part2=False) for n in range(1, 6))
    tasks_6_19_html = "\n".join(render_task_block(n, is_part2=False) for n in range(6, 20))

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>ОГЭ 2027. Математика. Вариант № {variant_num} (ФИПИ)</title>
  <style>
    :root {{
      --ink: #111827;
      --muted: #4b5563;
      --border: #1f2937;
      --line: #d1d5db;
      --bg-soft: #f9fafb;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 24px 16px 48px;
      background: #e5e7eb;
      color: var(--ink);
      font-family: "Times New Roman", Times, Georgia, serif;
      font-size: 16px;
      line-height: 1.48;
    }}
    .toolbar {{
      max-width: 820px;
      margin: 0 auto 14px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-family: system-ui, -apple-system, sans-serif;
      font-size: 13px;
    }}
    .toolbar button {{
      background: #111827;
      color: #fff;
      border: none;
      padding: 8px 14px;
      border-radius: 6px;
      cursor: pointer;
    }}
    .page {{
      max-width: 820px;
      margin: 0 auto;
      background: #fff;
      padding: 40px 48px;
      box-shadow: 0 4px 18px rgba(0,0,0,0.08);
    }}
    .header-box {{
      border: 2px solid var(--border);
      padding: 14px 18px;
      text-align: center;
      margin-bottom: 18px;
    }}
    .header-box .sub {{
      font-size: 13px;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--muted);
      margin-bottom: 4px;
    }}
    .header-box h1 {{ margin: 0; font-size: 22px; }}
    .header-box .variant-meta {{ margin-top: 6px; font-size: 15px; font-weight: bold; }}
    .instructions {{
      border: 1px solid var(--border);
      padding: 14px 18px;
      margin-bottom: 24px;
      font-size: 14.5px;
      background: var(--bg-soft);
    }}
    .instructions h2 {{ margin: 0 0 8px; font-size: 16px; text-align: center; }}
    .instructions p {{ margin: 0 0 8px; text-align: justify; }}
    .instructions p:last-child {{ margin-bottom: 0; }}
    .part-title {{
      text-align: center;
      font-size: 18px;
      font-weight: bold;
      margin: 26px 0 8px;
      padding-top: 10px;
      border-top: 2px solid var(--border);
      text-transform: uppercase;
    }}
    .part-note {{ font-style: italic; font-size: 14px; margin-bottom: 18px; text-align: justify; }}
    .context-block {{
      border-left: 3px solid var(--border);
      padding: 10px 14px;
      margin-bottom: 18px;
      background: #fcfcfd;
    }}
    .context-block img {{ max-width: 100%; height: auto; display: block; margin: 10px auto; }}
    .task {{
      margin-bottom: 20px;
      padding-bottom: 14px;
      border-bottom: 1px dashed var(--line);
      break-inside: avoid;
    }}
    .task-head {{ display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 6px; }}
    .task-num {{
      display: inline-block;
      border: 1.5px solid var(--border);
      padding: 1px 8px;
      font-weight: bold;
      font-size: 15px;
    }}
    .fipi-id {{ font-family: ui-monospace, monospace; font-size: 11.5px; color: #6b7280; }}
    .task-body img, .variants-block img {{ max-width: 100%; height: auto; }}
    .task-body table, .variants-block table {{
      border-collapse: collapse;
      margin: 8px 0;
    }}
    .task-body td, .task-body th {{
      padding: 4px 8px;
    }}
    .variants-block {{ margin-top: 8px; }}
    .variants-block td {{ padding: 4px 6px; vertical-align: middle; }}
    .blank-cell {{
      display: inline-block;
      min-width: 36px;
      border: 1px solid var(--border);
      height: 22px;
      margin: 0 4px;
    }}
    .answer-line {{ margin-top: 10px; font-size: 15px; }}
    .answer-box {{
      display: inline-block;
      min-width: 150px;
      border-bottom: 1.5px solid var(--border);
      height: 18px;
      margin-left: 6px;
    }}
    .ref-materials {{
      border: 1.5px solid var(--border);
      padding: 16px 20px;
      margin-bottom: 24px;
      background: #fff;
      font-size: 13.5px;
      page-break-after: always;
    }}
    .ref-materials h2 {{
      margin: 0 0 12px;
      text-align: center;
      font-size: 16px;
      letter-spacing: 0.04em;
    }}
    .ref-grid {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 18px;
    }}
    .ref-col h3 {{
      margin: 0 0 8px;
      font-size: 14.5px;
      border-bottom: 1px solid var(--line);
      padding-bottom: 3px;
    }}
    .ref-col ul {{
      margin: 0 0 10px;
      padding-left: 16px;
    }}
    .ref-col li {{
      margin-bottom: 6px;
    }}
    .ref-sub {{
      font-weight: bold;
      margin: 8px 0 6px;
      text-align: center;
      font-size: 13px;
    }}
    .ref-sq-table, .ref-trig-table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 11.5px;
      text-align: center;
    }}
    .ref-sq-table th, .ref-sq-table td,
    .ref-trig-table th, .ref-trig-table td {{
      border: 1px solid var(--border);
      padding: 2px 4px;
    }}
    .ref-sq-table th, .ref-trig-table th {{
      background: var(--bg-soft);
    }}
    @media (max-width: 700px) {{
      .ref-grid {{ grid-template-columns: 1fr; }}
    }}
    @media print {{
      body {{ background: #fff; padding: 0; }}
      .toolbar {{ display: none; }}
      .page {{ box-shadow: none; margin: 0; padding: 18mm; max-width: none; }}
    }}
  </style>
</head>
<body>
  <div class="toolbar">
    <span>Источник: Открытый банк заданий ОГЭ ФИПИ (Блок {html_lib.escape(zid)})</span>
    <button onclick="window.print()">Печать / Сохранить в PDF</button>
  </div>
  <div class="page">
    <div class="header-box">
      <div class="sub">Основной государственный экзамен по МАТЕМАТИКЕ</div>
      <h1>КОНТРОЛЬНЫЕ ИЗМЕРИТЕЛЬНЫЕ МАТЕРИАЛЫ</h1>
      <div class="variant-meta">9 класс &bull; Вариант № {variant_num} (ФИПИ)</div>
    </div>
    <div class="instructions">
      <h2>Инструкция по выполнению работы</h2>
      <p>Экзаменационная работа состоит из двух частей, включающих в себя 25 заданий. Часть 1 содержит 19 заданий, часть 2 содержит 6 заданий с развёрнутым ответом.</p>
      <p>На выполнение экзаменационной работы по математике отводится 3 часа 55 минут (235 минут).</p>
      <p>Ответы к заданиям 7 и 13 запишите в бланк ответов № 1 в виде одной цифры, которая соответствует номеру правильного ответа. Для остальных заданий части 1 ответом является число или последовательность цифр. Если в ответе получена обыкновенная дробь, обратите её в десятичную.</p>
      <p>Решения заданий части 2 и ответы к ним запишите на бланке ответов № 2. Задания можно выполнять в любом порядке. Текст задания переписывать не надо, необходимо только указать его номер.</p>
    </div>

    {render_reference_materials()}

    <div class="part-title">Часть 1</div>
    <div class="part-note">
      Ответами к заданиям 1–19 являются число или последовательность цифр, которые следует записать в БЛАНК ОТВЕТОВ № 1.
    </div>

    <div class="context-block">{shared_html}</div>
    {tasks_1_5_html}
    {tasks_6_19_html}

    <div class="part-title">Часть 2</div>
    <div class="part-note">
      При выполнении заданий 20–25 используйте БЛАНК ОТВЕТОВ № 2. Сначала укажите номер задания, а затем запишите его решение и ответ.
    </div>
    {part2_html}
  </div>
</body>
</html>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Генератор вариантов ОГЭ по математике из банка ФИПИ")
    parser.add_argument("--reset", action="store_true", help="Сбросить историю использованных заданий")
    parser.add_argument("--allow-repeats", action="store_true", help="Разрешить повторение заданий")
    args = parser.parse_args()

    if args.reset:
        reset_history()
        print("История использованных заданий сброшена.")
    else:
        meta = generate_variant(avoid_repeats=not args.allow_repeats, progress_cb=print)
        print(f"Вариант №{meta['variant_num']} сохранён: {os.path.join(VARIANTS_DIR, meta['filename'])}")
