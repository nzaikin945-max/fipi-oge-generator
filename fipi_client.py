import http.cookiejar
import os
import random
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

BASE_URL = "https://oge.fipi.ru"
INDEX_URL = f"{BASE_URL}/bank/index.php?proj=DE0E276E497AB3784C3FC4CC20248DC0"
QUESTIONS_URL = f"{BASE_URL}/bank/questions.php"
SOLVE_URL = f"{BASE_URL}/bank/solve.php"
PROJ_ID = "DE0E276E497AB3784C3FC4CC20248DC0"


@dataclass
class FipiTask:
    qid: str
    body_html: str
    variants_html: str = ""
    hint: str = ""
    kes: str = ""
    qkind: str = ""
    qkind_code: str = "ILI_STD_SHORT"
    guid: str = ""
    csrf: str = ""
    checkbox_count: int = 0
    zid: str = ""
    group_num: Optional[int] = None
    image_urls: List[str] = field(default_factory=list)


class FipiClient:
    """Lightweight client for the FIPI OGE Mathematics Open Bank."""

    def __init__(self, timeout: int = 20):
        self.timeout = timeout
        self.cj = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))
        self.opener.addheaders = [
            ("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")
        ]
        self.csrf: str = ""

    def init_session(self) -> None:
        html = self.opener.open(INDEX_URL, timeout=self.timeout).read().decode("cp1251", "ignore")
        m = re.search(r'name="csrftoken"\s+value="([^"]+)"', html)
        if not m:
            raise RuntimeError("Не удалось получить CSRF-токен с сайта ФИПИ.")
        self.csrf = m.group(1)

    def fetch_page(
        self,
        theme: str = "",
        qkind: str = "",
        zid: str = "",
        qid: str = "",
        page: int = 0,
        pagesize: int = 10,
    ) -> Tuple[int, str]:
        if not self.csrf:
            self.init_session()

        payload = urllib.parse.urlencode(
            {
                "search": "1",
                "pagesize": str(pagesize),
                "page": str(page),
                "proj": PROJ_ID,
                "theme": theme,
                "qlevel": "",
                "qkind": qkind,
                "qsstruct": "",
                "qpos": "",
                "qid": qid,
                "zid": zid,
                "solved": "",
                "favorite": "",
                "blind": "",
                "csrftoken": self.csrf,
            }
        ).encode("ascii")

        req = urllib.request.Request(
            QUESTIONS_URL,
            data=payload,
            headers={"Referer": INDEX_URL},
        )
        html = self.opener.open(req, timeout=self.timeout).read().decode("cp1251", "ignore")

        m_cnt = re.search(r"parent\.setQCount\((\d+)", html)
        total = int(m_cnt.group(1)) if m_cnt else 0
        return total, html

    def fetch_by_qid(self, qid: str) -> Optional[FipiTask]:
        _, html = self.fetch_page(qid=qid, pagesize=5)
        tasks = self.parse_questions(html)
        for t in tasks:
            if t.qid.upper() == qid.upper():
                return t
        return tasks[0] if tasks else None

    def fetch_random_page(
        self,
        theme: str = "",
        qkind: str = "",
        pagesize: int = 10,
    ) -> Tuple[int, List[FipiTask]]:
        total, first_html = self.fetch_page(theme=theme, qkind=qkind, page=0, pagesize=pagesize)
        if total == 0:
            return 0, []

        total_pages = max(1, (total + pagesize - 1) // pagesize)
        chosen_page = random.randint(0, total_pages - 1)
        if chosen_page == 0:
            html = first_html
        else:
            _, html = self.fetch_page(theme=theme, qkind=qkind, page=chosen_page, pagesize=pagesize)

        return total, self.parse_questions(html)

    def fetch_zid_group(self, zid: str) -> Tuple[str, List[str], List[FipiTask]]:
        """Fetch shared context HTML, its image URLs, and all tasks belonging to a 1-5 practical block (zid)."""
        _, html = self.fetch_page(zid=zid, page=0, pagesize=25)
        shared_html, shared_imgs = self._extract_shared_context(html)
        tasks = self.parse_questions(html, forced_zid=zid)
        return shared_html, shared_imgs, tasks

    def verify_answer(
        self,
        guid: str,
        answer: str,
        qkind_code: str = "ILI_STD_SHORT",
        csrf: str = "",
        checkbox_count: int = 3,
    ) -> Optional[bool]:
        """Verify an answer against FIPI's solve.php. Returns True (correct), False (wrong), or None."""
        if not self.csrf:
            self.init_session()
        if not guid:
            return None

        wire_answer = str(answer).strip()
        if qkind_code == "ILI_STD_SELECTN":
            n_boxes = checkbox_count if checkbox_count > 0 else 3
            if not (len(wire_answer) == n_boxes and set(wire_answer).issubset({"0", "1"}) and "0" in wire_answer):
                digits = set(re.findall(r"[1-9]", wire_answer))
                wire_answer = "".join("1" if str(i) in digits else "0" for i in range(1, n_boxes + 1))

        payload = urllib.parse.urlencode(
            {
                "guid": guid,
                "answer": wire_answer,
                "csrftoken": csrf or self.csrf,
                "ajax": "1",
                "proj": PROJ_ID,
            },
            encoding="cp1251",
            errors="ignore",
        ).encode("ascii")

        req = urllib.request.Request(
            SOLVE_URL,
            data=payload,
            headers={"Referer": QUESTIONS_URL},
        )
        resp = self.opener.open(req, timeout=self.timeout).read().decode("cp1251", "ignore").strip()
        if resp == "3":
            return True
        if resp == "2":
            return False
        return None

    def download_image(self, url: str, dest_dir: str) -> str:
        """Download a FIPI image if not already cached; return local filename."""
        os.makedirs(dest_dir, exist_ok=True)
        clean_name = os.path.basename(url.split("?")[0])
        if not clean_name:
            clean_name = f"img_{abs(hash(url))}.png"
        dest_path = os.path.join(dest_dir, clean_name)
        if not os.path.exists(dest_path) or os.path.getsize(dest_path) == 0:
            req = urllib.request.Request(url, headers={"Referer": INDEX_URL})
            data = self.opener.open(req, timeout=self.timeout).read()
            with open(dest_path, "wb") as f:
                f.write(data)
        return clean_name

    @staticmethod
    def _extract_balanced_td(chunk: str, class_name: str) -> str:
        """Extract inner HTML of <td ... class='... class_name ...'> handling nested tables/tds."""
        open_pat = re.compile(
            rf"<td\b[^>]*\bclass\s*=\s*['\"][^'\"]*\b{re.escape(class_name)}\b[^'\"]*['\"][^>]*>",
            re.I | re.S,
        )
        m = open_pat.search(chunk)
        if not m:
            return ""
        content_start = m.end()
        depth = 1
        for tag in re.finditer(r"<(/?)td\b[^>]*>", chunk[content_start:], re.I):
            if tag.group(1) == "/":
                depth -= 1
                if depth == 0:
                    return chunk[content_start : content_start + tag.start()]
            else:
                depth += 1
        return chunk[content_start:]

    def parse_questions(self, html: str, forced_zid: str = "") -> List[FipiTask]:
        tasks: List[FipiTask] = []
        pattern = re.compile(
            r"<div\s+class=[\"'](qblock(?:\s+[^\"']*)?)[\"']\s+id=[\"']q([A-F0-9]{6})[\"']>",
            re.I,
        )
        matches = list(pattern.finditer(html))
        for i, m in enumerate(matches):
            div_classes = m.group(1)
            qid = m.group(2)
            start = m.start()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(html)
            chunk = html[start:end]

            fl_matches = list(re.finditer(r"(?<![a-zA-Z0-9_])files_location\s*=\s*['\"]([^'\"]+)['\"]", html[:start]))
            files_loc = fl_matches[-1].group(1) if fl_matches else ""

            hint_m = re.search(r'<div[^>]+class=["\']hint["\'][^>]*>(.*?)</div>', chunk, re.S | re.I)
            hint = self._strip_tags(hint_m.group(1)).strip() if hint_m else ""

            group_num = None
            gn_m = re.search(r"Задание\s*№\s*(\d+)", hint)
            if gn_m:
                group_num = int(gn_m.group(1))

            guid_m = re.search(r'name=["\']guid["\']\s+value=["\']([A-F0-9]+)["\']', chunk, re.I)
            guid = guid_m.group(1) if guid_m else ""

            csrf_m = re.search(r'name=["\']csrftoken["\']\s+value=["\']([a-f0-9]+)["\']', chunk, re.I)
            csrf = csrf_m.group(1) if csrf_m else self.csrf

            raw_body = self._extract_balanced_td(chunk, "cell_0")
            raw_variants = self._extract_balanced_td(chunk, "varinats-block")

            if "hide-form" in div_classes.lower():
                qkind_code = "ILI_STD_FULL"
            elif re.search(r"<select\b", raw_variants, re.I):
                qkind_code = "ILI_EXT_ACCORD"
            elif re.search(r'type\s*=\s*["\']?checkbox', raw_variants, re.I):
                qkind_code = "ILI_STD_SELECTN"
            elif re.search(r'type\s*=\s*["\']?radio', raw_variants, re.I):
                qkind_code = "ILI_STD_SELECTONE"
            else:
                qkind_code = "ILI_STD_SHORT"

            checkbox_count = len(re.findall(r'name\s*=\s*["\']test\d+["\']', raw_variants, re.I))

            kes_m = re.search(r"КЭС:</td><td[^>]*>(.*?)</td>", chunk, re.S)
            kes = self._strip_tags(kes_m.group(1)).strip() if kes_m else ""

            qkind_m = re.search(r"Тип ответа:</td><td>(.*?)</td>", chunk, re.S)
            qkind = self._strip_tags(qkind_m.group(1)).strip() if qkind_m else ""

            zid = forced_zid
            if not zid:
                zid_m = re.search(r"zid=([A-F0-9]{6})", chunk, re.I)
                if zid_m:
                    zid = zid_m.group(1)

            body_html, imgs1 = self._clean_fragment(raw_body, files_loc=files_loc)
            variants_html, imgs2 = self._clean_variants(raw_variants, qkind_code=qkind_code, files_loc=files_loc)

            tasks.append(
                FipiTask(
                    qid=qid,
                    body_html=body_html,
                    variants_html=variants_html,
                    hint=hint,
                    kes=kes,
                    qkind=qkind,
                    qkind_code=qkind_code,
                    guid=guid,
                    csrf=csrf,
                    checkbox_count=checkbox_count,
                    zid=zid,
                    group_num=group_num,
                    image_urls=imgs1 + imgs2,
                )
            )
        return tasks

    def _extract_shared_context(self, html: str) -> Tuple[str, List[str]]:
        """Extract the shared context block (Tasks 1-5) from the un-ID'd <div class='qblock'>."""
        first_q = re.search(
            r"<div\s+class=[\"']qblock(?:\s+[^\"']*)?[\"']\s+id=[\"']q[A-F0-9]{6}[\"']",
            html,
            re.I,
        )
        prefix = html[: first_q.start()] if first_q else html
        qblock_matches = list(re.finditer(r"<div\s+class=[\"']qblock[\"']\s*>", prefix, re.I))
        if not qblock_matches:
            return "", []

        block_raw = prefix[qblock_matches[-1].end() :]
        block_raw = re.sub(r"</div>\s*$", "", block_raw.strip(), flags=re.I)

        fl_m = re.search(r"(?<![a-zA-Z0-9_])files_location\s*=\s*['\"]([^'\"]+)['\"]", block_raw)
        files_loc = fl_m.group(1) if fl_m else ""

        block_raw = re.sub(r'<div[^>]+class=["\']hint["\'][^>]*>.*?</div>', "", block_raw, flags=re.S | re.I)
        block_raw = re.sub(
            r"<script[^>]*>\s*(?:var\s+)?files_location\s*=.*?</script>",
            "",
            block_raw,
            flags=re.S | re.I,
        )
        return self._clean_fragment(block_raw, files_loc=files_loc)

    def _clean_variants(self, raw_html: str, qkind_code: str = "", files_loc: str = "") -> Tuple[str, List[str]]:
        if not raw_html:
            return "", []
        if qkind_code in ("ILI_STD_SHORT", "ILI_STD_FULL"):
            return "", []
        if re.search(r'<input[^>]+type\s*=\s*["\']?text', raw_html, re.I):
            return "", []
        cleaned, imgs = self._clean_fragment(raw_html, files_loc=files_loc)
        cleaned = re.sub(r"<input[^>]*>", "", cleaned, flags=re.I)
        cleaned = re.sub(r"\s+onclick\s*=\s*(['\"]).*?\1", "", cleaned, flags=re.I | re.S)
        cleaned = re.sub(
            r"<select[^>]*>.*?</select>",
            "<span class='blank-cell'>&nbsp;</span>",
            cleaned,
            flags=re.I | re.S,
        )
        return cleaned.strip(), imgs

    def _clean_fragment(self, fragment: str, files_loc: str = "") -> Tuple[str, List[str]]:
        imgs: List[str] = []

        def repl_showpic(match: re.Match) -> str:
            func_suffix = (match.group(1) or "").strip()
            fname_raw = re.sub(r"\.\s+", ".", match.group(2).strip())
            if func_suffix.upper().startswith("Q") or fname_raw.lstrip("/").startswith("docs/"):
                abs_url = urllib.parse.urljoin(f"{BASE_URL}/", fname_raw.lstrip("/"))
            else:
                abs_url = urllib.parse.urljoin(f"{BASE_URL}/bank/", f"{files_loc}{fname_raw}")
            if "loading_spinner" in abs_url.lower():
                return ""
            imgs.append(abs_url)
            fname = os.path.basename(abs_url.split("?")[0])
            return f'<img src="./images/{fname}" alt="Рисунок ФИПИ">'

        out = re.sub(
            r"<script[^>]*>\s*ShowPicture([A-Za-z0-9_]*)\(\s*['\"]([^'\"]+)['\"](?:\s*,[^)]*)?\)\s*;?\s*</script>",
            repl_showpic,
            fragment,
            flags=re.I | re.S,
        )

        def repl_img(match: re.Match) -> str:
            src = match.group(1).strip()
            if src.startswith("./images/") or src.startswith("data:"):
                return match.group(0)
            if "loading_spinner" in src.lower():
                return ""
            abs_url = urllib.parse.urljoin(f"{BASE_URL}/bank/", src)
            imgs.append(abs_url)
            fname = os.path.basename(abs_url.split("?")[0])
            return f'<img src="./images/{fname}" alt="Рисунок ФИПИ">'

        out = re.sub(r"<img\b[^>]*?\bsrc=['\"]([^'\"]+)['\"][^>]*?>", repl_img, out, flags=re.I)
        out = re.sub(r"<(/?)m:", r"<\1", out)
        out = re.sub(r"<script[^>]*>.*?</script>", "", out, flags=re.I | re.S)
        out = re.sub(r"<a\s+name=['\"]_GoBack['\"]>\s*</a>", "", out, flags=re.I)
        return out.strip(), imgs

    @staticmethod
    def _strip_tags(text: str) -> str:
        return re.sub(r"<[^>]+>", " ", text).replace("&nbsp;", " ")
