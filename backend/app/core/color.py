from __future__ import annotations

import re
from collections import Counter

RGB = tuple[int, int, int]

_RGB_RE = re.compile(
    r"rgba?\(\s*([0-9.]+)[,\s]+([0-9.]+)[,\s]+([0-9.]+)"
    r"(?:[,\s/]+([0-9.]+))?\s*\)",
    re.IGNORECASE,
)


def parse_color(value: str | None) -> RGB | None:
    if not value:
        return None
    raw = value.strip()

    if raw.startswith("#"):
        hex_value = raw[1:]
        if len(hex_value) in {3, 4}:
            hex_value = "".join(ch * 2 for ch in hex_value[:3])
        elif len(hex_value) in {6, 8}:
            hex_value = hex_value[:6]
        else:
            return None
        try:
            return tuple(int(hex_value[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
        except ValueError:
            return None

    match = _RGB_RE.fullmatch(raw)
    if not match:
        return None
    alpha = float(match.group(4)) if match.group(4) is not None else 1.0
    if alpha <= 0.08:
        return None
    return tuple(
        max(0, min(255, round(float(match.group(i))))) for i in range(1, 4)
    )  # type: ignore[return-value]


def to_hex(rgb: RGB) -> str:
    return "#" + "".join(f"{max(0, min(255, channel)):02x}" for channel in rgb)


def relative_luminance(rgb: RGB) -> float:
    def linear(channel: int) -> float:
        value = channel / 255.0
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(channel) for channel in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(first: RGB, second: RGB) -> float:
    light, dark = sorted(
        (relative_luminance(first), relative_luminance(second)), reverse=True
    )
    return (light + 0.05) / (dark + 0.05)


def mix(first: RGB, second: RGB, amount: float) -> RGB:
    amount = max(0.0, min(1.0, amount))
    return tuple(
        round(a * (1.0 - amount) + b * amount)
        for a, b in zip(first, second, strict=True)
    )  # type: ignore[return-value]


def saturation(rgb: RGB) -> float:
    high = max(rgb)
    low = min(rgb)
    if high == 0:
        return 0.0
    # HSL saturation makes near-white colors look fully saturated. Chroma
    # normalized by the brightest channel tracks actual colorfulness better.
    return (high - low) / high


def best_text_color(background: RGB) -> RGB:
    dark = (17, 19, 24)
    light = (248, 247, 243)
    return dark if contrast_ratio(background, dark) >= contrast_ratio(background, light) else light


def readable_against(
    foreground: RGB,
    background: RGB,
    minimum: float = 4.5,
    *,
    prefer_light: bool | None = None,
) -> RGB:
    if contrast_ratio(foreground, background) >= minimum:
        return foreground

    targets = [(248, 247, 243), (17, 19, 24)]
    if prefer_light is not None:
        targets.sort(key=lambda target: relative_luminance(target), reverse=prefer_light)
    else:
        targets.sort(
            key=lambda target: contrast_ratio(target, background), reverse=True
        )
    for target in targets:
        if contrast_ratio(target, background) >= minimum:
            return target
    return best_text_color(background)


def ensure_visibility(
    color: RGB,
    background: RGB,
    minimum: float = 2.4,
) -> RGB:
    if contrast_ratio(color, background) >= minimum:
        return color
    target = (15, 17, 22) if relative_luminance(background) > 0.42 else (248, 247, 243)
    for step in range(1, 11):
        candidate = mix(color, target, step / 10)
        if contrast_ratio(candidate, background) >= minimum:
            return candidate
    return target


def _mode(candidates: list[str]) -> RGB | None:
    counts: Counter[RGB] = Counter()
    for value in candidates:
        parsed = parse_color(value)
        if parsed is not None:
            counts[parsed] += 1
    if not counts:
        return None
    return counts.most_common(1)[0][0]


def build_theme(capture: dict) -> dict[str, str]:
    visual = capture.get("visual") or {}
    background_counts = visual.get("backgrounds") or []

    body_bg = parse_color(visual.get("body_background"))
    if body_bg is None and background_counts:
        body_bg = parse_color(background_counts[0].get("value"))
    if body_bg is None:
        body_bg = (245, 243, 237)

    body_fg = parse_color(visual.get("body_color"))
    if body_fg is None:
        body_fg = best_text_color(body_bg)
    body_fg = readable_against(body_fg, body_bg, 4.8)

    theme_color = parse_color(
        capture.get("theme_color") or visual.get("theme_color")
    )
    button_colors = [
        parsed
        for item in visual.get("button_backgrounds") or []
        if (parsed := parse_color(item.get("value"))) is not None
    ]
    link_colors = [
        parsed
        for item in visual.get("link_colors") or []
        if (parsed := parse_color(item.get("value"))) is not None
    ]
    all_backgrounds = [
        parsed
        for item in background_counts
        if (parsed := parse_color(item.get("value"))) is not None
    ]

    accent_candidates: list[RGB] = []
    if theme_color:
        accent_candidates.extend([theme_color] * 5)
    accent_candidates.extend(button_colors * 3)
    accent_candidates.extend(link_colors * 2)
    accent_candidates.extend(
        rgb for rgb in all_backgrounds if 0.28 <= saturation(rgb) <= 0.96
    )
    accent_candidates = [rgb for rgb in accent_candidates if saturation(rgb) >= 0.2]
    if not accent_candidates:
        accent = (244, 85, 48)
    else:
        accent = max(
            accent_candidates,
            key=lambda rgb: saturation(rgb)
            + 0.12 * min(1.0, contrast_ratio(rgb, body_bg) / 4.0),
        )
    accent = ensure_visibility(accent, body_bg, 2.2)
    accent_ink = readable_against((248, 247, 243), accent, 4.5)

    body_luma = relative_luminance(body_bg)
    if body_luma >= 0.45:
        paper = body_bg
        paper_ink = body_fg
        dark = mix(paper_ink, (13, 15, 20), 0.86)
        dark_ink = readable_against((248, 247, 243), dark, 4.8)
        surface = mix(paper, (255, 255, 255), 0.62)
    else:
        paper = mix(body_bg, accent, 0.06)
        paper_ink = readable_against(body_fg, paper, 4.8, prefer_light=True)
        dark = mix(body_bg, (5, 7, 11), 0.5)
        dark_ink = readable_against((248, 247, 243), dark, 4.8, prefer_light=True)
        surface = mix(body_bg, (255, 255, 255), 0.1)

    fonts = visual.get("fonts") or []
    primary_font = fonts[0].get("value") if fonts else ""

    return {
        "paper": to_hex(paper),
        "paper_ink": to_hex(paper_ink),
        "dark": to_hex(dark),
        "dark_ink": to_hex(dark_ink),
        "surface": to_hex(surface),
        "accent": to_hex(accent),
        "accent_ink": to_hex(accent_ink),
        "font_family": primary_font or "",
    }
