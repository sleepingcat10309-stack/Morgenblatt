#!/usr/bin/env python3
"""Morgenblatt Cloud Generator – Deep Web-Search, Präferenzen, Reddit/X/GitHub & kostenloser Cloud-LLM-Generator."""
import datetime
import html
import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from zoneinfo import ZoneInfo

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


def clean(text: str, limit: int = 340) -> str:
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


def web_search_news(query: str, label: str, section: str, limit: int = 6):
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
                    "title": clean(title, 220),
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
                title = clean(m.group(2), 200)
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
        paras = [clean(p, 260) for p in re.findall(r"<p[^>]*>(.*?)</p>", body, re.S | re.I)]
        good = [p for p in paras if len(p) > 65][:3]
        if good:
            item["article_excerpt"] = " ".join(good)[:750]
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
                    "title": clean(p.get("title", ""), 200),
                    "summary": clean(p.get("selftext", ""), 260),
                    "url": "https://www.reddit.com" + p.get("permalink", ""),
                    "image_url": img,
                    "score": p.get("score", 0),
                })
        except Exception:
            pass

    # 2. Live Web-Search für X (Twitter), Produkt-Launches & Wunsch-Themen (z. B. Ökologie, Zukunftstechnologie)
    items.extend(web_search_news('(x.com OR twitter) AND (AI OR OpenAI OR Anthropic OR Nvidia OR LLM) when:1d', "Web-Suche · X/Tech", "tech", 6))
    items.extend(web_search_news('(announced OR launches OR released) AND (AI OR chip OR hardware OR robotics) when:1d', "Web-Suche · Launches", "tech", 5))
    topic_queries = {
        "Ökologie & Klima-Tech": ("(climate tech OR clean energy OR battery breakthrough OR ecology) when:2d", "Web-Suche · Ökologie", "tech"),
        "Zukunftstechnologie": ("(quantum computing OR fusion energy OR biotech OR humanoid robot) when:2d", "Web-Suche · Zukunft", "tech"),
        "Raumfahrt & Wissenschaft": ("(SpaceX OR NASA OR astronomy OR science breakthrough) when:2d", "Web-Suche · Raumfahrt", "tech"),
    }
    for t_name, (q_str, lbl, sec) in topic_queries.items():
        if t_name in preferred_topics:
            items.extend(web_search_news(q_str, lbl, sec, 4))

    # 3. Live Web-Search für aktive Update-Dossiers
    for d in active_dossiers[:5]:
        topic_q = re.sub(r"[:–—/]+", " ", d.get("topic", ""))[:65]
        if topic_q:
            items.extend(web_search_news(f"{topic_q} when:2d", f"Dossier-Suche · {d['dossier_id']}", "updates", 3))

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
                "summary": clean(r.get("description") or "", 220),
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
                        "title": clean(st["title"], 200),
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
                    "title": clean(title, 200),
                    "summary": clean(desc, 240),
                    "url": link.strip(),
                    "image_url": img,
                })
        except Exception:
            pass

    # 7. Deep-Read: Top-Artikel öffnen (Volltext + og:image Produktfotos)
    deep_candidates = [it for it in items if it.get("source") in ("TechCrunch", "The Verge", "Heise", "Tagesschau Wirtschaft", "OÖN", "ORF News", "Hacker News")][:16]
    for it in deep_candidates:
        enrich_article_deep(it)

    return items


def extract_json(text: str) -> dict:
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    json_str = m.group(1) if m else text[text.find("{"):text.rfind("}") + 1]
    return json.loads(json_str)


def call_openai_compat(url: str, model: str, prompt: str, api_key: str = "", extra_headers: dict = None) -> dict:
    headers = {"Content-Type": "application/json", "User-Agent": UA_BROWSER}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if extra_headers:
        headers.update(extra_headers)
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Du bist Chefredakteur der modernen deutschsprachigen Tageszeitung Morgenblatt. Antworte ausschließlich mit einem einzigen gültigen JSON-Objekt ohne Markdown-Prosa drumherum."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.4,
    }
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=200, context=CTX) as r:
        raw = r.read().decode("utf-8", errors="ignore")
    res = json.loads(raw)
    content = res["choices"][0]["message"]["content"]
    print(f"Generiert mit {url} ({model}, {len(content)} Zeichen)", flush=True)
    return extract_json(content)


def call_gemini(prompt: str, api_key: str) -> dict:
    model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": {"temperature": 0.4},
    }
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=180, context=CTX) as r:
        res = json.loads(r.read().decode("utf-8"))
    parts = res["candidates"][0]["content"]["parts"]
    text = "\n".join(p.get("text", "") for p in parts if "text" in p).strip()
    return extract_json(text)


def generate_with_best_provider(prompt: str) -> dict:
    errors = []
    # 1. Optional konfigurierte kostenlose API-Keys (falls hinterlegt)
    if os.environ.get("GEMINI_API_KEY", "").strip():
        try:
            return call_gemini(prompt, os.environ["GEMINI_API_KEY"].strip())
        except Exception as e:
            errors.append(f"Gemini: {e}")

    if os.environ.get("GROQ_API_KEY", "").strip():
        try:
            return call_openai_compat("https://api.groq.com/openai/v1/chat/completions", "llama-3.3-70b-versatile", prompt, os.environ["GROQ_API_KEY"].strip())
        except Exception as e:
            errors.append(f"Groq: {e}")

    if os.environ.get("OPENROUTER_API_KEY", "").strip():
        try:
            return call_openai_compat("https://openrouter.ai/api/v1/chat/completions", "openrouter/free", prompt, os.environ["OPENROUTER_API_KEY"].strip(), {"HTTP-Referer": "https://sleepingcat10309-stack.github.io/Morgenblatt/"})
        except Exception as e:
            errors.append(f"OpenRouter: {e}")

    # 2. Live-verifizierter Zero-Key-Cloud-Generator (Pollinations OpenAI-kompatibel – kein API-Key nötig!)
    for model in ["openai", "openai-large", "mistral"]:
        try:
            return call_openai_compat("https://text.pollinations.ai/openai", model, prompt)
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")[:220]
            print(f"Pollinations ({model}) HTTP {e.code}: {err_body}", file=sys.stderr, flush=True)
            errors.append(f"Pollinations/{model} HTTP {e.code}")
        except Exception as e:
            print(f"Pollinations ({model}) Fehler: {e}", file=sys.stderr, flush=True)
            errors.append(f"Pollinations/{model}: {e}")

    raise RuntimeError("Alle Cloud-LLM-Provider fehlgeschlagen: " + " | ".join(errors))


def download_image(url: str, dest: Path) -> bool:
    try:
        data = http_get(url, timeout=12)
        if len(data) < 1500:
            return False
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return True
    except Exception:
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
    enriched_count = sum(1 for i in raw_items if i.get("article_excerpt"))
    img_count = sum(1 for i in raw_items if i.get("image_url"))
    print(f"Gesammelt: {len(raw_items)} Meldungen ({enriched_count} tief gelesen, {img_count} mit Bild)", flush=True)

    by_sec = {"tech": [], "updates": [], "oesterreich": [], "welt_wirtschaft": []}
    for it in raw_items:
        compact = {
            "source": it.get("source"),
            "section": it.get("section"),
            "title": it.get("title"),
            "info": (it.get("article_excerpt") or it.get("summary") or "")[:320],
            "url": it.get("url"),
            "image_url": it.get("image_url"),
        }
        by_sec.setdefault(it.get("section", "tech"), []).append(compact)
    curated_raw = by_sec["tech"][:22] + by_sec["updates"][:6] + by_sec["oesterreich"][:6] + by_sec["welt_wirtschaft"][:7]

    prompt = f"""Erstelle Ausgabe Nr. {next_num} der deutschsprachigen Tageszeitung „Morgenblatt“ (Datum {today}).

LESER-PRÄFERENZEN (BESONDERS PRIORISIEREN!):
- Gewünschte Themen: {json.dumps(preferred_topics, ensure_ascii=False)}
- Gewünschte Länge: {length_mode}
- Redaktions-Notiz vom Leser: {user_note or "Keine"}

REGELN (STRENG EINHALTEN):
1. Sprache: Deutsch, seriöser moderner Zeitungsstil, fundiert (2-3 Absätze pro Artikel – nutze die gelieferten info-Details!).
2. KEINE DUPLIKATE: Wiederhole NICHTS aus 'BEREITS BERICHTET', außer es gibt eine wirklich neue Entwicklung für die Updates-Seite!
3. REIHENFOLGE DER SEITEN:
   - Seite 1 (front_page.toc): Themenweiser mit Seitenzahlen – besondere Highlights NUR über "underlined": true markieren (kein "HIGHLIGHT"-Wort!).
   - Seiten 2-3 (section: "tech"): Tech mit höchster Priorität auf Reddit, X/Twitter, GitHub & den gewählten Wunsch-Themen.
   - Seite 4 (section: "updates"): Updates & Dossiers – nur echte neue Entwicklungen + 1 Satz "recap", status: "active" oder "concluded".
   - Seite 5 (section: "oesterreich"): Österreich.
   - Seite 6 (section: "welt_wirtschaft"): Welt & Wirtschaft (Fokus Wirtschaft & Märkte).
4. SPANNUNGSBOGEN: Verteile die coolsten/besten Themen gleichmäßig über die Seiten – nicht alle direkt hintereinander!
5. BILDER: Übernimm echte image_url aus den Rohdaten (z. B. Reddit-Bilder, Produktfotos, GitHub-Previews, Pressefotos) als "image": {{"source_url": "...", "caption": "...", "credit": "..."}}. Ohne echtes Bild einfach "image" weglassen.

BEREITS BERICHTET (NICHT WIEDERHOLEN):
{json.dumps(covered.get("items", [])[-55:], ensure_ascii=False)}

LAUFENDE DOSSIERS:
{json.dumps(dossiers.get("dossiers", []), ensure_ascii=False)}

ROHDATEN & DEEP-RESEARCH-AUSZÜGE VON HEUTE:
{json.dumps(curated_raw, ensure_ascii=False)}

Gib AUSSCHLIESSLICH dieses JSON-Format zurück:
{{
  "edition": {{
    "edition_number": {next_num},
    "date": "{edition_id}",
    "published_at": "{today}T05:00:00+01:00",
    "title": "Morgenblatt",
    "front_page": {{
      "lead_story_id": "tech-1",
      "toc": [{{"section": "TECH", "headline": "...", "page": 1, "underlined": true, "article_id": "tech-1"}}]
    }},
    "pages": [
      {{
        "page_number": 2,
        "section": "tech",
        "section_label": "Tech · Reddit, X & KI",
        "articles": [
          {{
            "id": "tech-1",
            "kicker": "KATEGORIE",
            "headline": "...",
            "subheadline": "...",
            "body": ["Absatz 1...", "Absatz 2..."],
            "is_highlight": true,
            "image": {{"source_url": "https://...", "caption": "...", "credit": "..."}},
            "sources": [{{"label": "Quelle", "url": "https://..."}}]
          }}
        ]
      }}
    ]
  }},
  "new_covered": [{{"date": "{today}", "id": "tech-1", "topic": "Kurzbeschreibung"}}],
  "updated_dossiers": [{{"dossier_id": "...", "topic": "...", "status": "active", "last_updated": "{today}", "summary": "..."}}]
}}"""

    result = generate_with_best_provider(prompt)
    edition = result["edition"]
    edition["date"] = edition_id
    ed_dir = ROOT / "public" / "editions" / edition_id
    img_dir = ed_dir / "images"
    ed_dir.mkdir(parents=True, exist_ok=True)

    for pg in edition.get("pages", []):
        for art in pg.get("articles", []):
            img = art.get("image")
            if isinstance(img, dict) and img.get("source_url"):
                ext = ".png" if ".png" in img["source_url"].lower() else ".jpg"
                fname = f"{re.sub(r'[^a-zA-Z0-9_-]', '', art.get('id', 'img'))}{ext}"
                if download_image(img["source_url"], img_dir / fname):
                    img["path"] = f"images/{fname}"
                    img["remote_url"] = img.pop("source_url")
                else:
                    art.pop("image", None)

    (ed_dir / "edition.json").write_text(json.dumps(edition, ensure_ascii=False, indent=2), encoding="utf-8")

    lead_hl = next((t["headline"] for t in edition.get("front_page", {}).get("toc", []) if t.get("article_id") == edition.get("front_page", {}).get("lead_story_id")), f"Ausgabe Nr. {next_num}")
    index["latest"] = edition_id
    index["editions"].insert(0, {"edition_number": next_num, "date": edition_id, "headline": lead_hl})
    INDEX_PATH.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")

    covered["items"].extend(result.get("new_covered", []))
    covered["items"] = covered["items"][-250:]
    COVERED_PATH.write_text(json.dumps(covered, ensure_ascii=False, indent=2), encoding="utf-8")

    if result.get("updated_dossiers"):
        by_id = {d["dossier_id"]: d for d in dossiers.get("dossiers", [])}
        for ud in result["updated_dossiers"]:
            by_id[ud["dossier_id"]] = ud
        dossiers["dossiers"] = list(by_id.values())
        DOSSIERS_PATH.write_text(json.dumps(dossiers, ensure_ascii=False, indent=2), encoding="utf-8")

    if user_note:
        CONFIG["user_note_for_next_edition"] = ""
        CONFIG_PATH.write_text(json.dumps(CONFIG, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Ausgabe Nr. {next_num} ({edition_id}) erfolgreich erstellt!", flush=True)


if __name__ == "__main__":
    main()
