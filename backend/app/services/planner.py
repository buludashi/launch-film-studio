from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from app.core.color import build_theme


FPS = 24
DURATION_SECONDS = 24.0
SCENE_DURATIONS = (4.5, 5.5, 5.0, 5.0, 4.0)

GENERIC_HEADINGS = {
    "home",
    "welcome",
    "features",
    "why us",
    "why choose us",
    "our story",
    "about",
    "about us",
    "contact",
    "contact us",
    "pricing",
    "resources",
    "company",
    "customers",
    "testimonials",
    "blog",
    "menu",
    "homepage",
    "首页",
    "关于我们",
    "联系我们",
    "价格",
    "功能",
}

CTA_KEYWORDS = {
    "get started": 6,
    "start free": 6,
    "start for free": 6,
    "try free": 6,
    "try it": 5,
    "book a demo": 6,
    "book demo": 6,
    "request a demo": 6,
    "request demo": 6,
    "schedule a demo": 6,
    "sign up": 5,
    "signup": 5,
    "create account": 5,
    "join now": 5,
    "join waitlist": 5,
    "download": 5,
    "install": 5,
    "shop now": 6,
    "buy now": 6,
    "start": 4,
    "try": 4,
    "demo": 4,
    "explore": 3,
    "learn more": 3,
    "see how": 3,
    "discover": 3,
    "get": 2,
    "立即体验": 6,
    "免费试用": 6,
    "开始使用": 6,
    "立即开始": 6,
    "预约演示": 6,
    "申请试用": 5,
    "下载": 5,
    "注册": 5,
    "加入": 4,
    "了解": 3,
    "探索": 3,
}

CTA_NEGATIVE = {
    "log in",
    "login",
    "sign in",
    "privacy",
    "cookie",
    "search",
    "menu",
    "close",
    "skip",
    "登录",
    "搜索",
    "隐私",
    "跳过",
}

BENEFIT_NEGATIVE_PATTERNS = {
    "we asked",
    "meet some of our",
    "customer stories",
    "customer story",
    "testimonials",
    "how about",
    "want to see",
    "watch the",
    "live demo",
    "podcast",
    "webinar",
    "我们的客户",
    "客户故事",
    "用户故事",
    "客户评价",
}

BENEFIT_POSITIVE_PATTERNS = (
    "infrastructure",
    "service",
    "support",
    "security",
    "secure",
    "private",
    "privacy",
    "workflow",
    "project",
    "manage",
    "organize",
    "collaborat",
    "communicat",
    "automat",
    "analytic",
    "insight",
    "integrat",
    "platform",
    "data",
    "reliable",
    "durable",
    "dependable",
    "simple",
    "easiest",
    "faster",
    "faster",
    "built",
    "create",
    "growth",
    "效率",
    "协作",
    "自动",
    "安全",
    "隐私",
    "数据",
    "集成",
    "管理",
    "可靠",
    "服务",
    "简单",
    "支持",
)


@dataclass(frozen=True)
class Benefit:
    heading: str
    body: str


def _clean(value: Any, limit: int | None = None) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if limit is not None and len(text) > limit:
        return text[: limit - 1].rstrip(" ,;:-|/–—") + "…"
    return text


def _heading_key(value: Any) -> str:
    return re.sub(r"[\s.!?:;。！？：；]+", "", _clean(value).casefold())


def _looks_chinese(text: str) -> bool:
    if not text:
        return False
    cjk = len(re.findall(r"[\u3400-\u9fff]", text))
    return cjk >= max(2, len(text) * 0.12)


def _ensure_terminal_punctuation(text: str, chinese: bool) -> str:
    cleaned = _clean(text)
    if not cleaned:
        return ""
    if cleaned[-1] in ".!?。！？":
        return cleaned
    return cleaned + ("。" if chinese else ".")


def _split_sentences(text: str) -> list[str]:
    cleaned = _clean(text)
    if not cleaned:
        return []
    parts = re.split(r"(?<=[.!?])\s+|(?<=[。！？])", cleaned)
    return [_clean(part) for part in parts if len(_clean(part)) >= 8]


def _trim_sentence(text: str, max_chars: int) -> str:
    cleaned = _clean(text)
    if len(cleaned) <= max_chars:
        return cleaned
    sentences = _split_sentences(cleaned)
    if sentences and len(sentences[0]) <= max_chars:
        return sentences[0]
    prefix = cleaned[: max_chars + 1]
    if " " in prefix and not _looks_chinese(prefix):
        prefix = prefix.rsplit(" ", 1)[0]
    return prefix.rstrip(" ,;:-|/–—") + "…"


def _strip_title_suffix(title: str) -> str:
    cleaned = _clean(title)
    for separator in (" | ", " — ", " – ", " - ", " :: ", "，", "：", ":"):
        if separator in cleaned:
            first = cleaned.split(separator, 1)[0].strip()
            if 2 <= len(first) <= 42:
                return first
    return cleaned


def _domain_and_name(url: str, capture: dict[str, Any]) -> tuple[str, str]:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    domain = host.removeprefix("www.")
    labels = [label for label in domain.split(".") if label]
    root = labels[-2] if len(labels) >= 2 else (labels[0] if labels else "product")
    return domain, root


def _brand_from_description(value: Any) -> str | None:
    cleaned = _clean(value)
    if not cleaned:
        return None
    for separator in (" - ", " — ", " – ", " | ", "："):
        if separator in cleaned:
            first = cleaned.split(separator, 1)[0].strip()
            if 2 <= len(first) <= 24 and "://" not in first:
                return first
    return None


def _select_product_name(
    capture: dict[str, Any],
    domain: str,
    root: str,
) -> str:
    title_brand = _strip_title_suffix(capture.get("title") or "")
    description_brand = _brand_from_description(
        capture.get("description") or capture.get("og_description")
    )
    prefer_description_brand = bool(
        description_brand
        and title_brand
        and title_brand.casefold() not in description_brand.casefold()
        and description_brand.casefold() not in title_brand.casefold()
    )
    candidates = [
        capture.get("og_site_name"),
        description_brand if prefer_description_brand else None,
        capture.get("logo_alt"),
        title_brand,
        _strip_title_suffix(capture.get("og_title") or ""),
        description_brand,
    ]
    generic = {
        "home",
        "homepage",
        "welcome",
        "index",
        "untitled",
        "logo",
        "brand logo",
        "site logo",
        "logo image",
        "网站首页",
        "标志",
        "图标",
    }
    for candidate in candidates:
        cleaned = _clean(candidate, 56)
        if (
            cleaned
            and cleaned.lower() not in generic
            and 2 <= len(cleaned) <= 48
            and "://" not in cleaned
        ):
            return cleaned

    fallback = re.sub(r"[-_]+", " ", root).strip()
    return " ".join(word.capitalize() for word in fallback.split()) or (
        domain or "Your Product"
    )


def _select_headings(capture: dict[str, Any]) -> list[str]:
    results: list[str] = []
    seen: set[str] = set()
    for heading in capture.get("headings") or []:
        text = _clean(heading.get("text"), 150)
        key = _heading_key(text)
        if len(text) < 2 or key in seen:
            continue
        seen.add(key)
        results.append(text)
    return results


def _choose_tagline(
    capture: dict[str, Any],
    product_name: str,
    description: str,
    headings: list[str],
) -> str:
    for heading in headings[:2]:
        if (
            heading.casefold() != product_name.casefold()
            and heading.casefold() not in GENERIC_HEADINGS
            and 8 <= len(heading) <= 110
        ):
            return heading

    sentences = _split_sentences(description)
    if sentences:
        if _looks_chinese(description):
            cleaned = _clean(description)
            for separator in ("，", "。", "！", "？", "；"):
                clause = cleaned.split(separator, 1)[0].strip(" -–—")
                if 8 <= len(clause) <= 72:
                    return clause
        return _trim_sentence(sentences[0], 105)
    og_title = _clean(capture.get("og_title"), 105)
    if og_title and og_title.casefold() != product_name.casefold():
        return og_title
    return product_name


def _benefit_candidates(
    capture: dict[str, Any],
    product_name: str,
    tagline: str,
    description: str,
) -> list[Benefit]:
    generic_keys = {_heading_key(item) for item in GENERIC_HEADINGS}
    product_key = _heading_key(product_name)
    tagline_key = _heading_key(tagline)
    ranked = rank_benefit_sections(capture.get("sections") or [])
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for section in ranked:
        key = _heading_key(section.get("heading"))
        if (
            key in seen
            or key == product_key
            or key == tagline_key
            or key in generic_keys
        ):
            continue
        seen.add(key)
        selected.append(section)
        if len(selected) == 2:
            break

    if len(selected) == 2:
        selected.sort(key=lambda item: int(item.get("_position") or 0))
        return [
            Benefit(heading=item["heading"], body=item["body"])
            for item in selected
        ]

    candidates = [
        Benefit(heading=item["heading"], body=item["body"]) for item in selected
    ]
    chinese_fallback = _looks_chinese(
        " ".join([product_name, tagline, description])
    )

    for heading in _select_headings(capture)[1:]:
        key = _heading_key(heading)
        if (
            len(heading) < 4
            or key in seen
            or key in generic_keys
            or key == _heading_key(tagline)
            or key == product_key
        ):
            continue
        body = _trim_sentence(description, 170)
        if not body:
            continue
        candidates.append(Benefit(heading=heading, body=body))
        seen.add(key)
        if len(candidates) >= 2:
            break

    sentences = _split_sentences(
        capture.get("description")
        or capture.get("og_description")
        or capture.get("body_text")
        or ""
    )
    if not candidates and chinese_fallback and len(sentences) <= 1:
        clauses = [
            _trim_sentence(_clean(clause), 150)
            for clause in re.split(r"[，；]", description)
        ]
        clause_benefits: list[Benefit] = []
        for clause in clauses:
            if (
                len(clause) < 18
                or clause.casefold() == description.casefold()
                or clause.casefold() == tagline.casefold()
                or tagline.casefold() in clause.casefold()
                or any(
                    clause.casefold() == item.body.casefold()
                    for item in clause_benefits
                )
            ):
                continue
            heading = (
                "安心保障"
                if any(
                    word in clause
                    for word in ("保障", "安全", "退货", "服务", "承诺")
                )
                else "产品亮点"
            )
            clause_benefits.append(Benefit(heading=heading, body=clause))
            if len(clause_benefits) == 2:
                return clause_benefits

    for sentence in sentences:
        cleaned = _trim_sentence(sentence, 150)
        if (
            len(cleaned) < 24
            or cleaned.casefold() == description.casefold()
            or cleaned.casefold() == tagline.casefold()
            or any(cleaned.casefold() == item.body.casefold() for item in candidates)
        ):
            continue
        sentence_heading = (
            product_name
            if not candidates
            else ("为下一步而生" if chinese_fallback else "Made for your next step")
        )
        candidates.append(Benefit(heading=sentence_heading, body=cleaned))
        if len(candidates) >= 2:
            break

    fallback_body = _trim_sentence(description or tagline, 170)
    if len(candidates) == 1 and tagline and candidates[0].body != tagline:
        fallback_body = _trim_sentence(tagline, 170)
    while len(candidates) < 2:
        ordinal = len(candidates) + 1
        if fallback_body:
            heading = (
                product_name
                if ordinal == 1
                else ("为下一步而生" if chinese_fallback else "Made for your next step")
            )
            candidates.append(Benefit(heading=heading, body=fallback_body))
        else:
            candidates.append(
                Benefit(
                    heading=product_name,
                    body=(
                        "在线探索完整的产品体验。"
                        if chinese_fallback
                        else "Discover the product and explore the full experience online."
                    ),
                )
            )
    return candidates


def rank_benefit_sections(sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return section evidence ordered by editorial usefulness for a feature beat."""
    generic_keys = {_heading_key(item) for item in GENERIC_HEADINGS}
    ranked: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, section in enumerate(sections):
        heading = _clean(section.get("heading"), 96)
        body = _trim_sentence(_clean(section.get("body")), 180)
        key = _heading_key(heading)
        if (
            len(heading) < 4
            or not body
            or body.casefold() == heading.casefold()
            or key in seen
            or key in generic_keys
        ):
            continue
        seen.add(key)
        lowered = heading.casefold()
        score = 2.0 - index * 0.05
        if lowered.endswith("?"):
            score -= 1.4
        if any(pattern in lowered for pattern in BENEFIT_NEGATIVE_PATTERNS):
            score -= 3.2
        if any(pattern in lowered for pattern in BENEFIT_POSITIVE_PATTERNS):
            score += 1.8
        if 12 <= len(heading) <= 72:
            score += 0.7
        if body[0].islower():
            score -= 1.2
        ranked.append(
            {
                **section,
                "heading": heading,
                "body": body,
                "_position": index,
                "_rank_score": score,
            }
        )
    ranked.sort(
        key=lambda item: (item["_rank_score"], -item["_position"]),
        reverse=True,
    )
    return ranked


def _choose_cta(
    capture: dict[str, Any],
    url: str,
    product_name: str,
    chinese: bool,
) -> dict[str, str]:
    best: tuple[float, dict[str, str]] | None = None
    for index, candidate in enumerate(capture.get("ctas") or []):
        label = _clean(candidate.get("text"), 42)
        lowered = label.casefold()
        if len(label) < 2 or lowered in CTA_NEGATIVE:
            continue
        href = _clean(candidate.get("href"), 600)
        if href and urlsplit(href).scheme.lower() not in {"http", "https"}:
            continue
        score = 0.0
        for keyword, weight in CTA_KEYWORDS.items():
            if keyword in lowered:
                score = max(score, float(weight))
        if any(word in lowered for word in CTA_NEGATIVE):
            score -= 8
        if len(label) <= 24:
            score += 0.8
        score -= index * 0.04
        if best is None or score > best[0]:
            best = (
                score,
                {
                    "label": label,
                    "url": href or url,
                },
            )

    if best and best[0] > 0:
        return best[1]

    if chinese:
        return {"label": "在线探索", "url": url}
    return {"label": f"Explore {product_name}", "url": url}


def _choose_music(text: str, theme: dict[str, str]) -> str:
    lowered = text.casefold()
    chill_words = (
        "wellness",
        "meditation",
        "mindful",
        "health",
        "sleep",
        "journal",
        "yoga",
        "calm",
        "therapy",
        "care",
        "健康",
        "冥想",
        "睡眠",
        "正念",
        "疗愈",
    )
    upbeat_words = (
        "shop",
        "store",
        "creator",
        "community",
        "social",
        "music",
        "food",
        "travel",
        "game",
        "friends",
        "event",
        "shopping",
        "购物",
        "社区",
        "音乐",
        "旅行",
        "游戏",
        "创作",
    )
    if any(word in lowered for word in chill_words):
        return "chill-96bpm.wav"
    if any(word in lowered for word in upbeat_words):
        return "upbeat-120bpm.wav"
    return "driving-128bpm.wav"


def _visual_id_for_benefit(
    benefit: Benefit,
    index: int,
    visuals: list[dict[str, Any]],
    used: set[str],
) -> str:
    heading = _heading_key(benefit.heading)
    for visual in visuals:
        visual_heading = _heading_key(visual.get("heading"))
        if (
            visual_heading
            and (visual_heading == heading or visual_heading in heading or heading in visual_heading)
        ):
            return str(visual.get("id") or "hero")
    non_hero = [visual for visual in visuals if visual.get("id") != "hero"]
    available = [
        visual for visual in non_hero if str(visual.get("id") or "") not in used
    ]
    if available:
        return str(available[0].get("id"))
    if index < len(non_hero):
        return str(non_hero[index].get("id") or "hero")
    return str(visuals[min(index + 1, len(visuals) - 1)].get("id") or "hero")


def plan_from_capture(capture: dict[str, Any]) -> dict[str, Any]:
    final_url = _clean(capture.get("url") or capture.get("requested_url"), 2048)
    domain, root = _domain_and_name(final_url, capture)
    product_name = _select_product_name(capture, domain, root)
    headings = _select_headings(capture)

    description_source = (
        capture.get("og_description")
        or capture.get("description")
        or capture.get("og_title")
        or ""
    )
    description = _trim_sentence(_clean(description_source), 220)
    tagline = _choose_tagline(capture, product_name, description, headings)
    chinese = _looks_chinese(
        " ".join([tagline, description, product_name, " ".join(headings[:3])])
    )
    benefits = _benefit_candidates(
        capture,
        product_name,
        tagline,
        description,
    )[:2]
    cta = _choose_cta(capture, final_url, product_name, chinese)
    theme = build_theme(capture)
    music = _choose_music(
        " ".join(
            [
                product_name,
                tagline,
                description,
                " ".join(heading for heading in headings[:8]),
            ]
        ),
        theme,
    )

    visuals = capture.get("visuals") or [
        {"id": "hero", "file": "hero.jpg", "heading": "", "label": "Homepage"}
    ]
    benefit_scenes = []
    used_visuals: set[str] = set()
    for index, benefit in enumerate(benefits):
        visual_id = _visual_id_for_benefit(
            benefit,
            index,
            visuals,
            used_visuals,
        )
        used_visuals.add(visual_id)
        benefit_scenes.append(
            {
                "id": f"benefit-{index + 1}",
                "kind": "benefit",
                "duration": SCENE_DURATIONS[index + 2],
                "eyebrow": "WHY IT MATTERS" if index == 0 else "THE DIFFERENCE",
                "title": benefit.heading,
                "body": benefit.body,
                "asset": visual_id,
                "source": benefit.heading,
            }
        )

    product_description = _trim_sentence(description or tagline, 190)
    scenes = [
        {
            "id": "opening",
            "kind": "opening",
            "duration": SCENE_DURATIONS[0],
            "eyebrow": product_name,
            "title": tagline,
            "body": product_name,
            "asset": "hero",
        },
        {
            "id": "product",
            "kind": "product",
            "duration": SCENE_DURATIONS[1],
            "eyebrow": "THE PRODUCT",
            "title": product_name,
            "body": product_description,
            "asset": "hero",
            "domain": domain,
        },
        *benefit_scenes,
        {
            "id": "closing",
            "kind": "closing",
            "duration": SCENE_DURATIONS[4],
            "eyebrow": "READY WHEN YOU ARE",
            "title": product_name,
            "body": _trim_sentence(tagline, 120),
            "cta": cta["label"],
            "url": final_url,
            "domain": domain,
            "asset": "hero",
        },
    ]

    return {
        "version": 1,
        "language": "zh" if chinese else _clean(capture.get("lang"), 12) or "en",
        "product": {
            "name": product_name,
            "tagline": tagline,
            "description": product_description,
            "url": final_url,
            "domain": domain,
        },
        "cta": cta,
        "theme": theme,
        "music": music,
        "duration": DURATION_SECONDS,
        "fps": FPS,
        "scenes": scenes,
    }


def caption_from_plan(plan: dict[str, Any]) -> str:
    product = plan["product"]
    name = _clean(product.get("name"))
    tagline = _clean(product.get("tagline"))
    description = _clean(product.get("description"))
    chinese = _looks_chinese(" ".join([name, tagline, description]))

    sentences: list[str] = []
    opening = tagline if tagline and tagline.casefold() != name.casefold() else description
    if opening:
        opening = _trim_sentence(opening, 150)
        if name and name.casefold() not in opening.casefold():
            opening = (
                f"认识 {name}：{opening}"
                if chinese
                else f"Meet {name}: {opening}"
            )
        sentences.append(_ensure_terminal_punctuation(opening, chinese))

    description_sentences = _split_sentences(description)
    for sentence in description_sentences:
        candidate = _trim_sentence(sentence, 160)
        if (
            candidate
            and candidate.casefold() not in opening.casefold()
            and opening.casefold() not in candidate.casefold()
        ):
            sentences.append(_ensure_terminal_punctuation(candidate, chinese))
            break

    if not sentences and name:
        sentences.append(
            f"{name} is now available online." if not chinese else f"{name}现已上线。"
        )
        if len(sentences) > 0:
            if not chinese:
                sentences[0] = f"Meet {sentences[0]}"

    cta_label = _clean(plan.get("cta", {}).get("label"), 50)
    url = _clean(product.get("url"), 500)
    if chinese:
        action = f"{cta_label or '立即探索'}：{url}"
    else:
        action = f"{cta_label or 'Explore the site'}: {url}"
    sentences.append(_ensure_terminal_punctuation(action, chinese))

    # Keep captions to at most three compact sentences.
    return " ".join(sentences[:3] if not chinese else sentences[:3])


def missing_music_tracks(plan: dict[str, Any], music_dir: Path) -> list[str]:
    selected = str(plan.get("music") or "")
    path = music_dir / selected
    return [] if path.exists() else [selected]
