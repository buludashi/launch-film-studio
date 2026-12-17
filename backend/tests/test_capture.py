from app.services.capture import hero_heading_from_extraction


def test_hero_heading_falls_back_to_title_when_page_has_no_headings() -> None:
    assert (
        hero_heading_from_extraction(
            {
                "title": "百度一下，你就知道",
                "headings": [],
            }
        )
        == "百度一下，你就知道"
    )


def test_hero_heading_prefers_first_non_empty_heading() -> None:
    assert (
        hero_heading_from_extraction(
            {
                "title": "Fallback title",
                "headings": [
                    {"text": "   "},
                    {"text": "真实产品标题"},
                ],
            }
        )
        == "真实产品标题"
    )
