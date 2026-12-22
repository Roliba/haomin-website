#!/usr/bin/env python3
"""
HAOMIN 個人網站靜態建置工具（零外部套件，僅使用 Python 3 標準函式庫）

用法：
  python build.py              # 依 content/ 與 static/ 重新產出 dist/
  python build.py --serve      # 建置、開啟本機預覽伺服器，並在檔案變動時自動重建
  python build.py --check      # 僅檢查內容與圖片路徑，不覆寫 dist/
"""

from __future__ import annotations

import argparse
import functools
import html
import http.server
import re
import shutil
import socketserver
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
CONTENT_DIR = ROOT / "content"
WORKS_DIR = CONTENT_DIR / "works"
STATIC_DIR = ROOT / "static"
DIST_DIR = ROOT / "dist"


# ---------------------------------------------------------------------------
# Markdown & text parsing helpers
# ---------------------------------------------------------------------------

def strip_html_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    text = text.lstrip("\ufeff")
    match = re.match(r"^---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)", text, flags=re.DOTALL)
    if not match:
        return {}, text
    meta: dict[str, str] = {}
    for raw_line in match.group(1).splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" in line:
            key, val = line.split(":", 1)
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            meta[key.strip()] = val
    return meta, text[match.end():]


def parse_sections(body: str) -> dict[str, str]:
    """Split markdown body by `## Heading` lines into an ordered dict."""
    cleaned = strip_html_comments(body)
    sections: dict[str, str] = {}
    current_heading = ""
    buf: list[str] = []
    for line in cleaned.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            if current_heading or buf:
                sections[current_heading] = "\n".join(buf).strip()
            current_heading = m.group(1).strip()
            buf = []
        else:
            buf.append(line)
    if current_heading or buf:
        sections[current_heading] = "\n".join(buf).strip()
    return sections


def parse_kv_and_paragraphs(section_text: str) -> tuple[dict[str, str], list[str]]:
    """Extract leading `key: value` lines and remaining paragraphs."""
    kv: dict[str, str] = {}
    lines = section_text.splitlines()
    idx = 0
    while idx < len(lines):
        line = lines[idx].strip()
        if not line:
            idx += 1
            if kv:
                break
            continue
        m = re.match(r"^([a-zA-Z0-9_]+):\s*(.*)$", line)
        if m:
            kv[m.group(1)] = m.group(2).strip()
            idx += 1
        else:
            break
    rest = "\n".join(lines[idx:]).strip()
    paragraphs = split_paragraphs(rest)
    return kv, paragraphs


def split_paragraphs(text: str) -> list[str]:
    if not text.strip():
        return []
    blocks = re.split(r"\r?\n\s*\r?\n", text.strip())
    return [" ".join(line.strip() for line in b.splitlines() if line.strip()) for b in blocks if b.strip()]


def parse_bullet_lines(section_text: str) -> list[str]:
    items: list[str] = []
    for raw in section_text.splitlines():
        line = raw.strip()
        if line.startswith("- "):
            items.append(line[2:].strip())
    return items


def split_bilingual(text: str) -> tuple[str, str]:
    """Split `中文 || English`; fallback to identical text if `||` is omitted."""
    if "||" in text:
        zh, en = text.split("||", 1)
        return zh.strip(), en.strip()
    val = text.strip()
    return val, val


def format_inline_md(text: str) -> str:
    """Escape HTML and support lightweight inline links, bold, and italics."""
    escaped = html.escape(text, quote=True)
    # Links: [label](https://...)
    escaped = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        r'<a href="\2" target="_blank" rel="noopener noreferrer">\1</a>',
        escaped,
    )
    # Bold: **text**
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    # Italic: *text*
    escaped = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"<em>\1</em>", escaped)
    return escaped


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def is_truthy(val: str | None) -> bool:
    return (val or "").strip().lower() in ("true", "yes", "1", "on")


# ---------------------------------------------------------------------------
# Content loaders
# ---------------------------------------------------------------------------

def load_site() -> dict[str, Any]:
    path = CONTENT_DIR / "site.md"
    text = path.read_text(encoding="utf-8")
    meta, body = parse_frontmatter(text)
    sections = parse_sections(body)

    home_zh_kv, home_zh_paras = parse_kv_and_paragraphs(sections.get("首頁簡介（中文）", ""))
    home_en_kv, home_en_paras = parse_kv_and_paragraphs(sections.get("首頁簡介（English）", ""))
    contact_zh_kv, _ = parse_kv_and_paragraphs(sections.get("聯絡頁面（中文）", ""))
    contact_en_kv, _ = parse_kv_and_paragraphs(sections.get("聯絡頁面（English）", ""))
    page_kv, _ = parse_kv_and_paragraphs(sections.get("頁面說明", ""))

    socials: list[dict[str, str]] = []
    for item in parse_bullet_lines(sections.get("社群連結", "")):
        if "|" in item:
            label, url = item.split("|", 1)
            socials.append({"label": label.strip(), "url": url.strip()})

    return {
        "brand": meta.get("brand", "HAOMIN"),
        "author_zh": meta.get("author_zh", "黃浩旻"),
        "author_en": meta.get("author_en", "Hao-Min Huang"),
        "period": meta.get("period", "2019 — 2026"),
        "location": meta.get("location", "New Taipei City, Taiwan"),
        "email": meta.get("email", ""),
        "theme_color": meta.get("theme_color", "#fafaf8"),
        "home": {
            "zh": {**home_zh_kv, "practice": home_zh_paras},
            "en": {**home_en_kv, "practice": home_en_paras},
        },
        "contact": {
            "zh": contact_zh_kv,
            "en": contact_en_kv,
            "socials": socials,
        },
        "pages": page_kv,
    }


def load_works() -> list[dict[str, Any]]:
    works: list[dict[str, Any]] = []
    for path in sorted(WORKS_DIR.glob("*.md")):
        if path.name.startswith("_"):
            continue
        text = path.read_text(encoding="utf-8")
        meta, body = parse_frontmatter(text)
        if is_truthy(meta.get("draft")):
            continue
        sections = parse_sections(body)
        slug = meta.get("slug") or re.sub(r"^\d+[-_]", "", path.stem)
        zh_paras = split_paragraphs(sections.get("中文", ""))
        en_paras = split_paragraphs(sections.get("English", "")) or zh_paras

        gallery: list[dict[str, str]] = []
        gallery_raw = sections.get("延伸圖片（選填）", "") or sections.get("Gallery", "")
        for item in parse_bullet_lines(gallery_raw):
            if "|" in item:
                img_file, cap = item.split("|", 1)
                cap_zh, cap_en = split_bilingual(cap)
                gallery.append({"image": img_file.strip(), "caption_zh": cap_zh, "caption_en": cap_en})
            elif item.strip():
                gallery.append({"image": item.strip(), "caption_zh": "", "caption_en": ""})

        works.append(
            {
                "source": path.name,
                "slug": slug,
                "year": meta.get("year", ""),
                "featured": is_truthy(meta.get("featured")),
                "title_zh": meta.get("title_zh", slug),
                "title_en": meta.get("title_en", meta.get("title_zh", slug)),
                "image": meta.get("image", ""),
                "alt_zh": meta.get("alt_zh", meta.get("title_zh", slug)),
                "alt_en": meta.get("alt_en", meta.get("title_en", slug)),
                "artists_zh": meta.get("artists_zh", ""),
                "artists_en": meta.get("artists_en", meta.get("artists_zh", "")),
                "materials_zh": meta.get("materials_zh", ""),
                "materials_en": meta.get("materials_en", meta.get("materials_zh", "")),
                "exhibitions_zh": meta.get("exhibitions_zh", ""),
                "exhibitions_en": meta.get("exhibitions_en", meta.get("exhibitions_zh", "")),
                "credit_zh": meta.get("credit_zh", ""),
                "credit_en": meta.get("credit_en", meta.get("credit_zh", "")),
                "video": meta.get("video", ""),
                "video_file": meta.get("video_file", ""),
                "video_poster": meta.get("video_poster", ""),
                "video_caption_zh": meta.get("video_caption_zh", ""),
                "video_caption_en": meta.get("video_caption_en", meta.get("video_caption_zh", "")),
                "link_url": meta.get("link_url", ""),
                "link_label_zh": meta.get("link_label_zh", ""),
                "link_label_en": meta.get("link_label_en", meta.get("link_label_zh", "")),
                "desc_zh": zh_paras,
                "desc_en": en_paras,
                "gallery": gallery,
            }
        )
    return works


def load_other_works() -> list[dict[str, str]]:
    path = CONTENT_DIR / "other-works.md"
    if not path.exists():
        return []
    cleaned = strip_html_comments(path.read_text(encoding="utf-8"))
    items: list[dict[str, str]] = []
    for line in parse_bullet_lines(cleaned):
        if "|" in line:
            year, rest = line.split("|", 1)
            zh, en = split_bilingual(rest)
            items.append({"year": year.strip(), "zh": zh, "en": en})
    return items


def load_cv() -> dict[str, Any]:
    path = CONTENT_DIR / "cv.md"
    sections = parse_sections(path.read_text(encoding="utf-8"))
    bio_zh = split_paragraphs(sections.get("簡介（中文）", ""))
    bio_en = split_paragraphs(sections.get("簡介（English）", "")) or bio_zh

    cv_sections: list[dict[str, Any]] = []
    for heading, content in sections.items():
        if not heading or heading.startswith("簡介"):
            continue
        if "/" in heading:
            title_zh, title_en = [part.strip() for part in heading.split("/", 1)]
            heading_zh = f"{title_zh} / {title_en}"
            heading_en = title_en
        else:
            heading_zh = heading
            heading_en = heading
        entries = []
        for bullet in parse_bullet_lines(content):
            zh, en = split_bilingual(bullet)
            entries.append({"zh": zh, "en": en})
        cv_sections.append({"heading_zh": heading_zh, "heading_en": heading_en, "entries": entries})

    return {"bio_zh": bio_zh, "bio_en": bio_en, "sections": cv_sections}


def load_collaborations() -> list[dict[str, str]]:
    path = CONTENT_DIR / "collaborations.md"
    cleaned = strip_html_comments(path.read_text(encoding="utf-8"))
    items: list[dict[str, str]] = []
    for line in parse_bullet_lines(cleaned):
        # Split on single `|` that is not part of `||`
        parts = re.split(r"(?<!\|)\|(?!\|)", line)
        if len(parts) < 4:
            continue
        year = parts[0].strip()
        title_zh, title_en = split_bilingual(parts[1])
        partner_zh, partner_en = split_bilingual(parts[2])
        role_zh, role_en = split_bilingual(parts[3])
        items.append(
            {
                "year": year,
                "title_zh": title_zh,
                "title_en": title_en,
                "partner_zh": partner_zh,
                "partner_en": partner_en,
                "role_zh": role_zh,
                "role_en": role_en,
            }
        )
    return items


# ---------------------------------------------------------------------------
# HTML templates
# ---------------------------------------------------------------------------

def render_layout(
    *,
    lang: str,
    title: str,
    description: str,
    asset_prefix: str,
    nav_prefix: str,
    alt_href: str,
    active_nav: str,
    site: dict[str, Any],
    main_html: str,
) -> str:
    html_lang = "zh-Hant" if lang == "zh" else "en"
    alt_lang = "en" if lang == "zh" else "zh-Hant"
    skip_label = "跳到主要內容" if lang == "zh" else "Skip to content"
    wordmark_sub = (
        f'{esc(site["author_zh"])} / {esc(site["author_en"])}'
        if lang == "zh"
        else esc(site["author_en"])
    )
    nav_aria = "主要導覽" if lang == "zh" else "Main navigation"
    lang_aria = "語言切換" if lang == "zh" else "Language selection"

    nav_items = [
        ("index", f"{nav_prefix}index.html", "首頁<small>Home</small>", "Home"),
        ("works", f"{nav_prefix}works.html", "作品<small>Works</small>", "Works"),
        ("cv", f"{nav_prefix}cv.html", "簡歷<small>CV</small>", "Biography &amp; CV"),
        ("collaborations", f"{nav_prefix}collaborations.html", "合作計畫<small>Collaborations</small>", "Collaborations"),
        ("contact", f"{nav_prefix}contact.html", "聯絡<small>Contact</small>", "Contact"),
    ]
    nav_links = []
    for key, href, label_zh, label_en in nav_items:
        label = label_zh if lang == "zh" else label_en
        current = ' aria-current="page"' if key == active_nav else ""
        nav_links.append(f'      <a href="{href}"{current}>{label}</a>')

    if lang == "zh":
        lang_switch = (
            '      <span aria-current="true">中文</span>\n'
            f'      <a href="{alt_href}" lang="en" hreflang="en" aria-label="Switch to English">EN</a>'
        )
        footer_contact = "聯絡 Contact ↗"
    else:
        lang_switch = (
            f'      <a href="{alt_href}" lang="zh-Hant" hreflang="zh-Hant" aria-label="切換中文">中文</a>\n'
            '      <span aria-current="true">EN</span>'
        )
        footer_contact = "Contact ↗"

    return (
        "<!doctype html>\n"
        f'<html lang="{html_lang}">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        '  <meta name="viewport" content="width=device-width,initial-scale=1">\n'
        f"  <title>{esc(title)}</title>\n"
        f'  <meta name="description" content="{esc(description)}">\n'
        f'  <meta name="theme-color" content="{esc(site["theme_color"])}">\n'
        f'  <link rel="icon" href="{asset_prefix}favicon.svg" type="image/svg+xml">\n'
        f'  <link rel="stylesheet" href="{asset_prefix}style.css">\n'
        f'  <link rel="alternate" hreflang="{alt_lang}" href="{alt_href}">\n'
        "</head>\n"
        "<body>\n"
        f'  <a class="skip" href="#main">{skip_label}</a>\n'
        "  <header>\n"
        f'    <a class="wordmark" href="{nav_prefix}index.html">{esc(site["brand"])}<span>{wordmark_sub}</span></a>\n'
        f'    <nav aria-label="{nav_aria}">\n'
        + "\n".join(nav_links)
        + "\n    </nav>\n"
        f'    <div class="language-switch" aria-label="{lang_aria}">\n'
        f"{lang_switch}\n"
        "    </div>\n"
        "  </header>\n"
        '  <main id="main">\n'
        f"{main_html}\n"
        "  </main>\n"
        "  <footer>\n"
        f'    <span>© <span id="year">2026</span> {esc(site["brand"])}</span>\n'
        f'    <span>{esc(site["location"])}</span>\n'
        f'    <a href="{nav_prefix}contact.html">{footer_contact}</a>\n'
        "  </footer>\n"
        '  <script>document.getElementById(\'year\').textContent=new Date().getFullYear();</script>\n'
        "</body>\n"
        "</html>\n"
    )


def render_work_card(work: dict[str, Any], lang: str, img_prefix: str) -> str:
    title = work["title_zh"] if lang == "zh" else work["title_en"]
    alt = work["alt_zh"] if lang == "zh" else work["alt_en"]
    href = f'works/{work["slug"]}.html'
    return (
        '      <article class="work">\n'
        f'        <a class="work-cover" href="{href}">\n'
        f'          <img class="work-image" src="{img_prefix}images/{esc(work["image"])}" alt="{esc(alt)}" loading="lazy" width="1200" height="900">\n'
        '          <div class="caption">\n'
        f"            <h2>{esc(title)}</h2>\n"
        f'            <span>{esc(work["year"])} ↗</span>\n'
        "          </div>\n"
        "        </a>\n"
        "      </article>"
    )


def render_home(site: dict[str, Any], works: list[dict[str, Any]], lang: str) -> str:
    home = site["home"][lang]
    featured = [w for w in works if w["featured"]] or works[:2]
    img_prefix = "" if lang == "zh" else "../"
    cards = "\n".join(render_work_card(w, lang, img_prefix) for w in featured)
    practice_html = "\n".join(
        f'        <p class="body-copy">{format_inline_md(p)}</p>' for p in home["practice"]
    )

    if lang == "zh":
        page_title = f'首頁 — {site["author_zh"]} {site["author_en"]}'
        h1_sub = f'{esc(site["author_zh"])} / {esc(site["author_en"])}'
        view_works = '瀏覽作品 <span aria-hidden="true">↗</span>'
        selected_heading = "精選作品 <small>Selected works</small>"
        all_works = "全部作品 →"
        practice_heading = "關於創作 <small>Practice</small>"
        read_cv = "閱讀簡介與 CV <span>→</span>"
        asset_prefix, nav_prefix, alt_href = "", "", "en/index.html"
    else:
        page_title = f'Home — {site["author_en"]}'
        h1_sub = esc(site["author_en"])
        view_works = 'View works <span aria-hidden="true">↗</span>'
        selected_heading = "Selected works <small>Selected works</small>"
        all_works = "All works →"
        practice_heading = "Practice <small>Practice</small>"
        read_cv = "Biography &amp; CV <span>→</span>"
        asset_prefix, nav_prefix, alt_href = "../", "", "../index.html"

    sub_lines = esc(home.get("subtitle", ""))
    if home.get("subtitle_line2"):
        sub_lines += f'<br>{esc(home["subtitle_line2"])}'

    main_html = (
        '    <section class="intro" aria-labelledby="title">\n'
        f'      <div class="eyebrow">PORTFOLIO <span>{esc(site["period"])}</span></div>\n'
        f'      <h1 id="title">{esc(site["brand"])}<span>{h1_sub}</span></h1>\n'
        '      <div class="intro-bottom">\n'
        f"        <p>{sub_lines}</p>\n"
        f'        <a class="text-link" href="works.html">{view_works}</a>\n'
        "      </div>\n"
        "    </section>\n"
        '    <section class="section">\n'
        '      <div class="section-heading">\n'
        f"        <h2>{selected_heading}</h2>\n"
        f'        <a class="muted" href="works.html">{all_works}</a>\n'
        "      </div>\n"
        '      <div class="work-grid">\n'
        f"{cards}\n"
        "      </div>\n"
        "    </section>\n"
        '    <section class="home-about">\n'
        f"      <h2>{practice_heading}</h2>\n"
        "      <div>\n"
        f"{practice_html}\n"
        f'        <a class="text-link" href="cv.html">{read_cv}</a>\n'
        "      </div>\n"
        "    </section>"
    )
    return render_layout(
        lang=lang,
        title=page_title,
        description=home.get("meta_description", ""),
        asset_prefix=asset_prefix,
        nav_prefix=nav_prefix,
        alt_href=alt_href,
        active_nav="index",
        site=site,
        main_html=main_html,
    )


def render_works_list(
    site: dict[str, Any],
    works: list[dict[str, Any]],
    other_works: list[dict[str, str]],
    lang: str,
) -> str:
    img_prefix = "" if lang == "zh" else "../"
    cards = "\n".join(render_work_card(w, lang, img_prefix) for w in works)

    if lang == "zh":
        page_title = f'作品 — {site["author_zh"]} {site["author_en"]}'
        desc = site["pages"].get("works_meta_zh", site["home"]["zh"].get("meta_description", ""))
        heading = "作品<span>Works</span>"
        note = site["pages"].get("works_note_zh", f'{site["period"]} / 依年代排列')
        archive_summary = "其他作品 <span>More works</span>"
        archive_items = "\n".join(
            f'        <li>{esc(item["year"])}｜{esc(item["zh"])}</li>' for item in other_works
        )
        asset_prefix, nav_prefix, alt_href = "", "", "en/works.html"
    else:
        page_title = f'Works — {site["author_en"]}'
        desc = site["home"]["en"].get("meta_description", "")
        heading = "Works<span>Works</span>"
        note = site["pages"].get("works_note_en", f'{site["period"]} / In chronological order')
        archive_summary = "Other works <span>More works</span>"
        archive_items = "\n".join(
            f'        <li>{esc(item["year"])} | {esc(item["en"])}</li>' for item in other_works
        )
        asset_prefix, nav_prefix, alt_href = "../", "", "../works.html"

    archive_html = ""
    if other_works:
        archive_html = (
            '\n    <details class="archive">\n'
            f"      <summary>{archive_summary}</summary>\n"
            "      <ul>\n"
            f"{archive_items}\n"
            "      </ul>\n"
            "    </details>"
        )

    main_html = (
        '    <div class="page-heading">\n'
        '      <p class="eyebrow">HAO-MIN HUANG / WORKS</p>\n'
        f"      <h1>{heading}</h1>\n"
        f'      <p class="page-note">{esc(note)}</p>\n'
        "    </div>\n"
        '    <div class="work-grid works-page">\n'
        f"{cards}\n"
        "    </div>"
        f"{archive_html}"
    )
    return render_layout(
        lang=lang,
        title=page_title,
        description=desc,
        asset_prefix=asset_prefix,
        nav_prefix=nav_prefix,
        alt_href=alt_href,
        active_nav="works",
        site=site,
        main_html=main_html,
    )


def render_work_detail(
    site: dict[str, Any],
    works: list[dict[str, Any]],
    index: int,
    lang: str,
) -> str:
    work = works[index]
    prev_work = works[(index - 1) % len(works)]
    next_work = works[(index + 1) % len(works)]

    if lang == "zh":
        title = work["title_zh"]
        page_title = f'{title} — {site["author_zh"]} {site["author_en"]}'
        alt = work["alt_zh"]
        paras = work["desc_zh"]
        artists = work["artists_zh"]
        materials = work["materials_zh"]
        exhibitions = work["exhibitions_zh"]
        credit = work["credit_zh"]
        labels = {
            "back": "← 全部作品",
            "artists": "創作者",
            "materials": "媒材",
            "exhibitions": "展出紀錄",
            "credit": "攝影署名",
            "video": "觀看作品影片 ↗",
            "nav_aria": "作品導覽",
            "prev": "← 上一件作品",
            "next": "下一件作品 →",
        }
        asset_prefix = "../"
        nav_prefix = "../"
        alt_href = f'../en/works/{work["slug"]}.html'
    else:
        title = work["title_en"]
        page_title = f'{title} — {site["author_en"]}'
        alt = work["alt_en"]
        paras = work["desc_en"]
        artists = work["artists_en"]
        materials = work["materials_en"]
        exhibitions = work["exhibitions_en"]
        credit = work["credit_en"]
        labels = {
            "back": "← All works",
            "artists": "Artists",
            "materials": "Materials",
            "exhibitions": "Exhibitions",
            "credit": "Photo credit",
            "video": "Watch video ↗",
            "nav_aria": "Work navigation",
            "prev": "← Previous work",
            "next": "Next work →",
        }
        asset_prefix = "../../"
        nav_prefix = "../"
        alt_href = f'../../works/{work["slug"]}.html'

    meta_desc = paras[0] if paras else title
    body_paras = "\n".join(f"      <p>{format_inline_md(p)}</p>" for p in paras)

    dl_rows = []
    if artists:
        dl_rows.append(f'        <dt>{labels["artists"]}</dt>\n        <dd>{esc(artists)}</dd>')
    if materials:
        dl_rows.append(f'        <dt>{labels["materials"]}</dt>\n        <dd>{esc(materials)}</dd>')
    if exhibitions:
        dl_rows.append(f'        <dt>{labels["exhibitions"]}</dt>\n        <dd>{esc(exhibitions)}</dd>')
    if credit:
        dl_rows.append(f'        <dt>{labels["credit"]}</dt>\n        <dd>{esc(credit)}</dd>')
    dl_html = ""
    if dl_rows:
        dl_html = "\n      <dl>\n" + "\n".join(dl_rows) + "\n      </dl>"

    video_html = ""
    if work["video"]:
        video_html = (
            f'\n      <a class="film-link" href="{esc(work["video"])}" '
            f'target="_blank" rel="noopener noreferrer">{labels["video"]}</a>'
        )

    ext_link_html = ""
    if work["link_url"]:
        link_label = work["link_label_zh"] if lang == "zh" else work["link_label_en"]
        link_label = link_label or work["link_url"]
        ext_link_html = (
            f'\n      <a class="film-link" href="{esc(work["link_url"])}" '
            f'target="_blank" rel="noopener noreferrer">{esc(link_label)} ↗</a>'
        )

    embed_video_html = ""
    if work["video_file"]:
        vcap = work["video_caption_zh"] if lang == "zh" else work["video_caption_en"]
        vcap_tag = f"\n      <figcaption>{esc(vcap)}</figcaption>" if vcap else ""
        poster_attr = f' poster="{asset_prefix}images/{esc(work["video_poster"])}"' if work["video_poster"] else ""
        embed_video_html = (
            '\n    <figure class="project-video">\n'
            f'      <video controls playsinline preload="metadata"{poster_attr}>\n'
            f'        <source src="{asset_prefix}videos/{esc(work["video_file"])}" type="video/mp4">\n'
            "      </video>"
            f"{vcap_tag}\n"
            "    </figure>"
        )

    gallery_html = ""
    if work["gallery"]:
        figs = []
        for g in work["gallery"]:
            cap = g["caption_zh"] if lang == "zh" else g["caption_en"]
            cap_tag = f"\n        <figcaption>{esc(cap)}</figcaption>" if cap else ""
            figs.append(
                "      <figure>\n"
                f'        <img src="{asset_prefix}images/{esc(g["image"])}" alt="{esc(cap or alt)}" loading="lazy">\n'
                f"{cap_tag}\n"
                "      </figure>"
            )
        gallery_html = '\n    <div class="project-gallery">\n' + "\n".join(figs) + "\n    </div>"

    main_html = (
        '    <div class="breadcrumb">\n'
        f'      <a href="{nav_prefix}works.html">{labels["back"]}</a>\n'
        f'      <span>{esc(work["year"])}</span>\n'
        "    </div>\n"
        '    <div class="page-heading">\n'
        '      <p class="eyebrow">HAO-MIN HUANG / SELECTED WORK</p>\n'
        f"      <h1>{esc(title)}<span>Selected work</span></h1>\n"
        "    </div>\n"
        f'    <img class="project-image" src="{asset_prefix}images/{esc(work["image"])}" alt="{esc(alt)}" loading="eager" width="1200" height="900">\n'
        '    <div class="project-copy">\n'
        f"{body_paras}"
        f"{dl_html}"
        f"{video_html}"
        f"{ext_link_html}\n"
        "    </div>"
        f"{embed_video_html}"
        f"{gallery_html}\n"
        f'    <nav class="project-nav" aria-label="{labels["nav_aria"]}">\n'
        f'      <a href="{prev_work["slug"]}.html">{labels["prev"]}</a>\n'
        f'      <a href="{next_work["slug"]}.html">{labels["next"]}</a>\n'
        "    </nav>"
    )
    return render_layout(
        lang=lang,
        title=page_title,
        description=meta_desc,
        asset_prefix=asset_prefix,
        nav_prefix=nav_prefix,
        alt_href=alt_href,
        active_nav="works",
        site=site,
        main_html=main_html,
    )


def render_cv(site: dict[str, Any], cv: dict[str, Any], lang: str) -> str:
    if lang == "zh":
        page_title = f'CV 與簡介 — {site["author_zh"]} {site["author_en"]}'
        desc = site["pages"].get("cv_meta_zh", "")
        heading = "簡歷<span>CV &amp; Biography</span>"
        bio_name = f'{esc(site["author_zh"])}<small>{esc(site["author_en"])}</small>'
        bio_paras = cv["bio_zh"]
        asset_prefix, nav_prefix, alt_href = "", "", "en/cv.html"
    else:
        page_title = f'Biography & CV — {site["author_en"]}'
        desc = site["home"]["en"].get("meta_description", "")
        heading = "Biography &amp; CV<span>CV &amp; Biography</span>"
        bio_name = f'{esc(site["author_en"])}<small>{esc(site["author_en"])}</small>'
        bio_paras = cv["bio_en"]
        asset_prefix, nav_prefix, alt_href = "../", "", "../cv.html"

    bio_html = "\n".join(f'        <p class="body-copy">{format_inline_md(p)}</p>' for p in bio_paras)
    section_blocks = []
    for sec in cv["sections"]:
        sec_heading = sec["heading_zh"] if lang == "zh" else sec["heading_en"]
        items_html = "\n".join(
            f'          <li>{format_inline_md(entry[lang])}</li>' for entry in sec["entries"]
        )
        section_blocks.append(
            '      <section class="cv-section">\n'
            f"        <h2>{esc(sec_heading)}</h2>\n"
            "        <ul>\n"
            f"{items_html}\n"
            "        </ul>\n"
            "      </section>"
        )

    main_html = (
        '    <div class="page-heading">\n'
        '      <p class="eyebrow">HAO-MIN HUANG / CV &amp; BIOGRAPHY</p>\n'
        f"      <h1>{heading}</h1>\n"
        "    </div>\n"
        '    <section class="bio-layout">\n'
        f"      <h2>{bio_name}</h2>\n"
        "      <div>\n"
        f"{bio_html}\n"
        "      </div>\n"
        "    </section>\n"
        '    <div class="cv-sections">\n'
        + "\n".join(section_blocks)
        + "\n    </div>"
    )
    return render_layout(
        lang=lang,
        title=page_title,
        description=desc,
        asset_prefix=asset_prefix,
        nav_prefix=nav_prefix,
        alt_href=alt_href,
        active_nav="cv",
        site=site,
        main_html=main_html,
    )


def render_collaborations(site: dict[str, Any], collabs: list[dict[str, str]], lang: str) -> str:
    if lang == "zh":
        page_title = f'合作計畫 — {site["author_zh"]} {site["author_en"]}'
        desc = site["pages"].get("collab_meta_zh", "")
        heading = "合作計畫<span>Collaborations</span>"
        note = site["pages"].get("collab_note_zh", "")
        asset_prefix, nav_prefix, alt_href = "", "", "en/collaborations.html"
    else:
        page_title = f'Collaborations — {site["author_en"]}'
        desc = site["home"]["en"].get("meta_description", "")
        heading = "Collaborations<span>Collaborations</span>"
        note = site["pages"].get("collab_note_en", "")
        asset_prefix, nav_prefix, alt_href = "../", "", "../collaborations.html"

    articles = []
    for item in collabs:
        title = item["title_zh"] if lang == "zh" else item["title_en"]
        partner = item["partner_zh"] if lang == "zh" else item["partner_en"]
        role = item["role_zh"] if lang == "zh" else item["role_en"]
        articles.append(
            '      <article class="collaboration">\n'
            f'        <span class="collab-year">{esc(item["year"])}</span>\n'
            "        <div>\n"
            f"          <h2>{esc(title)}</h2>\n"
            f"          <p>{esc(partner)}</p>\n"
            "        </div>\n"
            f'        <span class="collab-role">{esc(role)}</span>\n'
            "      </article>"
        )

    main_html = (
        '    <div class="page-heading">\n'
        '      <p class="eyebrow">HAO-MIN HUANG / COLLABORATIONS</p>\n'
        f"      <h1>{heading}</h1>\n"
        f'      <p class="page-note">{esc(note)}</p>\n'
        "    </div>\n"
        '    <div class="collaboration-list">\n'
        + "\n".join(articles)
        + "\n    </div>"
    )
    return render_layout(
        lang=lang,
        title=page_title,
        description=desc,
        asset_prefix=asset_prefix,
        nav_prefix=nav_prefix,
        alt_href=alt_href,
        active_nav="collaborations",
        site=site,
        main_html=main_html,
    )


def render_contact(site: dict[str, Any], lang: str) -> str:
    c = site["contact"][lang]
    if lang == "zh":
        page_title = f'聯絡 — {site["author_zh"]} {site["author_en"]}'
        heading = "聯絡<span>Contact</span>"
        asset_prefix, nav_prefix, alt_href = "", "", "en/contact.html"
    else:
        page_title = f'Contact — {site["author_en"]}'
        heading = "Contact<span>Contact</span>"
        asset_prefix, nav_prefix, alt_href = "../", "", "../contact.html"

    social_html = ""
    socials = site["contact"]["socials"]
    if socials:
        links = "\n".join(
            f'        <a class="email-link" href="{esc(s["url"])}" target="_blank" rel="noopener noreferrer">'
            f'{esc(s["label"])} <span aria-hidden="true">↗</span></a>'
            for s in socials
        )
        social_html = (
            f'\n      <p class="body-copy" style="margin-top:40px">{esc(c.get("social_heading", ""))}</p>\n'
            '      <div class="social-links">\n'
            f"{links}\n"
            "      </div>"
        )

    main_html = (
        '    <div class="page-heading">\n'
        '      <p class="eyebrow">HAO-MIN HUANG / CONTACT</p>\n'
        f"      <h1>{heading}</h1>\n"
        "    </div>\n"
        '    <section class="contact-page">\n'
        f'      <p class="contact-title">{esc(c.get("headline", ""))}</p>\n'
        f'      <p class="body-copy">{esc(c.get("intro", ""))}</p>\n'
        f'      <a class="email-link" href="mailto:{esc(site["email"])}">{esc(site["email"])} ↗</a>'
        f"{social_html}\n"
        f'      <p class="location">{esc(site["location"])}</p>\n'
        "    </section>"
    )
    return render_layout(
        lang=lang,
        title=page_title,
        description=c.get("meta_description", ""),
        asset_prefix=asset_prefix,
        nav_prefix=nav_prefix,
        alt_href=alt_href,
        active_nav="contact",
        site=site,
        main_html=main_html,
    )


# ---------------------------------------------------------------------------
# Build, sync, validate, and live preview server
# ---------------------------------------------------------------------------

def sync_file_if_changed(src: Path, dst: Path) -> bool:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        s_stat, d_stat = src.stat(), dst.stat()
        if s_stat.st_size == d_stat.st_size and int(s_stat.st_mtime) == int(d_stat.st_mtime):
            return False
    shutil.copy2(src, dst)
    return True


def write_text_if_changed(dst: Path, content: str) -> bool:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        try:
            if dst.read_text(encoding="utf-8") == content:
                return False
        except OSError:
            pass
    dst.write_text(content, encoding="utf-8", newline="\n")
    return True


def build_site(check_only: bool = False) -> tuple[int, list[str]]:
    site = load_site()
    works = load_works()
    other_works = load_other_works()
    cv = load_cv()
    collabs = load_collaborations()

    warnings: list[str] = []
    seen_slugs: set[str] = set()
    for w in works:
        if w["slug"] in seen_slugs:
            warnings.append(f'重複的作品 slug：{w["slug"]}（{w["source"]}）')
        seen_slugs.add(w["slug"])
        if w["image"] and not (STATIC_DIR / "images" / w["image"]).exists():
            warnings.append(f'找不到封面圖片：static/images/{w["image"]}（{w["source"]}）')
        if w["video_file"] and not (STATIC_DIR / "videos" / w["video_file"]).exists():
            warnings.append(f'找不到影片檔案：static/videos/{w["video_file"]}（{w["source"]}）')
        if w["video_poster"] and not (STATIC_DIR / "images" / w["video_poster"]).exists():
            warnings.append(f'找不到影片封面圖：static/images/{w["video_poster"]}（{w["source"]}）')
        for g in w["gallery"]:
            if not (STATIC_DIR / "images" / g["image"]).exists():
                warnings.append(f'找不到延伸圖片：static/images/{g["image"]}（{w["source"]}）')

    outputs: dict[Path, str] = {}
    for lang in ("zh", "en"):
        base = DIST_DIR if lang == "zh" else DIST_DIR / "en"
        outputs[base / "index.html"] = render_home(site, works, lang)
        outputs[base / "works.html"] = render_works_list(site, works, other_works, lang)
        outputs[base / "cv.html"] = render_cv(site, cv, lang)
        outputs[base / "collaborations.html"] = render_collaborations(site, collabs, lang)
        outputs[base / "contact.html"] = render_contact(site, lang)
        for idx, w in enumerate(works):
            outputs[base / "works" / f'{w["slug"]}.html'] = render_work_detail(site, works, idx, lang)

    # Verify all internal links and image paths across generated HTML
    generated_paths = {p.resolve() for p in outputs}
    static_paths = (
        {(DIST_DIR / p.relative_to(STATIC_DIR)).resolve() for p in STATIC_DIR.rglob("*") if p.is_file()}
        if STATIC_DIR.exists()
        else set()
    )
    known_paths = generated_paths | static_paths
    for out_path, html_text in outputs.items():
        for ref in re.findall(r'(?:href|src)="([^"]+)"', html_text):
            if ref.startswith(("http://", "https://", "mailto:", "#")):
                continue
            target = (out_path.parent / ref).resolve()
            if target not in known_paths and not target.exists():
                rel_out = out_path.relative_to(DIST_DIR)
                warnings.append(f"連結或資源找不到：{rel_out} -> {ref}")

    if check_only:
        return len(outputs), warnings

    # Write HTML files
    for path, content in outputs.items():
        write_text_if_changed(path, content)

    # Remove stale work HTML pages if a work was removed or renamed
    valid_work_files = {f'{w["slug"]}.html' for w in works}
    for works_out_dir in (DIST_DIR / "works", DIST_DIR / "en" / "works"):
        if works_out_dir.exists():
            for existing in works_out_dir.glob("*.html"):
                if existing.name not in valid_work_files:
                    existing.unlink()

    # Ensure .nojekyll exists for GitHub Pages
    nojekyll = DIST_DIR / ".nojekyll"
    if not nojekyll.exists():
        nojekyll.write_text("", encoding="utf-8")

    # Sync static assets (CSS, favicon, images)
    if STATIC_DIR.exists():
        for src in STATIC_DIR.rglob("*"):
            if src.is_file():
                rel = src.relative_to(STATIC_DIR)
                sync_file_if_changed(src, DIST_DIR / rel)

    return len(outputs), warnings


def snapshot_mtimes() -> dict[str, tuple[int, int]]:
    snap: dict[str, tuple[int, int]] = {}
    for folder in (CONTENT_DIR, STATIC_DIR):
        if not folder.exists():
            continue
        for p in folder.rglob("*"):
            if p.is_file():
                try:
                    st = p.stat()
                    snap[str(p)] = (int(st.st_mtime_ns), st.st_size)
                except OSError:
                    pass
    return snap


def watch_loop(stop_event: threading.Event) -> None:
    last_snap = snapshot_mtimes()
    while not stop_event.is_set():
        time.sleep(0.8)
        cur_snap = snapshot_mtimes()
        if cur_snap != last_snap:
            last_snap = cur_snap
            try:
                count, warnings = build_site()
                ts = time.strftime("%H:%M:%S")
                print(f"[{ts}] 偵測到檔案變更，已自動重新建置 {count} 個頁面。", flush=True)
                for w in warnings:
                    print(f"  [警告] {w}", flush=True)
            except Exception as exc:
                print(f"[建置錯誤] {exc}", flush=True)


class ReusableTCPServer(socketserver.TCPServer):
    allow_reuse_address = True


def serve_site(port: int, open_browser: bool) -> None:
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(DIST_DIR))
    httpd = None
    chosen_port = port
    for candidate in range(port, port + 20):
        try:
            httpd = ReusableTCPServer(("127.0.0.1", candidate), handler)
            chosen_port = candidate
            break
        except OSError:
            continue
    if httpd is None:
        print("找不到可用的本機埠號，請手動指定 --port。", file=sys.stderr)
        sys.exit(1)

    url = f"http://127.0.0.1:{chosen_port}/"
    stop_event = threading.Event()
    watcher = threading.Thread(target=watch_loop, args=(stop_event,), daemon=True)
    watcher.start()

    print(f"本機預覽已啟動：{url}")
    print("修改 content/ 或 static/ 內任何檔案並存檔後，會自動重新建置 dist/（在瀏覽器按 F5 即可看到更新）。")
    print("按 Ctrl+C 可停止預覽。")

    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止預覽伺服器。")
    finally:
        stop_event.set()
        httpd.server_close()


def main() -> int:
    parser = argparse.ArgumentParser(description="HAOMIN 個人網站靜態建置工具")
    parser.add_argument("--serve", action="store_true", help="啟動本機預覽伺服器並自動監聽變更")
    parser.add_argument("--port", type=int, default=8000, help="預覽伺服器埠號（預設 8000）")
    parser.add_argument("--no-open", action="store_true", help="啟動預覽時不要自動開啟瀏覽器")
    parser.add_argument("--check", action="store_true", help="僅檢查內容與圖片，不寫入 dist/")
    args = parser.parse_args()

    count, warnings = build_site(check_only=args.check)
    mode_label = "檢查完成" if args.check else "建置完成"
    print(f"{mode_label}：共 {count} 個中英文頁面（輸出於 dist/）。")
    for w in warnings:
        print(f"  [警告] {w}")

    if args.serve and not args.check:
        serve_site(port=args.port, open_browser=not args.no_open)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
