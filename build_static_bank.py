import html as html_lib
import itertools
import json
import math
import os
import re
import shutil
import xml.etree.ElementTree as ET
from decimal import Decimal
from fractions import Fraction
from typing import Callable, Dict, List, Optional, Set, Tuple

from fipi_client import FipiClient, FipiTask
from generator import BASE_DIR, KNOWN_ZIDS, SLOT_SPECS, _passes_filter

DOCS_DIR = os.path.join(BASE_DIR, "docs")
DOCS_IMAGES_DIR = os.path.join(DOCS_DIR, "images")
BANK_JSON = os.path.join(DOCS_DIR, "bank.json")

# Verified answers for practical blocks 1-5: {zid: {qid: (oge_slot_1_to_5, answer)}}
VERIFIED_BLOCK_ANSWERS: Dict[str, Dict[str, Tuple[str, str]]] = {
    "EAE764": {
        "9C3565": ("1", "412"),
        "6FEB96": ("2", "63"),
        "9D29EC": ("3", "45"),
        "529A49": ("4", "150"),
        "98442B": ("5", "1358"),
    },
    "87F592": {
        "01FD9F": ("1", "265"),
        "697817": ("2", "132,5"),
        "B206B6": ("3", "677,7"),
        "8BA9C6": ("4", "15,8"),
        "6CF394": ("5", "2,7"),
    },
}

# Guaranteed verified seed QIDs per Part 1 slot (from Variant 1 & Variant 2)
SEED_SHORT_ANSWERS: Dict[str, List[Tuple[str, str]]] = {
    "6": [("1FC3AA", "-1,05"), ("83F40D", "2")],
    "8": [("5EC609", "8"), ("AFA7F5", "15")],
    "9": [("7A8250", "6"), ("C9BA83", "-3,5")],
    "10": [("84E3AC", "0,5"), ("145313", "0,25")],
    "12": [("A2285A", "62500"), ("E98BF1", "9")],
    "14": [("B3AB64", "7"), ("74EAF8", "60")],
    "15": [("1D9426", "14"), ("8582E2", "217")],
    "16": [("12F228", "53"), ("3816E1", "12")],
    "17": [("BD132F", "27"), ("8F7CEA", "5,5")],
    "18": [("19D522", "3"), ("07C968", "3"), ("F7FF65", "6"), ("F3D7EA", "8")],
}


def _task_to_dict(t: FipiTask, answer: Optional[str]) -> Dict:
    return {
        "qid": t.qid,
        "guid": t.guid,
        "qkind": t.qkind_code,
        "body_html": t.body_html,
        "variants_html": t.variants_html,
        "group_num": t.group_num,
        "zid": t.zid,
        "answer": answer,
    }


def _plain_text(fragment: str) -> str:
    txt = re.sub(r"<math.*?</math>", lambda m: " " + _mathml_to_text(m.group(0)) + " ", fragment, flags=re.S)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = html_lib.unescape(txt).replace("\xa0", " ").replace("−", "-").replace("–", "-")
    return re.sub(r"\s+", " ", txt).strip()


def _mathml_to_text(math_xml: str) -> str:
    """Convert FIPI MathML fragment into an evaluable/readable ASCII math string."""
    cleaned = re.sub(r"xmlns(?::\w+)?=['\"][^'\"]*['\"]", "", math_xml)
    cleaned = html_lib.unescape(cleaned)
    try:
        root = ET.fromstring(cleaned)
    except ET.ParseError:
        return re.sub(r"<[^>]+>", "", cleaned)

    def walk(node: ET.Element) -> str:
        tag = node.tag.split("}")[-1].lower()
        if tag in ("math", "mstyle", "semantics", "mrow", "mpadded", "phantom"):
            parts = [walk(ch) for ch in node]
            # Insert implicit multiplication between adjacent factors where appropriate
            out = ""
            for p in parts:
                if not p:
                    continue
                if out and (
                    (out[-1].isdigit() or out[-1] == ")")
                    and (p[0].isalpha() or p[0] == "(")
                ):
                    out += "*" + p
                elif out and out[-1].isalpha() and (p[0] == "(" or (p[0].isalpha() and len(p) == 1)):
                    out += "*" + p
                else:
                    out += p
            return out
        if tag == "annotation":
            return ""
        if tag == "mfrac":
            ch = list(node)
            if len(ch) >= 2:
                return f"(({walk(ch[0])})/({walk(ch[1])}))"
        if tag == "msup":
            ch = list(node)
            if len(ch) >= 2:
                return f"(({walk(ch[0])})**({walk(ch[1])}))"
        if tag == "msub":
            ch = list(node)
            if len(ch) >= 2:
                return f"{walk(ch[0])}_{walk(ch[1])}"
        if tag == "msqrt":
            inner = "".join(walk(ch) for ch in node)
            return f"sqrt({inner})"
        if tag in ("mn", "mi", "mo", "mtext"):
            t = (node.text or "").strip()
            t = (
                t.replace("\u2212", "-")
                .replace("\u2013", "-")
                .replace("\u22c5", "*")
                .replace("\u00d7", "*")
                .replace(":", "/")
                .replace(",", ".")
            )
            if t in ("\u2009", "\u200a", "\u2004", "\xa0"):
                return ""
            return t
        return "".join(walk(ch) for ch in node)

    return walk(root)


def _format_num(val: Fraction | float | int | Decimal) -> str:
    if isinstance(val, Fraction):
        if val.denominator == 1:
            return str(val.numerator)
        # Convert terminating decimal cleanly
        d = Decimal(val.numerator) / Decimal(val.denominator)
        s = format(d.normalize(), "f")
    elif isinstance(val, Decimal):
        s = format(val.normalize(), "f")
    else:
        if abs(val - round(val)) < 1e-9:
            return str(int(round(val)))
        s = f"{val:.6f}".rstrip("0").rstrip(".")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    if s == "-0":
        s = "0"
    return s.replace(".", ",")


def _safe_eval_fraction(expr: str, env: Optional[Dict[str, Fraction]] = None) -> Optional[Fraction]:
    expr = expr.strip().replace(",", ".")
    if not expr:
        return None
    env = env or {}
    # Replace sqrt(...) carefully if integer square
    def eval_sqrt(m: re.Match) -> str:
        inner = m.group(1)
        sub = _safe_eval_fraction(inner, env)
        if sub is None or sub < 0:
            raise ValueError("bad sqrt")
        num_r = math.isqrt(sub.numerator)
        den_r = math.isqrt(sub.denominator)
        if num_r * num_r == sub.numerator and den_r * den_r == sub.denominator:
            return f"Fraction({num_r},{den_r})"
        return str(math.sqrt(float(sub)))

    # Normalize decimal literals to Fraction('...')
    tokens_done = re.sub(r"\bsqrt\(([^()]+)\)", eval_sqrt, expr)
    tokens_done = re.sub(r"(?<![A-Za-z_0-9.])(\d+\.\d+|\d+)(?![A-Za-z_0-9.])", r"Fraction('\1')", tokens_done)
    allowed = {"Fraction": Fraction, "abs": abs}
    allowed.update(env)
    try:
        res = eval(tokens_done, {"__builtins__": {}}, allowed)
        if isinstance(res, Fraction):
            return res
        if isinstance(res, (int, float)):
            return Fraction(str(round(res, 9)))
    except Exception:
        return None
    return None


def _candidates_slot_6(t: FipiTask) -> List[str]:
    maths = re.findall(r"<math.*?</math>", t.body_html, re.S)
    if not maths:
        return []
    expr = _mathml_to_text(maths[0])
    val = _safe_eval_fraction(expr)
    if val is not None:
        return [_format_num(val)]
    return []


def _candidates_slot_8(t: FipiTask) -> List[str]:
    maths = re.findall(r"<math.*?</math>", t.body_html, re.S)
    if not maths:
        return []
    expr = _mathml_to_text(maths[0])
    plain = _plain_text(t.body_html)
    env: Dict[str, Fraction] = {}
    for m in re.finditer(r"\b([a-zA-Z])\s*=\s*(-?\d+(?:[.,]\d+)?)", plain):
        env[m.group(1)] = Fraction(m.group(2).replace(",", "."))
    if not env:
        return []
    val = _safe_eval_fraction(expr, env)
    if val is not None:
        return [_format_num(val)]
    # Fallback float eval for irrational intermediate expressions like sqrt(4*x^2 / y^6) or sqrt(a)*sqrt(b)
    try:
        py_expr = expr.replace("**", "**")
        f_env = {k: float(v) for k, v in env.items()}
        f_env["sqrt"] = math.sqrt
        res = eval(py_expr, {"__builtins__": {}}, f_env)
        if isinstance(res, (int, float)) and math.isfinite(res):
            return [_format_num(res)]
    except Exception:
        pass
    return []


def _candidates_slot_9(t: FipiTask) -> List[str]:
    maths = re.findall(r"<math.*?</math>", t.body_html, re.S)
    if not maths:
        return []
    eq = _mathml_to_text(maths[0])
    if "=" not in eq:
        return []
    lhs, rhs = eq.split("=", 1)
    plain = _plain_text(t.body_html).lower()

    # Check variable name (usually x)
    var_m = re.search(r"\b([a-z])\b", eq)
    var = var_m.group(1) if var_m else "x"

    def eval_at(val: float) -> float:
        return float(eval(f"({lhs})-({rhs})", {"__builtins__": {}}, {var: val, "sqrt": math.sqrt}))

    # Quadratic probe using 3 points f(0), f(1), f(-1)
    try:
        f0 = eval_at(0.0)
        f1 = eval_at(1.0)
        fm1 = eval_at(-1.0)
        a = (f1 + fm1 - 2 * f0) / 2.0
        b = (f1 - fm1) / 2.0
        c = f0
        roots: List[float] = []
        if abs(a) < 1e-9:
            if abs(b) > 1e-9:
                roots = [-c / b]
        else:
            disc = b * b - 4 * a * c
            if disc >= -1e-9:
                sd = math.sqrt(max(0.0, disc))
                roots = [(-b - sd) / (2 * a), (-b + sd) / (2 * a)]
        # Verify sampled roots actually satisfy eq (in case fractional/non-quadratic)
        roots = [r for r in roots if abs(eval_at(r)) < 1e-6]
        if not roots:
            return []
        roots.sort()
        if "меньш" in plain:
            return [_format_num(roots[0])]
        if "больш" in plain:
            return [_format_num(roots[-1])]
        return [_format_num(r) for r in roots]
    except Exception:
        return []


def _candidates_slot_10(t: FipiTask) -> List[str]:
    plain = _plain_text(t.body_html)
    nums = [int(n) for n in re.findall(r"\b\d+\b", plain)]
    cands: List[str] = []
    # Common FIPI templates
    m_pens = re.search(
        r"(\d+)\s+руч\w*:\s*(\d+)\s+красн\w*,\s*(\d+)\s+зел[её]н\w*,\s*(\d+)\s+фиолет\w*.*поровну.*?(красн|зел[её]н|фиолет|син|ч[её]рн)\w*\s+или\s+(красн|зел[её]н|фиолет|син|ч[её]рн)",
        plain,
        re.I,
    )
    if m_pens:
        tot, r, g, v = map(int, m_pens.groups()[:4])
        half = (tot - r - g - v) / 2
        counts = {"красн": r, "зелен": g, "зелён": g, "фиолет": v, "син": half, "черн": half, "чёрн": half}
        c1 = counts.get(m_pens.group(5).lower(), 0)
        c2 = counts.get(m_pens.group(6).lower(), 0)
        cands.append(_format_num(Fraction(int(c1 + c2), tot)))

    # General 2-color or total-subset template: "N <items>: A <kind>, остальные <kind2>"
    if len(nums) >= 2:
        total = max(nums)
        if total > 0:
            for n in nums:
                if 0 < n < total:
                    cands.append(_format_num(Fraction(n, total)))
                    cands.append(_format_num(Fraction(total - n, total)))
            if len(nums) >= 3:
                for a, b in itertools.combinations([x for x in nums if x < total], 2):
                    if a + b <= total:
                        cands.append(_format_num(Fraction(a + b, total)))
                        cands.append(_format_num(Fraction(total - a - b, total)))
    # Dedup preserving order, keep short clean decimals
    seen: Set[str] = set()
    out: List[str] = []
    for c in cands:
        if c not in seen and len(c) <= 8:
            seen.add(c)
            out.append(c)
    return out[:6]


def _candidates_slot_12(t: FipiTask) -> List[str]:
    plain = _plain_text(t.body_html)
    cands: List[str] = []
    # Match well cost C = a + b*n
    m_well = re.search(r"C\s*=\s*(\d+)\s*\+\s*(\d+)\s*\*?\s*n.*из\s+(\d+)\s+колец", plain)
    if m_well:
        a, b, n = map(int, m_well.groups())
        cands.append(str(a + b * n))

    # Match Fahrenheit F = 1.8*C + 32
    m_fah = re.search(r"1[.,]8\s*\*?\s*C\s*\+\s*32.*?(-?\d+(?:[.,]\d+)?)", plain)
    if m_fah:
        val = float(m_fah.group(1).replace(",", "."))
        cands.append(_format_num(1.8 * val + 32))
        cands.append(_format_num((val - 32) / 1.8))

    # Match F = m*a or F = rho*g*V or Q = I^2*R*t or A = I^2*R*t
    m_arch = re.search(r"F\s*=\s*ρ\s*\*?\s*g\s*\*?\s*V.*?ρ\s*=\s*(\d+).*?g\s*=\s*(\d+).*?F\s*=\s*(\d+)", plain)
    if m_arch:
        rho, g, F = map(float, m_arch.groups())
        cands.append(_format_num(F / (rho * g)))

    # Match quad area S = d1*d2*sin(alpha)/2
    m_area = re.search(r"d_1\s*d_2.*?sin.*?d_2\s*=\s*(\d+).*?sin.*?=\s*(\d+)\s*/\s*(\d+).*?S\s*=\s*(\d+)", plain)
    if m_area:
        d2, sn, sd, S = map(int, m_area.groups())
        cands.append(_format_num(Fraction(2 * S * sd, d2 * sn)))

    # Match taxi cost C = a + b*(t - c)
    m_taxi = re.search(r"C\s*=\s*(\d+)\s*\+\s*(\d+)\s*\(\s*t\s*-\s*(\d+)\s*\).*?(\d+)\s*минут", plain)
    if m_taxi:
        a, b, c0, tm = map(int, m_taxi.groups())
        cands.append(str(a + b * (tm - c0)))

    # Match potential energy E = m*g*h (g = 9.8)
    m_pot = re.search(r"высоте\s+(\d+(?:[.,]\d+)?)\s*м.*потенциальная\s+энергия\s+равна\s+(\d+(?:[.,]\d+)?)\s*джоул", plain)
    if m_pot:
        h = float(m_pot.group(1).replace(",", "."))
        e = float(m_pot.group(2).replace(",", "."))
        cands.append(_format_num(e / (9.8 * h)))

    # Match kinetic energy E = m*v^2/2 (E in thousands of Joules)
    m_kin = re.search(r"массой\s+(\d+(?:[.,]\d+)?)\s*кг.*кинетической\s+энергией\s+(\d+(?:[.,]\d+)?)\s*тысяч\s+джоул", plain)
    if m_kin:
        m_val = float(m_kin.group(1).replace(",", "."))
        e_val = float(m_kin.group(2).replace(",", ".")) * 1000.0
        v2 = 2.0 * e_val / m_val
        if v2 >= 0:
            cands.append(_format_num(math.sqrt(v2)))

    return cands


def _candidates_slot_14(t: FipiTask) -> List[str]:
    plain = _plain_text(t.body_html)
    cands: List[str] = []
    # Braking: "За секунду ... V м, а за каждую следующую ... на d м меньше ... до полной остановки"
    m_brake = re.search(r"проехал\s+(\d+)\s*м.*на\s+(\d+)\s*м\s+меньше.*до\s+полной\s+остановки", plain)
    if m_brake:
        v0, d = map(int, m_brake.groups())
        tot, cur = 0, v0
        while cur > 0:
            tot += cur
            cur -= d
        cands.append(str(tot))

    # Train/motion increasing: "за первую ... a1 м, на d м больше ... за N секунд"
    m_inc = re.search(r"сдвинулся\s+на\s+(\d+(?:[.,]\d+)?)\s*м.*на\s+(\d+(?:[.,]\d+)?)\s*м\s+больше.*за\s+первы[хе]\s+(\d+)\s+секунд", plain)
    if m_inc:
        a1 = Fraction(m_inc.group(1).replace(",", "."))
        d = Fraction(m_inc.group(2).replace(",", "."))
        n = int(m_inc.group(3))
        s = sum(a1 + i * d for i in range(n))
        cands.append(_format_num(s))

    # Amphitheater: "в первом ряду N мест, а в каждом следующем на D больше. Сколько мест в K-м ряду / всего"
    m_amp = re.search(r"в\s+первом\s+ряду\s+(\d+)\s+мест.*на\s+(\d+)\s+больше.*в\s+(\d+)-м\s+ряду", plain)
    if m_amp:
        a1, d, k = map(int, m_amp.groups())
        cands.append(str(a1 + (k - 1) * d))
    m_amp_tot = re.search(r"всего\s+(\d+)\s+рядов.*в\s+первом\s+ряду\s+(\d+)\s+мест.*на\s+(\d+)\s+больше", plain)
    if m_amp_tot:
        n, a1, d = map(int, m_amp_tot.groups())
        cands.append(str(n * (2 * a1 + (n - 1) * d) // 2))

    # Ball bounce
    m_ball = re.search(r"подпрыгнул\s+на\s+(\d+(?:[.,]\d+)?)\s*м.*в\s+(?:два|2)\s+раза\s+меньше.*высоты\s+(\d+)\s*см", plain)
    if m_ball:
        h_cm = float(m_ball.group(1).replace(",", ".")) * 100
        limit = float(m_ball.group(2))
        cnt = 1
        while h_cm >= limit:
            h_cm /= 2
            cnt += 1
        cands.append(str(cnt))

    return cands


def _candidates_geom(t: FipiTask) -> List[str]:
    plain = _plain_text(t.body_html)
    nums = [Fraction(n.replace(",", ".")) for n in re.findall(r"\b\d+(?:[.,]\d+)?\b", plain)]
    cands: List[str] = []

    # Equilateral triangle with side k*sqrt(3) -> height/median = 1.5*k
    m_eq = re.search(r"равностороннего\s+треугольника\s+равна\s+(\d+)\s*\*?\s*sqrt\(3\).*?(?:медиан|высот|биссектрис)", plain)
    if m_eq:
        k = int(m_eq.group(1))
        cands.append(_format_num(Fraction(3 * k, 2)))

    # Right triangle trig: cos B = BC/AB, sin A = BC/AB
    if "угол c равен 90" in plain.lower() and len(nums) >= 3:
        a, b = nums[1], nums[2]
        if a < b:
            cands.append(_format_num(a / b))
        elif b < a:
            cands.append(_format_num(b / a))

    # Triangle area: "сторона ... равна A, высота ... H"
    if "площадь" in plain.lower() and "треугольник" in plain.lower() and len(nums) >= 2:
        cands.append(_format_num(nums[0] * nums[1] / 2))

    # Midline of triangle: M, N midpoints, AC = last or 3rd side
    if "серединами" in plain.lower() and len(nums) >= 3:
        for s in nums:
            cands.append(_format_num(s / 2))

    # Inscribed square / circle radius r = a/2, height = 2r
    if "вписанной" in plain.lower() and "квадрат" in plain.lower() and len(nums) >= 1:
        cands.append(_format_num(nums[0] / 2))
        cands.append(_format_num(nums[0] * 2))
    if "вписанной" in plain.lower() and "трапец" in plain.lower() and "высот" in plain.lower() and len(nums) >= 1:
        cands.append(_format_num(nums[0] * 2))

    # Trapezoid midline / larger segment
    if "трапец" in plain.lower() and len(nums) >= 2:
        a, b = nums[0], nums[1]
        cands.append(_format_num((a + b) / 2))
        cands.append(_format_num(max(a, b) / 2))
        cands.append(_format_num(min(a, b) / 2))

    # Rhombus side & 150/30 deg
    if "ромб" in plain.lower() and "высот" in plain.lower() and len(nums) >= 2:
        cands.append(_format_num(nums[0] / 2))

    # Inscribed / central angles
    if "градус" in plain.lower() and len(nums) >= 1:
        a = nums[0]
        cands.extend([_format_num(a), _format_num(180 - a), _format_num(90 - a), _format_num(a / 2), _format_num(2 * a)])
        if len(nums) >= 2:
            b = nums[1]
            cands.extend([_format_num(abs(a - b)), _format_num(a + b), _format_num(180 - a - b), _format_num((180 - a) / 2)])

    # Circumscribed quadrilateral AB + CD = BC + AD
    if "описан" in plain.lower() and "четырёхугольник" in plain.lower() and len(nums) >= 3:
        cands.append(_format_num(nums[0] + nums[2] - nums[1]))

    seen: Set[str] = set()
    out: List[str] = []
    for c in cands:
        if c not in seen and not c.startswith("-"):
            seen.add(c)
            out.append(c)
    return out[:6]


def _probe_selectone(client: FipiClient, t: FipiTask) -> Optional[str]:
    for opt in ("1", "2", "3", "4"):
        if client.verify_answer(t.guid, opt, t.qkind_code, t.csrf, t.checkbox_count) is True:
            return opt
    return None


def _probe_accord(client: FipiClient, t: FipiTask) -> Optional[str]:
    for perm in itertools.permutations(("1", "2", "3")):
        ans = "".join(perm)
        if client.verify_answer(t.guid, ans, t.qkind_code, t.csrf, t.checkbox_count) is True:
            return ans
    return None


def _probe_selectn(client: FipiClient, t: FipiTask) -> Optional[str]:
    n = t.checkbox_count if t.checkbox_count > 0 else 3
    digits = [str(i) for i in range(1, n + 1)]
    for r in range(1, n + 1):
        for comb in itertools.combinations(digits, r):
            ans = "".join(comb)
            if client.verify_answer(t.guid, ans, t.qkind_code, t.csrf, n) is True:
                return ans
    return None


def _probe_grid(client: FipiClient, t: FipiTask) -> Optional[str]:
    # Common grid answers: small integers 1..14 and halves 1.5..6.5
    cands = [str(i) for i in range(1, 15)] + [_format_num(Fraction(k, 2)) for k in range(3, 14, 2)]
    for c in cands:
        if client.verify_answer(t.guid, c, t.qkind_code, t.csrf, t.checkbox_count) is True:
            return c
    return None


def _verify_candidates(client: FipiClient, t: FipiTask, cands: List[str]) -> Optional[str]:
    for c in cands:
        if client.verify_answer(t.guid, c, t.qkind_code, t.csrf, t.checkbox_count) is True:
            return c
    return None


def main():
    os.makedirs(DOCS_DIR, exist_ok=True)
    if os.path.exists(DOCS_IMAGES_DIR):
        shutil.rmtree(DOCS_IMAGES_DIR)
    os.makedirs(DOCS_IMAGES_DIR, exist_ok=True)

    client = FipiClient()
    client.init_session()

    all_img_urls: Set[str] = set()
    blocks: List[Dict] = []

    # 1. Practical blocks 1-5 with FIPI-verified answers
    for zid, ans_map in VERIFIED_BLOCK_ANSWERS.items():
        shared_html, shared_imgs, tasks = client.fetch_zid_group(zid)
        if not shared_html or not tasks:
            continue
        by_num: Dict[str, List[Dict]] = {}
        for t in tasks:
            if t.qid in ans_map:
                oge_num, known_ans = ans_map[t.qid]
                if client.verify_answer(t.guid, known_ans, t.qkind_code, t.csrf, t.checkbox_count) is True:
                    by_num.setdefault(oge_num, []).append(_task_to_dict(t, known_ans))
                    all_img_urls.update(t.image_urls)
        if all(str(n) in by_num for n in (1, 2, 3, 4, 5)):
            all_img_urls.update(shared_imgs)
            blocks.append({"zid": zid, "shared_html": shared_html, "tasks": by_num})
            print(f"Block {zid}: OK (verified 5/5)", flush=True)

    # 2. Slots 6-25
    slot_solvers: Dict[str, Callable[[FipiTask], List[str]]] = {
        "6": _candidates_slot_6,
        "8": _candidates_slot_8,
        "9": _candidates_slot_9,
        "10": _candidates_slot_10,
        "12": _candidates_slot_12,
        "14": _candidates_slot_14,
        "15": _candidates_geom,
        "16": _candidates_geom,
        "17": _candidates_geom,
    }

    slots: Dict[str, List[Dict]] = {}
    for spec in SLOT_SPECS:
        num = str(spec["num"])
        slot_int = spec["num"]
        seen_qids: Set[str] = set()
        pool: List[Dict] = []

        # Part 2 (20-25)
        if slot_int >= 20:
            themes = [th.strip() for th in spec["theme"].split(",") if th.strip()]
            flt = spec.get("filter")
            for th in themes[:3]:
                for _ in range(2):
                    _, tasks = client.fetch_random_page(theme=th, qkind=spec["qkind"], pagesize=15)
                    for t in tasks:
                        if t.qid in seen_qids or t.group_num in (1, 2, 3, 4, 5):
                            continue
                        if _passes_filter(t, flt):
                            seen_qids.add(t.qid)
                            pool.append(_task_to_dict(t, None))
                            all_img_urls.update(t.image_urls)
            slots[num] = pool[:15]
            print(f"Slot {num} ({spec['label']}): {len(slots[num])} Part 2 tasks", flush=True)
            continue

        # Seed verified Part 1 QIDs first
        for qid, known_ans in SEED_SHORT_ANSWERS.get(num, []):
            t = client.fetch_by_qid(qid)
            if t and client.verify_answer(t.guid, known_ans, t.qkind_code, t.csrf, t.checkbox_count) is True:
                seen_qids.add(t.qid)
                pool.append(_task_to_dict(t, known_ans))
                all_img_urls.update(t.image_urls)

        # Fetch additional tasks and verify answers via solve.php
        if num == "18":
            themes = ["7.5", "7.3", "7.2", "6.2"]
        else:
            themes = [th.strip() for th in spec["theme"].split(",") if th.strip()]

        target_count = 8 if num == "18" else 10
        attempts = 0
        grid_probed = 0
        while len(pool) < target_count and attempts < 5:
            attempts += 1
            th = themes[(attempts - 1) % len(themes)]
            _, tasks = client.fetch_random_page(theme=th, qkind=spec["qkind"], pagesize=15)
            for t in tasks:
                if len(pool) >= target_count:
                    break
                if t.qid in seen_qids or t.group_num in (1, 2, 3, 4, 5):
                    continue
                if num == "17" and "клетч" in t.body_html.lower():
                    continue
                if num == "18":
                    if "клетч" not in t.body_html.lower() or "<img" not in t.body_html.lower():
                        continue
                    if grid_probed >= 12:
                        continue
                    grid_probed += 1

                ans: Optional[str] = None
                if t.qkind_code == "ILI_STD_SELECTONE":
                    ans = _probe_selectone(client, t)
                elif t.qkind_code == "ILI_EXT_ACCORD":
                    ans = _probe_accord(client, t)
                elif t.qkind_code == "ILI_STD_SELECTN":
                    ans = _probe_selectn(client, t)
                elif num == "18":
                    ans = _probe_grid(client, t)
                elif num in slot_solvers:
                    ans = _verify_candidates(client, t, slot_solvers[num](t))

                if ans is not None:
                    seen_qids.add(t.qid)
                    pool.append(_task_to_dict(t, ans))
                    all_img_urls.update(t.image_urls)

        slots[num] = pool
        print(f"Slot {num} ({spec['label']}): {len(pool)} verified tasks", flush=True)

    # 3. Download all images
    print(f"Downloading {len(all_img_urls)} images...", flush=True)
    for url in sorted(all_img_urls):
        if "loading_spinner" in url.lower():
            continue
        client.download_image(url, DOCS_IMAGES_DIR)

    with open(BANK_JSON, "w", encoding="utf-8") as f:
        json.dump({"blocks": blocks, "slots": slots}, f, ensure_ascii=False)

    size_kb = os.path.getsize(BANK_JSON) // 1024
    print(f"Done! bank.json size: {size_kb} KB, blocks: {len(blocks)}", flush=True)


if __name__ == "__main__":
    main()
