"""Wallpaper-aware color schemes and persistent appearance defaults."""
import colorsys
import re

from .i18n import tr

PRESETS = (
    (tr('雾白'), "#edf0f4"), (tr('暖砂'), "#e9e1d6"),
    (tr('鼠尾草'), "#dde7df"), (tr('雾蓝'), "#dce6f1"),
    (tr('石墨'), "#24252b"), (tr('深海'), "#1c2c3c"),
    (tr('松林'), "#21362f"), (tr('暮紫'), "#302b40"),
)


def number(value, default, low, high):
    try:
        return max(low, min(high, float(value)))
    except (TypeError, ValueError):
        return default


def normalize_settings(settings):
    """Migrate the previous heavily blurred/opaque desktop once, in memory.

    Existing file paths and unrelated preferences are preserved. Applying the
    appearance saves the version; subsequent user choices are never reset.
    """
    result = dict(settings)
    legacy = result.get("appearance_version", 0) != 2
    result["bg_blur"] = number(result.get("bg_blur"), 0, 0, 24)
    result["bg_dim"] = number(result.get("bg_dim"), .12, 0, .8)
    result["panel_opacity"] = number(result.get("panel_opacity"), .28, .08, 1)
    if legacy:
        result["bg_blur"] = min(2, result["bg_blur"])
        result["bg_dim"] = min(.18, result["bg_dim"])
        result["panel_opacity"] = min(.30, result["panel_opacity"])
    result["appearance_version"] = 2
    if not isinstance(result.get("bg_image", ""), str):
        result["bg_image"] = ""
    if result.get("bg_mode") not in ("image", "solid", "generated"):
        result["bg_mode"] = "image" if result.get("bg_image") else "solid"
    if result.get("bg_fit") not in ("cover", "contain"):
        result["bg_fit"] = "cover"
    if result.get("color_scheme") not in ("auto", "light", "dark"):
        result["color_scheme"] = "auto"
    color = result.get("bg_color", "#24252b")
    result["bg_color"] = color if valid_color(color) else "#24252b"
    favorites = result.get("favorite_colors", [])
    result["favorite_colors"] = list(dict.fromkeys(
        color.lower() for color in favorites if valid_color(color)))[:12] if isinstance(favorites, list) else []
    return result


def valid_color(color):
    return isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color) is not None


def rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def hex_color(channels):
    return "#%02x%02x%02x" % tuple(round(max(0, min(255, channel))) for channel in channels)


def blend(first, second, amount):
    return hex_color(a * (1 - amount) + b * amount for a, b in zip(rgb(first), rgb(second)))


def luminance(color):
    channels = [channel / 255 for channel in rgb(color)]
    linear = [channel / 12.92 if channel <= .04045 else ((channel + .055) / 1.055) ** 2.4
              for channel in channels]
    return sum(a * b for a, b in zip(linear, (.2126, .7152, .0722)))


def contrast(first, second):
    a, b = sorted((luminance(first), luminance(second)))
    return (b + .05) / (a + .05)


def make_tokens(settings, sample=None):
    image_sample = valid_color(sample)
    sample = sample if valid_color(sample) else settings.get("bg_color", "#24252b")
    if not valid_color(sample):
        sample = "#24252b"
    mode = settings.get("color_scheme", "auto")
    dark = mode == "dark" or (mode != "light" and luminance(sample) < .38)
    hue, _, saturation = colorsys.rgb_to_hls(*(channel / 255 for channel in rgb(sample)))
    # Tint every surface from the same source, keeping saturation restrained.
    surface = hex_color(channel * 255 for channel in colorsys.hls_to_rgb(
        hue, .105 if dark else .97, min(.16, saturation)))
    accent = hex_color(channel * 255 for channel in colorsys.hls_to_rgb(
        hue if saturation > .08 else .71, .78 if dark else .34, .43 if dark else .36))
    text = "#f7f7fa" if dark else "#17202b"
    muted = "#e1dfe6" if dark else "#35414e"
    opacity = number(settings.get("panel_opacity"), .28, .08, 1)
    veil = number(settings.get("bg_dim"), .12, 0, .8) if image_sample else 0
    # Manual mode overrides must remain readable even on the opposite color.
    while veil < .9:
        displayed = blend(sample, surface, veil)
        if contrast(text, displayed) >= 4.5 and contrast(muted, displayed) >= 3:
            break
        veil = min(.9, veil + .025)
    return dict(dark=dark, text=text, muted=muted, subtle=muted,
                surface=surface, sample=sample, accent=accent,
                on_accent="#171b24" if dark else "#ffffff",
                selection=blend(surface, accent, .24),
                selected_text=text, border="rgba(255,255,255,35)" if dark else "rgba(25,37,50,35)",
                icon=muted, tile="rgba(255,255,255,24)" if dark else "rgba(255,255,255,85)",
                positive="#a5efcb" if dark else "#1b684a", danger="#ffb6bf" if dark else "#a32840",
                opacity=opacity, veil=veil)


def rgba(color, opacity):
    return "rgba(%d,%d,%d,%d)" % (*rgb(color), round(max(0, min(1, opacity)) * 255))
