from app.core.color import build_theme, contrast_ratio, parse_color, saturation


def test_parse_color_supports_hex_and_rgb() -> None:
    assert parse_color("#e95d35") == (233, 93, 53)
    assert parse_color("#fff") == (255, 255, 255)
    assert parse_color("rgb(12, 34, 56)") == (12, 34, 56)
    assert parse_color("rgba(12, 34, 56, 0.7)") == (12, 34, 56)
    assert parse_color("rgba(12, 34, 56, 0)") is None
    assert parse_color("not-a-color") is None
    assert saturation((255, 253, 248)) < 0.05
    assert saturation((233, 93, 53)) > 0.7


def test_theme_is_derived_from_page_palette_and_stays_readable() -> None:
    theme = build_theme(
        {
            "theme_color": "#e95d35",
            "visual": {
                "body_background": "rgb(243, 240, 231)",
                "body_color": "rgb(23, 32, 29)",
                "backgrounds": [
                    {"value": "rgb(243, 240, 231)", "count": 20},
                    {"value": "rgb(233, 93, 53)", "count": 5},
                ],
                "button_backgrounds": [
                    {"value": "rgb(233, 93, 53)", "count": 3},
                ],
                "link_colors": [],
                "fonts": [{"value": "Avenir Next, sans-serif", "count": 10}],
            }
        }
    )
    assert theme["paper"] == "#f3f0e7"
    assert theme["accent"] == "#e95d35"
    assert theme["paper_ink"] == "#17201d"
    assert theme["font_family"] == "Avenir Next, sans-serif"
    assert contrast_ratio(
        parse_color(theme["accent"]),
        parse_color(theme["accent_ink"]),
    ) >= 4.5


def test_dark_theme_keeps_light_text_readable() -> None:
    theme = build_theme(
        {
            "visual": {
                "body_background": "rgb(10, 12, 18)",
                "body_color": "rgb(240, 240, 244)",
                "theme_color": "#60e3a1",
                "backgrounds": [{"value": "rgb(10, 12, 18)", "count": 12}],
                "button_backgrounds": [],
                "link_colors": [],
                "fonts": [],
            }
        }
    )
    assert theme["dark"].startswith("#")
    assert contrast_ratio(
        parse_color(theme["dark"]),
        parse_color(theme["dark_ink"]),
    ) >= 4.8
