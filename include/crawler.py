"""tvOneNews crawler: section indexes -> article detail pages -> staging JSON.

Only `requests` + `BeautifulSoup` are used, per the assignment constraint.
The crawler is deliberately polite: one request at a time, a configurable
pause between requests, and no retries against 403/429 (a wall is a wall).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

import config
from gazetteer import GOVERNMENT_KEYWORDS, STRONG_GOVERNMENT_KEYWORDS

log = logging.getLogger(__name__)

ARTICLE_ID_RE = re.compile(r"^(\d{4,})-")
BAD_FIRST_SEGMENTS = {
    "topik", "tag", "search", "author", "me", "indeks", "page",
    "channel", "video", "tag", "presenter", "schedule",
}

BODY_SELECTORS = (
    "article.content-article",
    "div.content-article",
    "div.detail-content",
    "article",
)

BOILERPLATE_EXACT = {
    "advertisement", "gulir untuk lanjut baca", "scroll to continue",
    "baca juga", "simak juga", "lihat juga", "berita terkait",
}
BOILERPLATE_PREFIX = (
    "advertisement", "gulir untuk lanjut baca", "baca juga:",
    "simak juga:", "lihat juga:", "penulis:", "editor:", "tags:",
    "saksikan", "ikuti ", "download ",
)

BLOCK_MARKERS = (
    "just a moment", "cf-browser-verification", "cf-chl",
    "checking your browser", "attention required", "access denied",
    "captcha", "datadome", "please enable javascript", "request blocked",
)


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------
def new_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(
        {
            "User-Agent": config.USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
            "Connection": "keep-alive",
        }
    )
    return s


def looks_blocked(resp: requests.Response) -> bool:
    if resp.status_code in (403, 429, 503):
        return True
    head = resp.text[:4000].lower()
    return any(m in head for m in BLOCK_MARKERS)


def fetch(session: requests.Session, url: str, delay: float | None = None):
    """GET one URL. Returns Response or None. Never retries a 403/429."""
    delay = config.REQUEST_DELAY if delay is None else delay
    for attempt in range(3):
        try:
            resp = session.get(url, timeout=config.REQUEST_TIMEOUT)
        except requests.RequestException as exc:
            log.warning("network error on %s (attempt %d): %s", url, attempt + 1, exc)
            time.sleep(delay * (attempt + 2))
            continue

        if resp.status_code in (403, 429):
            log.error("blocked (%s) on %s - stopping", resp.status_code, url)
            return resp
        if resp.status_code >= 500:
            time.sleep(delay * (attempt + 2))
            continue

        time.sleep(delay)  # politeness pause between successful requests
        return resp
    return None


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------
def clean(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def jsonld_blocks(soup: BeautifulSoup) -> Iterable[dict]:
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                yield node
                stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
            elif isinstance(node, list):
                stack.extend(node)


def article_jsonld(soup: BeautifulSoup) -> dict:
    for node in jsonld_blocks(soup):
        if str(node.get("@type", "")).lower() in (
            "newsarticle", "article", "reportagenewsarticle",
        ):
            return node
    return {}


def ld_name(value) -> str:
    if isinstance(value, dict):
        return clean(value.get("name"))
    if isinstance(value, list):
        return ", ".join(n for n in (ld_name(v) for v in value) if n)
    return clean(value)


def meta(soup: BeautifulSoup, *names: str) -> str:
    for name in names:
        tag = soup.find("meta", attrs={"property": name}) or soup.find(
            "meta", attrs={"name": name}
        )
        if tag and tag.get("content"):
            return clean(tag["content"])
    return ""


def is_boilerplate(text: str) -> bool:
    low = text.lower().strip()
    if low in BOILERPLATE_EXACT:
        return True
    if any(low.startswith(p) for p in BOILERPLATE_PREFIX):
        return True
    return len(low) < 40


def extract_body(soup: BeautifulSoup) -> str:
    for selector in BODY_SELECTORS:
        node = soup.select_one(selector)
        if node is None:
            continue
        paras = [clean(p.get_text(" ")) for p in node.find_all("p")]
        paras = [p for p in paras if p and not is_boilerplate(p)]
        if len(paras) >= 2:
            body = "\n\n".join(paras)
            # strip the "tvOnenews.com - " dateline
            return re.sub(r"^[A-Za-z ,]+tvOnenews\.com\s*[-–—]\s*", "", body)
    return ""


def article_id(url: str) -> str | None:
    segs = [s for s in urlparse(url).path.split("/") if s]
    if not segs:
        return None
    m = ARTICLE_ID_RE.match(segs[-1])
    return m.group(1) if m else None


def is_article_url(url: str) -> bool:
    segs = [s for s in urlparse(url).path.split("/") if s]
    if len(segs) < 2 or segs[0] in BAD_FIRST_SEGMENTS:
        return False
    return bool(ARTICLE_ID_RE.match(segs[-1]))


def collect_links(html: str, base: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    host = urlparse(config.BASE_URL).netloc.replace("www.", "")
    out: list[str] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        url = urljoin(base, a["href"]).split("#")[0].split("?")[0]
        if urlparse(url).netloc.replace("www.", "") != host:
            continue
        if not is_article_url(url):
            continue
        if url in seen:
            continue
        seen.add(url)
        out.append(url)
    return out


def parse_article(html: str, url: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    ld = article_jsonld(soup)

    title = (
        clean(ld.get("headline"))
        or meta(soup, "og:title", "twitter:title")
        or (clean(soup.find("h1").get_text(" ")) if soup.find("h1") else "")
    )
    segs = [s for s in urlparse(url).path.split("/") if s]
    category = clean(ld.get("articleSection")) or (segs[0] if segs else "")

    published = clean(ld.get("datePublished")) or meta(
        soup, "article:published_time", "datePublished"
    )
    author = ld_name(ld.get("author")) or meta(soup, "author", "article:author")
    content = extract_body(soup)

    return {
        "url": url,
        "article_id": article_id(url),
        "title": title,
        "category": category,
        "author": author,
        "published_date": published,
        "content": content,
        "body_chars": len(content),
    }


def url_hash(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def government_score(rec: dict) -> int:
    """Weighted keyword score; strong institutional mentions count double."""
    blob = f"{rec['title']} {rec['content'][:4000]}".lower()
    strong = sum(1 for kw in STRONG_GOVERNMENT_KEYWORDS if kw.lower() in blob)
    weak = sum(
        1
        for kw in GOVERNMENT_KEYWORDS
        if kw not in STRONG_GOVERNMENT_KEYWORDS and kw.lower() in blob
    )
    return 2 * strong + weak


def is_government(rec: dict) -> bool:
    """Cheap pre-filter so the silver layer can flag political coverage."""
    return government_score(rec) >= 2


# --------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------
@dataclass
class CrawlResult:
    run_id: str
    staging_path: str
    urls_found: int = 0
    articles_fetched: int = 0
    articles_skipped: int = 0
    government_hits: int = 0
    status: str = "ok"
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "staging_path": self.staging_path,
            "urls_found": self.urls_found,
            "articles_fetched": self.articles_fetched,
            "articles_skipped": self.articles_skipped,
            "government_hits": self.government_hits,
            "status": self.status,
            "notes": self.notes,
        }


def crawl(
    run_id: str,
    max_articles: int | None = None,
    known_hashes: set[str] | None = None,
    sections: Iterable[str] | None = None,
) -> CrawlResult:
    """Collect section links, then fetch article pages into staging JSON."""
    max_articles = max_articles or config.MAX_ARTICLES
    known_hashes = known_hashes or set()
    sections = tuple(sections or config.SECTIONS)

    session = new_session()
    result = CrawlResult(run_id=run_id, staging_path="")

    # 1. listing pages -> candidate article URLs
    candidates: list[str] = []
    seen: set[str] = set()
    for section in sections:
        url = f"{config.BASE_URL}/{section}"
        resp = fetch(session, url)
        if resp is None:
            result.notes.append(f"listing unreachable: {section}")
            continue
        if looks_blocked(resp):
            result.notes.append(f"BLOCKED listing {section} status={resp.status_code}")
            result.status = "blocked"
            break
        links = collect_links(resp.text, url)
        new = [u for u in links if u not in seen]
        seen.update(new)
        candidates.extend(new)
        log.info("listing %-28s +%d links", section, len(new))

    result.urls_found = len(candidates)
    if not candidates:
        result.status = "no_links"
        result.notes.append("no article links found on any section page")
        return _dump(result, [])

    # 2. skip what bronze already has
    fresh = [u for u in candidates if url_hash(u) not in known_hashes]
    result.articles_skipped = len(candidates) - len(fresh)
    fresh = fresh[:max_articles]
    log.info(
        "candidates=%d already_known=%d to_fetch=%d",
        len(candidates), result.articles_skipped, len(fresh),
    )

    # 3. article pages
    records: list[dict] = []
    for i, url in enumerate(fresh, 1):
        resp = fetch(session, url)
        if resp is None:
            result.notes.append(f"unreachable: {url}")
            continue
        if looks_blocked(resp):
            result.notes.append(f"BLOCKED mid-run status={resp.status_code} on {url}")
            result.status = "blocked"
            break
        rec = parse_article(resp.text, url)
        if rec["body_chars"] < 300:
            result.notes.append(f"thin body ({rec['body_chars']} chars): {url}")
            continue
        rec["is_government"] = is_government(rec)
        rec["crawled_at"] = datetime.now(timezone.utc).isoformat()
        records.append(rec)
        if rec["is_government"]:
            result.government_hits += 1
        if i % 25 == 0:
            log.info("fetched %d/%d articles", i, len(fresh))

    result.articles_fetched = len(records)
    if result.status == "ok" and result.articles_fetched == 0:
        result.status = "empty"
    return _dump(result, records)


def _dump(result: CrawlResult, records: list[dict]) -> CrawlResult:
    config.STAGING_DIR.mkdir(parents=True, exist_ok=True)
    path = config.STAGING_DIR / f"crawl_{result.run_id}.json"
    payload = {
        "run_id": result.run_id,
        "source": config.BASE_URL,
        "crawled_at": datetime.now(timezone.utc).isoformat(),
        "stats": result.as_dict(),
        "records": records,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    result.staging_path = str(path)
    log.info("wrote %d records to %s", len(records), path)
    return result
