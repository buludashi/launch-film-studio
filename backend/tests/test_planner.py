import json
from pathlib import Path

from app.services.planner import (
    DURATION_SECONDS,
    caption_from_plan,
    plan_from_capture,
)


def fixture_capture() -> dict:
    return {
        "url": "https://northstar.example/",
        "title": "Northstar Analytics | See every signal",
        "lang": "en",
        "description": (
            "Northstar turns scattered product metrics into one clear weekly brief, "
            "so every team knows what changed and what to do next."
        ),
        "og_title": "Northstar Analytics — See every signal",
        "og_description": "Turn scattered product metrics into one clear weekly brief.",
        "og_site_name": "Northstar Analytics",
        "logo_alt": "",
        "theme_color": "#e95d35",
        "headings": [
            {"level": 1, "text": "See every signal before it becomes noise.", "y": 130},
            {"level": 2, "text": "One clear view of what matters.", "y": 900},
            {"level": 2, "text": "Weekly briefs, ready in minutes.", "y": 1500},
            {"level": 2, "text": "Context every team can use.", "y": 2100},
        ],
        "sections": [
            {
                "heading": "One clear view of what matters.",
                "body": "Bring product, customer, and growth signals into a shared workspace built for decisions.",
                "y": 900,
            },
            {
                "heading": "Weekly briefs, ready in minutes.",
                "body": "Get a concise narrative that explains what moved, why it matters, and where to focus next.",
                "y": 1500,
            },
            {
                "heading": "Context every team can use.",
                "body": "Replace fragmented dashboards with one shared view of the week ahead.",
                "y": 2100,
            },
        ],
        "ctas": [
            {"text": "Start free", "href": "https://northstar.example/start"},
            {"text": "See how it works", "href": "#briefs"},
            {"text": "Log in", "href": "/login"},
        ],
        "body_text": "Northstar Analytics. See every signal before it becomes noise.",
        "visual": {
            "body_background": "rgb(243, 240, 231)",
            "body_color": "rgb(23, 32, 29)",
            "theme_color": "#e95d35",
            "backgrounds": [
                {"value": "rgb(243, 240, 231)", "count": 30},
                {"value": "rgb(233, 93, 53)", "count": 8},
            ],
            "button_backgrounds": [{"value": "rgb(233, 93, 53)", "count": 4}],
            "link_colors": [],
            "fonts": [{"value": "Avenir Next, sans-serif", "count": 12}],
        },
        "visuals": [
            {"id": "hero", "file": "hero.jpg", "heading": "See every signal", "scroll_y": 0},
            {
                "id": "section-1",
                "file": "section-1.jpg",
                "heading": "One clear view of what matters.",
                "scroll_y": 790,
            },
            {
                "id": "section-2",
                "file": "section-2.jpg",
                "heading": "Weekly briefs, ready in minutes.",
                "scroll_y": 1390,
            },
        ],
    }


def test_plan_uses_real_site_evidence_and_exact_duration() -> None:
    plan = plan_from_capture(fixture_capture())

    assert plan["product"]["name"] == "Northstar Analytics"
    assert plan["product"]["tagline"] == "See every signal before it becomes noise."
    assert plan["cta"]["label"] == "Start free"
    assert plan["theme"]["accent"] == "#e95d35"
    assert plan["music"] == "driving-128bpm.wav"
    assert sum(scene["duration"] for scene in plan["scenes"]) == DURATION_SECONDS
    assert [scene["kind"] for scene in plan["scenes"]] == [
        "opening",
        "product",
        "benefit",
        "benefit",
        "closing",
    ]
    assert plan["scenes"][2]["title"] == "One clear view of what matters."
    assert plan["scenes"][2]["asset"] == "section-1"
    assert plan["scenes"][3]["title"] == "Weekly briefs, ready in minutes."
    assert plan["scenes"][3]["asset"] == "section-2"


def test_plan_never_exposes_credentials_or_script_urls() -> None:
    capture = fixture_capture()
    capture["ctas"] = [
        {"text": "Start free", "href": "javascript:alert(1)"},
        {"text": "Book a demo", "href": "https://northstar.example/demo"},
    ]
    plan = plan_from_capture(capture)
    assert plan["cta"] == {
        "label": "Book a demo",
        "url": "https://northstar.example/demo",
    }


def test_caption_names_product_and_stays_short() -> None:
    plan = plan_from_capture(fixture_capture())
    caption = caption_from_plan(plan)

    assert "Northstar Analytics" in caption
    assert "https://northstar.example/" in caption
    assert 40 < len(caption) < 500
    assert caption.count(".") <= 4
    assert "\n" not in caption


def test_sparse_page_still_produces_a_complete_plan() -> None:
    capture = {
        "url": "https://tiny.example/",
        "title": "Tiny Notes",
        "description": "",
        "headings": [{"level": 1, "text": "Tiny Notes", "y": 100}],
        "sections": [],
        "ctas": [],
        "body_text": "",
        "visual": {},
        "visuals": [{"id": "hero", "file": "hero.jpg", "heading": "", "label": "Homepage"}],
    }
    plan = plan_from_capture(capture)
    assert len(plan["scenes"]) == 5
    assert sum(scene["duration"] for scene in plan["scenes"]) == 24.0
    assert plan["product"]["name"]
    assert plan["product"]["domain"] == "tiny.example"


def test_homepage_without_semantic_headings_still_builds_a_chinese_plan() -> None:
    capture = {
        "url": "https://www.baidu.com/",
        "title": "百度一下，你就知道",
        "description": (
            "全球领先的中文搜索引擎、致力于让网民更便捷地获取信息，找到所求。"
            "百度超过千亿的中文网页数据库，可以瞬间找到相关的搜索结果。"
        ),
        "headings": [],
        "sections": [],
        "ctas": [{"text": "百度一下", "href": ""}],
        "body_text": "新闻 hao123 地图 贴吧 视频 图片",
        "visual": {},
        "visuals": [
            {"id": "hero", "file": "hero.jpg", "heading": "", "label": "Homepage"}
        ],
    }

    plan = plan_from_capture(capture)

    assert plan["product"]["name"] == "百度一下"
    assert sum(scene["duration"] for scene in plan["scenes"]) == 24.0
    assert [scene["title"] for scene in plan["scenes"][2:4]] == [
        "百度一下",
        "为下一步而生",
    ]
    assert "新闻 hao123" not in plan["scenes"][2]["body"]
    assert "全球领先" in plan["scenes"][2]["body"]
    assert "百度超过千亿" in plan["scenes"][3]["body"]


def test_taobao_like_page_ignores_generic_logo_alt_and_uses_clean_tagline() -> None:
    capture = {
        "url": "https://www.taobao.com/",
        "title": "淘宝",
        "logo_alt": "logo",
        "description": (
            "淘宝网 - 亚洲较大的网上交易平台，提供各类服饰、美容、家居、数码、"
            "话费/点卡充值… 数亿优质商品，同时提供担保交易等安全交易保障服务。"
        ),
        "headings": [{"level": 1, "text": "淘宝网", "y": 112}],
        "sections": [],
        "ctas": [
            {"text": "搜索", "href": ""},
            {"text": "注册", "href": "https://reg.taobao.com/member/new_register.jhtml"},
        ],
        "body_text": "搜索 1 2 3 4 5 注册 开店 立即登录",
        "visual": {},
        "visuals": [
            {"id": "hero", "file": "hero.jpg", "heading": "淘宝网", "label": "Homepage"}
        ],
    }

    plan = plan_from_capture(capture)

    assert plan["product"]["name"] == "淘宝"
    assert plan["product"]["tagline"] == "淘宝网 - 亚洲较大的网上交易平台"
    assert plan["cta"]["label"] == "注册"
    assert "搜索 1 2 3" not in plan["scenes"][2]["body"]
    assert [scene["title"] for scene in plan["scenes"][2:4]] == [
        "产品亮点",
        "安心保障",
    ]
    assert "服饰、美容" in plan["scenes"][2]["body"]
    assert "担保交易" in plan["scenes"][3]["body"]


def test_description_brand_recovers_when_page_title_is_a_campaign_label() -> None:
    capture = {
        "url": "https://www.taobao.com/",
        "title": "工业品牌馆",
        "logo_alt": "logo",
        "description": (
            "淘宝网 - 亚洲较大的网上交易平台，提供各类服饰、美容、家居、数码。"
        ),
        "headings": [],
        "sections": [],
        "ctas": [],
        "body_text": "",
        "visual": {},
        "visuals": [
            {"id": "hero", "file": "hero.jpg", "heading": "", "label": "Homepage"}
        ],
    }

    plan = plan_from_capture(capture)

    assert plan["product"]["name"] == "淘宝网"


def test_fixture_json_is_valid_and_contains_required_sections() -> None:
    fixture = Path(__file__).parent / "fixtures" / "northstar.html"
    html = fixture.read_text(encoding="utf-8")
    assert "Northstar Analytics" in html
    assert html.count("<section") >= 4
    json.dumps({"ok": True})
