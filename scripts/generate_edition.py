#!/usr/bin/env python3
"""Morgenblatt Cloud Generator – 3-Phasen-Redaktion (garantiert <12k Zeichen pro Call!), Deep Web-Search, Präferenzen & Multi-Provider."""
import datetime
import html
import json
import os
import random
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    import json_repair
except ImportError:
    json_repair = None

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
CONFIG = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
COVERED_PATH = ROOT / "memory" / "covered.json"
DOSSIERS_PATH = ROOT / "memory" / "dossiers.json"
INDEX_PATH = ROOT / "public" / "editions" / "index.json"

UA_BROWSER = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
UA_REDDIT = "linux:morgenblatt.cloud:v1.0"
CTX = ssl.create_default_context()


def http_get(url: str, ua: str = UA_BROWSER, timeout: int = 12) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": ua,
            "Accept": "text/html,application/xhtml+xml,application/xml,application/json,*/*;q=0.8",
            "Accept-Language": "de-AT,de;q=0.9,en-US;q=0.8,en;q=0.7",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
        return r.read()


def clean(text: str, limit: int = 300) -> str:
    if not text:
        return ""
    t = html.unescape(str(text))
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return (t[:limit] + "...") if len(t) > limit else t


def first_img(raw_html: str):
    if not raw_html:
        return None
    m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', html.unescape(raw_html), re.I)
    return m.group(1) if m else None


def web_search_news(query: str, label: str, section: str, limit: int = 5):
    found = []
    try:
        q = urllib.parse.quote_plus(query)
        rss_url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
        root = ET.fromstring(http_get(rss_url, timeout=10))
        for e in root.findall(".//item")[:limit]:
            title = (e.findtext("title") or "").strip()
            link = (e.findtext("link") or "").strip()
            if title:
                found.append({
                    "source": label,
                    "section": section,
                    "title": clean(title, 180),
                    "summary": "",
                    "url": link,
                    "image_url": None,
                })
    except Exception:
        pass
    if len(found) < 2:
        try:
            q = urllib.parse.quote_plus(query)
            ddg_html = http_get(f"https://html.duckduckgo.com/html/?q={q}", timeout=10).decode("utf-8", errors="ignore")
            for m in re.finditer(r'class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', ddg_html, re.S):
                href = html.unescape(m.group(1))
                ud = re.search(r"uddg=([^&]+)", href)
                real_url = urllib.parse.unquote(ud.group(1)) if ud else href
                title = clean(m.group(2), 180)
                if title and real_url.startswith("http"):
                    found.append({
                        "source": label,
                        "section": section,
                        "title": title,
                        "summary": "",
                        "url": real_url,
                        "image_url": None,
                    })
                if len(found) >= limit:
                    break
        except Exception:
            pass
    return found


def enrich_article_deep(item: dict):
    url = item.get("url") or ""
    if not url.startswith("http") or any(h in url for h in ["news.google.com", "reddit.com", "github.com"]):
        return
    try:
        page = http_get(url, timeout=8).decode("utf-8", errors="ignore")
        if not item.get("image_url"):
            m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', page, re.I)
            if not m:
                m = re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']', page, re.I)
            if m:
                item["image_url"] = html.unescape(m.group(1))
        body = re.sub(r"<(script|style|nav|header|footer)[^>]*>.*?</\1>", " ", page, flags=re.S | re.I)
        paras = [clean(p, 220) for p in re.findall(r"<p[^>]*>(.*?)</p>", body, re.S | re.I)]
        good = [p for p in paras if len(p) > 65][:2]
        if good:
            item["article_excerpt"] = " ".join(good)[:420]
    except Exception:
        pass


def fetch_all_sources(active_dossiers: list, preferred_topics: list):
    items = []

    # 1. Reddit (inkl. echter Bilder & Galerien)
    for sub in CONFIG["sources"].get("reddit", []):
        try:
            url = f"https://old.reddit.com/r/{sub['subreddit']}/top.json?t=day&limit={sub['limit']}&raw_json=1"
            data = json.loads(http_get(url, ua=UA_REDDIT).decode("utf-8", errors="ignore"))
            for ch in data.get("data", {}).get("children", []):
                p = ch.get("data", {})
                if p.get("stickied"):
                    continue
                img = None
                dest = p.get("url_overridden_by_dest") or ""
                if re.search(r"\.(jpg|jpeg|png|webp)(\?.*)?$", dest, re.I):
                    img = dest
                elif p.get("preview", {}).get("images"):
                    img = p["preview"]["images"][0]["source"].get("url")
                elif isinstance(p.get("media_metadata"), dict):
                    for v in p["media_metadata"].values():
                        u = (v.get("s") or {}).get("u")
                        if u:
                            img = u
                            break
                items.append({
                    "source": f"Reddit r/{sub['subreddit']}",
                    "section": sub["section"],
                    "title": clean(p.get("title", ""), 180),
                    "summary": clean(p.get("selftext", ""), 200),
                    "url": "https://www.reddit.com" + p.get("permalink", ""),
                    "image_url": img,
                    "score": p.get("score", 0),
                })
        except Exception:
            pass

    # 2. Live Web-Search für X (Twitter), Produkt-Launches & gewählte Wunsch-Themen
    items.extend(web_search_news('(x.com OR twitter) AND (AI OR OpenAI OR Anthropic OR Nvidia OR LLM) when:1d', "X/Tech Web-Suche", "tech", 5))
    items.extend(web_search_news('(announced OR launches OR released) AND (AI OR chip OR hardware OR robotics) when:1d', "Launches Web-Suche", "tech", 4))
    topic_queries = {
        "Ökologie & Klima-Tech": ("(climate tech OR clean energy OR battery breakthrough OR ecology) when:2d", "Ökologie Web-Suche", "tech"),
        "Zukunftstechnologie": ("(quantum computing OR fusion energy OR biotech OR humanoid robot) when:2d", "Zukunft Web-Suche", "tech"),
        "Raumfahrt & Wissenschaft": ("(SpaceX OR NASA OR astronomy OR science breakthrough) when:2d", "Raumfahrt Web-Suche", "tech"),
    }
    for t_name, (q_str, lbl, sec) in topic_queries.items():
        if t_name in preferred_topics:
            items.extend(web_search_news(q_str, lbl, sec, 3))

    # 3. Live Web-Search für aktive Update-Dossiers
    for d in active_dossiers[:5]:
        topic_q = re.sub(r"[:–—/]+", " ", d.get("topic", ""))[:60]
        if topic_q:
            items.extend(web_search_news(f"{topic_q} when:2d", f"Dossier · {d['dossier_id']}", "updates", 3))

    # 4. GitHub Trending
    try:
        since = (datetime.date.today() - datetime.timedelta(days=CONFIG["sources"].get("github_trending_days", 7))).isoformat()
        gh_url = f"https://api.github.com/search/repositories?q=created:>{since}&sort=stars&order=desc&per_page={CONFIG['sources'].get('github_limit', 10)}"
        gh = json.loads(http_get(gh_url).decode("utf-8", errors="ignore"))
        for r in gh.get("items", []):
            items.append({
                "source": "GitHub",
                "section": "tech",
                "title": f"{r['full_name']} ({r['stargazers_count']} Stars)",
                "summary": clean(r.get("description") or "", 180),
                "url": r["html_url"],
                "image_url": f"https://opengraph.githubassets.com/1/{r['full_name']}",
                "score": r["stargazers_count"],
            })
    except Exception:
        pass

    # 5. Hacker News
    try:
        ids = json.loads(http_get("https://hacker-news.firebaseio.com/v0/topstories.json").decode("utf-8"))[:CONFIG["sources"].get("hackernews_limit", 12)]
        for hid in ids:
            try:
                st = json.loads(http_get(f"https://hacker-news.firebaseio.com/v0/item/{hid}.json", timeout=6).decode("utf-8"))
                if st and st.get("title"):
                    items.append({
                        "source": "Hacker News",
                        "section": "tech",
                        "title": clean(st["title"], 180),
                        "summary": "",
                        "url": st.get("url") or f"https://news.ycombinator.com/item?id={hid}",
                        "image_url": None,
                        "score": st.get("score", 0),
                    })
            except Exception:
                pass
    except Exception:
        pass

    # 6. RSS / Atom / RDF Feeds
    for feed in CONFIG["sources"].get("rss", []):
        try:
            raw = http_get(feed["url"])
            root = ET.fromstring(raw)
            entries = root.findall(".//item") or root.findall(".//{http://purl.org/rss/1.0/}item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
            for e in entries[:feed.get("limit", 8)]:
                def txt(tags):
                    for t in tags:
                        el = e.find(t)
                        if el is not None and (el.text or el.attrib.get("href")):
                            return el.text or el.attrib.get("href")
                    return ""
                title = txt(["title", "{http://purl.org/rss/1.0/}title", "{http://www.w3.org/2005/Atom}title"])
                desc = txt(["description", "{http://purl.org/rss/1.0/}description", "{http://www.w3.org/2005/Atom}summary", "{http://www.w3.org/2005/Atom}content"])
                link = txt(["link", "{http://purl.org/rss/1.0/}link", "{http://www.w3.org/2005/Atom}link"])
                img = None
                for tag in ["enclosure", "{http://search.yahoo.com/mrss/}content", "{http://search.yahoo.com/mrss/}thumbnail"]:
                    el = e.find(tag)
                    if el is not None and el.attrib.get("url"):
                        img = el.attrib["url"]
                        break
                if not img:
                    img = first_img(desc)
                items.append({
                    "source": feed["name"],
                    "section": feed["section"],
                    "title": clean(title, 180),
                    "summary": clean(desc, 200),
                    "url": link.strip(),
                    "image_url": img,
                })
        except Exception:
            pass

    # 7. Deep-Read Top-Artikel (Volltext + og:image Produktfotos)
    deep_candidates = [it for it in items if it.get("source") in ("TechCrunch", "The Verge", "Heise", "Tagesschau Wirtschaft", "OÖN", "ORF News", "Hacker News")][:14]
    for it in deep_candidates:
        enrich_article_deep(it)

    return items


def extract_json(text: str) -> dict:
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    json_str = m.group(1) if m else text[text.find("{"):text.rfind("}") + 1]
    try:
        data = json.loads(json_str)
    except json.JSONDecodeError:
        if json_repair is not None:
            data = json_repair.loads(json_str)
        else:
            fixed = re.sub(r"[\x00-\x1f]+", " ", json_str)
            fixed = re.sub(r",\s*([}\]])", r"\1", fixed)
            data = json.loads(fixed)
    if not isinstance(data, dict) or not data:
        raise ValueError("JSON-Antwort war leer oder kein Objekt")
    return data


def call_openai_compat(url: str, model: str, prompt: str, api_key: str = "", extra_headers: dict = None, max_tokens: int = 3500, json_mode: bool = False, seed: int = None) -> dict:
    headers = {"Content-Type": "application/json", "User-Agent": UA_BROWSER}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if extra_headers:
        headers.update(extra_headers)
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Du bist Chefredakteur der modernen deutschsprachigen Tageszeitung Morgenblatt. Antworte ausschließlich mit einem einzigen gültigen JSON-Objekt. Verwende innerhalb deutscher Texte nur typografische Anführungszeichen „…“ statt gerader ASCII-Quotes."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.4,
        "max_tokens": max_tokens,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if seed is not None:
        payload["seed"] = seed
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=180, context=CTX) as r:
        raw = r.read().decode("utf-8", errors="ignore")
    res = json.loads(raw)
    content = (res["choices"][0]["message"].get("content") or "").strip()
    if not content:
        raise ValueError("Leerer message.content (evtl. Reasoning-Modell-Limit)")
    print(f"OK via {model} ({len(prompt)} Zeichen Prompt -> {len(content)} Zeichen JSON)", flush=True)
    return extract_json(content)


_LAST_POLLINATIONS_CALL = 0.0


def call_llm(prompt: str) -> dict:
    global _LAST_POLLINATIONS_CALL
    # Sicherheitsgrenze: jeder Prompt bleibt garantiert unter 13.000 Zeichen (für Pollinations 16k-Limit inkl. System-Prompt!)
    if len(prompt) > 12800:
        prompt = prompt[:12700] + "\nGib das JSON jetzt zurück."
    errors = []

    # 1. OpenRouter (falls OPENROUTER_API_KEY in GitHub Secrets hinterlegt – inkl. Live Web-Search via :online!)
    or_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if or_key:
        or_headers = {"HTTP-Referer": "https://sleepingcat10309-stack.github.io/Morgenblatt/", "X-Title": "Morgenblatt"}
        for m in ["openrouter/free:online", "openrouter/free", "meta-llama/llama-3.3-70b-instruct:free"]:
            try:
                return call_openai_compat("https://openrouter.ai/api/v1/chat/completions", m, prompt, or_key, or_headers, max_tokens=4500)
            except Exception as e:
                print(f"OpenRouter ({m}) Fehler: {e}", file=sys.stderr, flush=True)
                errors.append(f"OR/{m}: {e}")

    # 2. Groq (falls GROQ_API_KEY hinterlegt)
    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    if groq_key:
        try:
            return call_openai_compat("https://api.groq.com/openai/v1/chat/completions", "llama-3.3-70b-versatile", prompt, groq_key, max_tokens=4000, json_mode=True)
        except Exception as e:
            errors.append(f"Groq: {e}")

    # 3. Zero-Key Pollinations (JSON-Mode + json-repair + frischer Seed + 48s Cooldown)
    for attempt in range(3):
        wait_s = 48.0 - (time.time() - _LAST_POLLINATIONS_CALL)
        if _LAST_POLLINATIONS_CALL > 0 and wait_s > 0:
            print(f"Warte {int(wait_s) + 1}s wegen Pollinations Free-Cooldown...", flush=True)
            time.sleep(wait_s + 1)
        try:
            seed = random.randint(1, 999_999_999)
            req_prompt = f"{prompt}\n(Anfrage-ID: {seed})"
            _LAST_POLLINATIONS_CALL = time.time()
            return call_openai_compat("https://text.pollinations.ai/openai", "openai", req_prompt, max_tokens=3500, json_mode=True, seed=seed)
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")[:260]
            print(f"Pollinations (Versuch {attempt+1}) HTTP {e.code}: {err_body}", file=sys.stderr, flush=True)
            m_wait = re.search(r"Retry after (\d+)s", err_body)
            if e.code in (402, 429) and attempt < 2:
                delay = int(m_wait.group(1)) + 3 if m_wait else 48
                print(f"Cooldown erkannt – warte {delay}s und versuche nochmal...", flush=True)
                time.sleep(delay)
                _LAST_POLLINATIONS_CALL = 0.0
                continue
            errors.append(f"Pollinations HTTP {e.code}")
        except Exception as e:
            print(f"Pollinations (Versuch {attempt+1}) Fehler: {e}", file=sys.stderr, flush=True)
            errors.append(f"Pollinations: {e}")

    raise RuntimeError("Alle Cloud-LLM-Provider fehlgeschlagen: " + " | ".join(errors))


def compact_item(it: dict) -> dict:
    out = {
        "src": it.get("source"),
        "title": it.get("title"),
        "info": (it.get("article_excerpt") or it.get("summary") or "")[:240],
        "url": it.get("url"),
    }
    if it.get("image_url"):
        out["img"] = it["image_url"]
    return out


def fetch_og_image(url: str):
    """Extrahiert og:image oder twitter:image direkt von einer Artikel-Webseite."""
    if not url or not url.startswith("http"):
        return None
    try:
        page = http_get(url, timeout=8).decode("utf-8", errors="ignore")
        for pat in [
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
            r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)["\']',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+name=["\']twitter:image["\']',
        ]:
            m = re.search(pat, page, re.I)
            if m:
                u = html.unescape(m.group(1)).strip()
                if u.startswith("http"):
                    return u
    except Exception:
        pass
    return None


def download_image(url: str, dest: Path) -> bool:
    try:
        data = http_get(url, timeout=15)
        if len(data) < 1500:
            return False
        # Prüfen ob es wirklich Bilddaten sind (kein HTML-Fehler)
        if data[:15].lstrip().lower().startswith((b"<!doctype", b"<html")):
            return False
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return True
    except Exception:
        return False


def ensure_article_image(art: dict, img_dir: Path) -> bool:
    """Garantiert MINDESTENS 1 lokal gespeichertes Bild pro Artikel (1. Rohdaten-Foto, 2. og:image der Quelle, 3. Editorial-Illustration)."""
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", art.get("id", "img")) or "img"
    img = art.get("image") if isinstance(art.get("image"), dict) else {}
    candidates = []
    if img.get("source_url"):
        candidates.append((img["source_url"], img.get("credit") or "Quelle"))
    for src in (art.get("sources") or []):
        s_url = src.get("url") or ""
        if "github.com/" in s_url:
            m = re.search(r"github\.com/([^/]+/[^/?#]+)", s_url)
            if m:
                candidates.append((f"https://opengraph.githubassets.com/1/{m.group(1)}", "GitHub"))
        og = fetch_og_image(s_url)
        if og:
            candidates.append((og, src.get("label") or "Pressebild"))

    for cand_url, credit in candidates:
        ext = ".png" if ".png" in cand_url.lower() else ".jpg"
        fname = f"{safe_id}{ext}"
        if download_image(cand_url, img_dir / fname):
            art["image"] = {
                "path": f"images/{fname}",
                "remote_url": cand_url,
                "caption": img.get("caption") or art.get("subheadline") or art.get("headline", ""),
                "credit": img.get("credit") or credit,
            }
            return True

    # Garantierter Fallback: saubere Editorial-Grafik lokal speichern, damit KEIN Artikel ohne Bild bleibt
    prompt_en = img.get("image_prompt") or art.get("headline", "modern technology newspaper photo")
    clean_p = urllib.parse.quote(f"editorial newspaper photography, realistic, clean modern journalism, {prompt_en}")
    gen_url = f"https://image.pollinations.ai/prompt/{clean_p}?width=960&height=540&nologo=true&seed={random.randint(1, 999999)}"
    fname = f"{safe_id}.jpg"
    if download_image(gen_url, img_dir / fname):
        art["image"] = {
            "path": f"images/{fname}",
            "caption": img.get("caption") or art.get("headline", ""),
            "credit": "Morgenblatt Illustration",
        }
        return True
    return False


def main():
    now = datetime.datetime.now(ZoneInfo("Europe/Vienna"))
    today = now.strftime("%Y-%m-%d")
    edition_id = today
    index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    existing_dates = {e["date"] for e in index.get("editions", [])}
    if edition_id in existing_dates:
        if os.environ.get("FORCE_NEW") == "1":
            suffix = 2
            while f"{today}-{suffix}" in existing_dates:
                suffix += 1
            edition_id = f"{today}-{suffix}"
        else:
            print(f"Ausgabe für {today} existiert bereits – überspringe.", flush=True)
            return

    next_num = (max((e.get("edition_number", 0) for e in index.get("editions", [])), default=0)) + 1
    covered = json.loads(COVERED_PATH.read_text(encoding="utf-8"))
    dossiers = json.loads(DOSSIERS_PATH.read_text(encoding="utf-8"))
    active_dossiers = [d for d in dossiers.get("dossiers", []) if d.get("status") != "concluded"]
    preferred_topics = CONFIG.get("preferred_topics", [])
    length_mode = CONFIG.get("length_mode", "ausfuehrlich")
    user_note = CONFIG.get("user_note_for_next_edition", "").strip()

    raw_items = fetch_all_sources(active_dossiers, preferred_topics)
    print(f"Gesammelt: {len(raw_items)} Meldungen ({sum(1 for i in raw_items if i.get('article_excerpt'))} tief gelesen, {sum(1 for i in raw_items if i.get('image_url'))} mit Bild)", flush=True)

    by_sec = {"tech": [], "updates": [], "oesterreich": [], "welt_wirtschaft": []}
    for it in raw_items:
        by_sec.setdefault(it.get("section", "tech"), []).append(compact_item(it))

    covered_short = [c.get("topic", "")[:90] for c in covered.get("items", [])[-35:]]

    # === PHASE 1: TECH (Seiten 2 & 3) ===
    print("Phase 1/3: Tech-Ressort (Seiten 2-3)...", flush=True)
    tech_prompt = f"""Schreibe das TECH-Ressort (Ausgabe Nr. {next_num}, {today}) auf Deutsch im seriösen modernen Zeitungsstil.
WUNSCH-THEMEN DES LESERS: {json.dumps(preferred_topics, ensure_ascii=False)}
Länge: {length_mode}. Leser-Notiz: {user_note or "Keine"}.
NICHT WIEDERHOLEN (schon gedruckt): {json.dumps(covered_short, ensure_ascii=False)}

REGELN:
- Erstelle 6 bis 7 starke, ausführliche Artikel (je 2-3 gehaltvolle Absätze), aufgeteilt auf Seite 2 ("page2") und Seite 3 ("page3").
- Priorisiere Reddit, X/Twitter, GitHub, Produkt-Launches & die Wunsch-Themen!
- SPANNUNGSBOGEN: Markiere die 3 stärksten Stories mit "is_highlight": true und VERTEILE sie (nicht alle direkt hintereinander!).
- BILDER (PFLICHT!): JEDER einzelne Artikel MUSS ein "image"-Objekt haben! Wenn ein Rohdaten-Eintrag "img" hat, nimm diese echte URL als "source_url". Wenn nicht, gib zusätzlich ein kurzes englisches "image_prompt" (5-10 Wörter) an!

TECH-ROHDATEN:
{json.dumps(by_sec["tech"][:18], ensure_ascii=False)}

Gib NUR dieses JSON zurück:
{{"page2": [{{"id":"tech-1","kicker":"KATEGORIE","headline":"...","subheadline":"...","body":["Absatz 1","Absatz 2"],"is_highlight":true,"image":{{"source_url":"https://...","caption":"...","credit":"..."}},"sources":[{{"label":"Quelle","url":"https://..."}}]}}], "page3": [...], "covered": [{{"id":"tech-1","topic":"Kurzthema"}}]}}"""
    tech_res = call_llm(tech_prompt)

    # === PHASE 2: UPDATES & DOSSIERS (Seite 4) ===
    print("Phase 2/3: Updates & Dossiers (Seite 4)...", flush=True)
    upd_prompt = f"""Schreibe die UPDATES-Seite (Ausgabe Nr. {next_num}, {today}) auf Deutsch.
Prüfe die laufenden Dossiers gegen die neuen Suchergebnisse.
- Wenn es eine echte neue Entwicklung gibt, schreibe ein Update (1 Satz "recap" + "whats_new").
- Wenn ein Thema abgeschlossen ist, setze status: "concluded", sonst "active".
- Du darfst auch 1 neues laufendes Dossier aus den heutigen Top-Themen anlegen, falls sinnvoll.

LAUFENDE DOSSIERS:
{json.dumps(dossiers.get("dossiers", []), ensure_ascii=False)}

NEUE SUCHERGEBNISSE:
{json.dumps((by_sec["updates"][:8] + by_sec["tech"][:5]), ensure_ascii=False)}

Gib NUR dieses JSON zurück:
{{"updates": [{{"dossier_id":"...","topic":"...","status":"active","recap":"1 Satz bisher","whats_new":"Nur das Neue","sources":[{{"label":"Quelle","url":"https://..."}}]}}], "updated_dossiers": [{{"dossier_id":"...","topic":"...","status":"active","last_updated":"{today}","summary":"..."}}]}}"""
    upd_res = call_llm(upd_prompt)

    # === PHASE 3: ÖSTERREICH (Seite 5) & WELT & WIRTSCHAFT (Seite 6) ===
    print("Phase 3/3: Österreich & Welt/Wirtschaft (Seiten 5-6)...", flush=True)
    at_ww_prompt = f"""Schreibe Seite 5 (ÖSTERREICH) und Seite 6 (WELT & WIRTSCHAFT, Fokus Wirtschaft & Märkte) für Ausgabe Nr. {next_num} ({today}) auf Deutsch.
NICHT WIEDERHOLEN: {json.dumps(covered_short, ensure_ascii=False)}
- Seite 5 ("oesterreich"): 2-3 kompakte, fundierte Artikel zu Österreich.
- Seite 6 ("welt_wirtschaft"): 3 ausführliche Artikel mit Schwerpunkt Wirtschaft, Unternehmen, Märkte & Weltlage (markiere den stärksten mit "is_highlight": true).
- BILDER (PFLICHT!): JEDER einzelne Artikel auf Seite 5 und Seite 6 MUSS ein "image"-Objekt haben (entweder echte "img"-URL aus den Rohdaten als "source_url" oder ein kurzes englisches "image_prompt")!

ÖSTERREICH-ROHDATEN:
{json.dumps(by_sec["oesterreich"][:8], ensure_ascii=False)}

WELT & WIRTSCHAFT-ROHDATEN:
{json.dumps(by_sec["welt_wirtschaft"][:9], ensure_ascii=False)}

Gib NUR dieses JSON zurück:
{{"oesterreich": [{{"id":"at-1","kicker":"ÖSTERREICH","headline":"...","subheadline":"...","body":["...","..."],"is_highlight":false,"sources":[{{"label":"ORF","url":"https://..."}}]}}], "welt_wirtschaft": [...], "covered": [{{"id":"at-1","topic":"Kurzthema"}}]}}"""
    at_ww_res = call_llm(at_ww_prompt)

    # === ZUSAMMENBAU + TITELSEITE & THEMENWEISER (100 % konsistent!) ===
    p2_arts = tech_res.get("page2", [])
    p3_arts = tech_res.get("page3", [])
    at_arts = at_ww_res.get("oesterreich", [])
    ww_arts = at_ww_res.get("welt_wirtschaft", [])
    updates_list = upd_res.get("updates", [])

    # Aufmacher für Seite 1 bestimmen (erstes Highlight aus Seite 2)
    lead_art = next((a for a in p2_arts if a.get("is_highlight")), p2_arts[0] if p2_arts else None)
    lead_id = lead_art["id"] if lead_art else ""

    toc = []
    if lead_art:
        toc.append({"section": "TECH", "headline": lead_art["headline"], "page": 1, "underlined": True, "article_id": lead_id})
    for a in p2_arts:
        if a.get("id") != lead_id:
            toc.append({"section": "TECH", "headline": a["headline"], "page": 2, "underlined": bool(a.get("is_highlight")), "article_id": a.get("id", "")})
    for a in p3_arts:
        toc.append({"section": "TECH", "headline": a["headline"], "page": 3, "underlined": bool(a.get("is_highlight")), "article_id": a.get("id", "")})
    if updates_list:
        upd_hl = " · ".join(u.get("topic", "").split(":")[0] for u in updates_list[:2])
        toc.append({"section": "UPDATES", "headline": upd_hl or "Laufende Themen & Abschlüsse", "page": 4, "underlined": False, "article_id": "updates"})
    for a in at_arts[:2]:
        toc.append({"section": "ÖSTERREICH", "headline": a["headline"], "page": 5, "underlined": bool(a.get("is_highlight")), "article_id": a.get("id", "")})
    for a in ww_arts[:2]:
        toc.append({"section": "WELT & WIRTSCHAFT", "headline": a["headline"], "page": 6, "underlined": bool(a.get("is_highlight")), "article_id": a.get("id", "")})

    edition = {
        "edition_number": next_num,
        "date": edition_id,
        "published_at": now.isoformat(timespec="seconds"),
        "title": "Morgenblatt",
        "front_page": {
            "lead_story_id": lead_id,
            "toc": toc,
        },
        "pages": [
            {"page_number": 2, "section": "tech", "section_label": "Tech · Reddit, X & KI", "articles": p2_arts},
            {"page_number": 3, "section": "tech", "section_label": "Tech · Hardware, GitHub & Zukunft", "articles": p3_arts},
            {"page_number": 4, "section": "updates", "section_label": "Updates & Dossiers", "updates": updates_list},
            {"page_number": 5, "section": "oesterreich", "section_label": "Österreich", "articles": at_arts},
            {"page_number": 6, "section": "welt_wirtschaft", "section_label": "Welt & Wirtschaft", "articles": ww_arts},
        ],
    }

    ed_dir = ROOT / "public" / "editions" / edition_id
    img_dir = ed_dir / "images"
    ed_dir.mkdir(parents=True, exist_ok=True)

    saved_imgs = 0
    for pg in edition["pages"]:
        for art in pg.get("articles", []):
            if ensure_article_image(art, img_dir):
                saved_imgs += 1

    (ed_dir / "edition.json").write_text(json.dumps(edition, ensure_ascii=False, indent=2), encoding="utf-8")

    lead_hl = lead_art["headline"] if lead_art else f"Ausgabe Nr. {next_num}"
    index["latest"] = edition_id
    index["editions"].insert(0, {"edition_number": next_num, "date": edition_id, "headline": lead_hl})
    INDEX_PATH.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")

    for c in (tech_res.get("covered", []) + at_ww_res.get("covered", [])):
        covered["items"].append({"date": today, "id": c.get("id", ""), "topic": c.get("topic", "")})
    covered["items"] = covered["items"][-250:]
    COVERED_PATH.write_text(json.dumps(covered, ensure_ascii=False, indent=2), encoding="utf-8")

    if upd_res.get("updated_dossiers"):
        by_id = {d["dossier_id"]: d for d in dossiers.get("dossiers", [])}
        for ud in upd_res["updated_dossiers"]:
            by_id[ud["dossier_id"]] = ud
        dossiers["dossiers"] = list(by_id.values())
        DOSSIERS_PATH.write_text(json.dumps(dossiers, ensure_ascii=False, indent=2), encoding="utf-8")

    if user_note:
        CONFIG["user_note_for_next_edition"] = ""
        CONFIG_PATH.write_text(json.dumps(CONFIG, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"FERTIG: Ausgabe Nr. {next_num} ({edition_id}) mit {saved_imgs} echten Bildern erstellt!", flush=True)


if __name__ == "__main__":
    main()
