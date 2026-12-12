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
PROJ_ID = "DE0E276E497AB3784C3FC4CC20248DC0"


@dataclass
class FipiTask:
    qid: str
    body_html: str
    variants_html: str = ""
    hint: str = ""
    kes: str = ""
    qkind: str = ""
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

    def parse_questions(self, html: str, forced_zid: str = "") -> List[FipiTask]:
        tasks: List[FipiTask] = []
        # Split by <div class="qblock ..." id='qXXXXXX'>
        pattern = re.compile(r"<div\s+class=[\"']qblock(?:\s+[^\"']*)?[\"']\s+id=[\"']q([A-F0-9]{6})[\"']>", re.I)
        matches = list(pattern.finditer(html))
        for i, m in enumerate(matches):
            qid = m.group(1)
            start = m.start()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(html)
            chunk = html[start:end]

            # Find nearest preceding files_location for ShowPicture(...)
            fl_matches = list(re.finditer(r"files_location\s*=\s*['\"]([^'\"]+)['\"]", html[:start]))
            files_loc = fl_matches[-1].group(1) if fl_matches else ""

            hint_m = re.search(r'<div[^>]+class=["\']hint["\'][^>]*>(.*?)</div>', chunk, re.S)
            hint = self._strip_tags(hint_m.group(1)).strip() if hint_m else ""

            group_num = None
            gn_m = re.search(r"Задание\s*№\s*(\d+)", hint)
            if gn_m:
                group_num = int(gn_m.group(1))

            body_m = re.search(r"<TD[^>]+class=['\"]cell_0['\"][^>]*>(.*?)</TD>", chunk, re.S | re.I)
            raw_body = body_m.group(1) if body_m else ""

            var_m = re.search(
                r"<TD[^>]+class=['\"]varinats-block['\"][^>]*>(.*?)</TD>\s*</TR>",
                chunk,
                re.S | re.I,
            )
            raw_variants = var_m.group(1) if var_m else ""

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
            variants_html, imgs2 = self._clean_variants(raw_variants, files_loc=files_loc)

            tasks.append(
                FipiTask(
                    qid=qid,
                    body_html=body_html,
                    variants_html=variants_html,
                    hint=hint,
                    kes=kes,
                    qkind=qkind,
                    zid=zid,
                    group_num=group_num,
                    image_urls=imgs1 + imgs2,
                )
            )
        return tasks

    def _extract_shared_context(self, html: str) -> Tuple[str, List[str]]:
        # Shared context for 1-5 appears before the first actual question qblock
        first_q = re.search(r"<div\s+class=[\"']qblock(?:\s+[^\"']*)?[\"']\s+id=[\"']q[A-F0-9]{6}[\"']", html, re.I)
        prefix = html[: first_q.start()] if first_q else html
        m = re.search(r"(<p[^>]*>.*?Прочитайте внимательно.*)", prefix, re.S | re.I)
        if not m:
            return "", []
        fl_matches = list(re.finditer(r"files_location\s*=\s*['\"]([^'\"]+)['\"]", prefix[: m.start()]))
        files_loc = fl_matches[-1].group(1) if fl_matches else ""
        raw = m.group(1)
        # Trim trailing container closing tags if any
        raw = re.sub(r"</div>\s*$", "", raw.strip(), flags=re.I)
        return self._clean_fragment(raw, files_loc=files_loc)

    def _clean_variants(self, raw_html: str, files_loc: str = "") -> Tuple[str, List[str]]:
        if not raw_html:
            return "", []
        # Skip plain text input boxes (short answer)
        if 'type=text' in raw_html.lower() or 'type="text"' in raw_html.lower():
            return "", []
        cleaned, imgs = self._clean_fragment(raw_html, files_loc=files_loc)
        # Remove interactive radio/checkbox inputs and javascript onclicks
        cleaned = re.sub(r"<input[^>]*>", "", cleaned, flags=re.I)
        cleaned = re.sub(r"\s+onclick\s*=\s*(['\"]).*?\1", "", cleaned, flags=re.I | re.S)
        cleaned = re.sub(r"<select[^>]*>.*?</select>", "<span class='blank-cell'>&nbsp;</span>", cleaned, flags=re.I | re.S)
        return cleaned.strip(), imgs

    def _clean_fragment(self, fragment: str, files_loc: str = "") -> Tuple[str, List[str]]:
        imgs: List[str] = []

        def repl_showpic(match: re.Match) -> str:
            fname_raw = match.group(1).strip()
            rel = f"{files_loc.lstrip('/')}{fname_raw}" if files_loc else fname_raw
            abs_url = urllib.parse.urljoin(f"{BASE_URL}/", rel)
            imgs.append(abs_url)
            fname = os.path.basename(abs_url.split("?")[0])
            return f'<img src="./images/{fname}" alt="Рисунок ФИПИ">'

        out = re.sub(
            r"<script[^>]*>\s*ShowPicture[A-Za-z]*\(\s*['\"]([^'\"]+)['\"]\s*\)\s*;?\s*</script>",
            repl_showpic,
            fragment,
            flags=re.I | re.S,
        )

        def repl_img(match: re.Match) -> str:
            src = match.group(1).strip()
            abs_url = urllib.parse.urljoin(f"{BASE_URL}/bank/", src)
            imgs.append(abs_url)
            fname = os.path.basename(abs_url.split("?")[0])
            return f'<img src="./images/{fname}" alt="Рисунок ФИПИ"'

        out = re.sub(r"<img[^>]+src=['\"]([^'\"]+)['\"]", repl_img, out, flags=re.I)
        # Convert <m:math> / <m:...> to standard HTML5 MathML <math> / <...>
        out = re.sub(r"<(/?)m:", r"<\1", out)
        # Strip inline Word/Mso classes & remaining scripts
        out = re.sub(r"<script[^>]*>.*?</script>", "", out, flags=re.I | re.S)
        out = re.sub(r"<a\s+name=['\"]_GoBack['\"]>\s*</a>", "", out, flags=re.I)
        return out.strip(), imgs

    @staticmethod
    def _strip_tags(text: str) -> str:
        return re.sub(r"<[^>]+>", " ", text).replace("&nbsp;", " ")
