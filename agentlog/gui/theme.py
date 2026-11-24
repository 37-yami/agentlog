"""Dark theme helpers for the agentlog GUI.

Keeps the original layout untouched - this only restyles widgets (dark ttk
theme) and provides the user-selectable background color (presets + custom,
persisted by the GUI itself).
"""
import tkinter as tk
from tkinter import ttk

# Palette (fixed dark widget colors; the window background is user-selectable)
CONTENT = "#191b26"   # default window background
CARD = "#20222e"      # bars / panels
CARD_IN = "#262938"   # tree fields, entries
ACCENT = "#7c6ff0"    # emphasis / selection
TEXT = "#e8eaf2"      # primary text
SUB = "#8b90a6"       # secondary text
DANGER = "#ff7043"    # warnings / destructive
FONT = ("Microsoft YaHei", 10)

# Preset background colors (dark-coordinated)
PRESET_COLORS = ["#12131b", "#0e1626", "#191226", "#0f1a17",
                 "#1d1712", "#141a24"]

try:
    from PIL import (Image, ImageDraw, ImageEnhance, ImageFilter, ImageTk)
    HAS_PIL = True
except ImportError:  # pragma: no cover
    HAS_PIL = False


class Wallpaper:
    """Window background. Three modes:

    - "generated" (default): a light abstract wallpaper drawn at runtime
      (soft diagonal gradient + large pastel curved bands + glossy circles,
      MCHOSE-style) - no user file needed;
    - "image": a user-selected picture, cover-cropped;
    - "solid": plain color (falls back to this without Pillow).
    """

    def __init__(self, path=None, mode=None):
        if mode is None:
            mode = "image" if path else "generated"
        self.mode = mode
        self.path = path
        self._img = None        # last loaded PIL image (unscaled)
        self._photo = None      # current PhotoImage (keep referenced)
        self._photo_img = None  # PIL copy of the window-size image
        self._size = None
        self._glass = {}        # (key, w, h) -> PhotoImage

    # ---- generated light wallpaper (MCHOSE-like) -----------------------
    _GEN_SEED = 20261124

    def _generate(self, w, h):
        """Light abstract wallpaper: soft gradient + pastel curved bands +
        glossy circles. Drawn at quarter scale, blurred, upscaled."""
        import random
        sw, sh = max(160, w // 4), max(100, h // 4)
        rnd = random.Random(self._GEN_SEED)
        img = Image.new("RGB", (sw, sh))
        top, bottom = (238, 240, 246), (222, 226, 236)
        px = img.load()
        for y in range(sh):
            for x in range(sw):
                t = (x + y) / (sw + sh)
                px[x, y] = tuple(int(a + (b - a) * t)
                                 for a, b in zip(top, bottom))
        # large pastel curved bands (wide ellipses, heavy blur)
        band = Image.new("RGB", (sw, sh), (0, 0, 0))
        d = ImageDraw.Draw(band)
        pastels = [(201, 212, 234),  # pale blue
                   (216, 207, 232),  # pale violet
                   (232, 210, 218),  # pale rose
                   (204, 228, 226)]  # pale teal
        for color in pastels:
            cx, cy = rnd.randint(-sw // 3, sw), rnd.randint(-sh // 3, sh)
            rx = rnd.randint(sw // 3, sw * 2 // 3)
            ry = rnd.randint(sh // 4, sh // 2)
            rot = rnd.randint(0, 90)
            layer = Image.new("RGB", (sw, sh), (0, 0, 0))
            ImageDraw.Draw(layer).ellipse(
                [cx - rx, cy - ry, cx + rx, cy + ry], fill=color)
            layer = layer.rotate(rot, center=(sw / 2, sh / 2))
            band = Image.blend(band, layer, 0.5)
        band = band.filter(ImageFilter.GaussianBlur(sw // 12))
        img = Image.blend(img, band, 0.55)
        # glossy circles: brighter core fading out
        gloss = Image.new("L", (sw, sh), 0)
        gd = ImageDraw.Draw(gloss)
        for _ in range(3):
            cx, cy = rnd.randint(0, sw), rnd.randint(0, sh)
            r = rnd.randint(sh // 8, sh // 3)
            for i in range(r, 0, -2):
                gd.ellipse([cx - i, cy - i, cx + i, cy + i],
                           outline=255 - int(200 * i / r))
        gloss = gloss.filter(ImageFilter.GaussianBlur(3))
        white = Image.new("RGB", (sw, sh), (255, 255, 255))
        img = Image.composite(white, img, gloss.point(lambda v: v // 3))
        return img.resize((w, h), Image.LANCZOS)

    def _base(self):
        if self._img is None:
            if self.mode == "image" and self.path:
                self._img = Image.open(self.path).convert("RGB")
            else:
                self._img = self._generate(1600, 1000)
        return self._img

    def invalidate(self):
        self._img = None
        self._photo = None
        self._photo_img = None
        self._size = None
        self._glass.clear()

    def photo(self, w, h, dim=0.0):
        """PhotoImage at window size (cover-crop), optionally blended
        toward the dark chrome color (`dim`, 0.0 = original). Also keeps
        the PIL copy for alignment. None if unavailable (solid mode /
        no Pillow)."""
        if not HAS_PIL or w < 4 or h < 4 or self.mode == "solid":
            return None
        if self._size == (w, h, dim) and self._photo is not None:
            return self._photo
        try:
            img = self._base()
            iw, ih = img.size
            scale = max(w / iw, h / ih)
            img = img.resize((max(w, int(iw * scale + .5)),
                              max(h, int(ih * scale + .5))),
                             Image.LANCZOS)
            x, y = (img.width - w) // 2, (img.height - h) // 2
            img = img.crop((x, y, x + w, y + h))
            if dim > 0:
                overlay = Image.new("RGB", img.size, "#14161f")
                img = Image.blend(img, overlay, dim)
            self._photo_img = img
            self._photo = ImageTk.PhotoImage(img)
            self._size = (w, h, dim)
            return self._photo
        except OSError:
            return None

    def fusion_colors(self):
        """(card, card_in) surface colors derived from the image: average
        color darkened, so panels blend with the wallpaper instead of
        covering it with flat gray blocks. None when unavailable."""
        if not HAS_PIL or not self.path:
            return None
        try:
            avg = self._base().resize((1, 1), Image.LANCZOS).getpixel((0, 0))
            base = "#%02x%02x%02x" % avg
            return shade(base, 0.38), shade(base, 0.30)
        except OSError:
            return None

    def glass_photo(self, key, box, radius, brightness=0.55):
        """Rounded 'glass' tile for a card: the wallpaper region behind the
        card (pixel-aligned with photo()), darkened, with transparent
        rounded corners - the real wallpaper shows through the corners and
        the card surface carries the wallpaper texture. None if
        unavailable; call photo(win_w, win_h) first."""
        if not HAS_PIL or not self.path:
            return None
        x, y, w, h = box
        win_img = getattr(self, "_photo_img", None)
        if win_img is None or w < 8 or h < 8:
            return None
        if x < 0 or y < 0 or x + w > win_img.width or y + h > win_img.height:
            return None
        ck = (key, w, h)
        if ck in self._glass:
            return self._glass[ck]
        img = win_img.crop((x, y, x + w, y + h))
        img = ImageEnhance.Brightness(img).enhance(brightness)
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h - 1],
                                               radius=radius, fill=255)
        rgba = img.convert("RGBA")
        rgba.putalpha(mask)
        photo = ImageTk.PhotoImage(rgba)
        self._glass[ck] = photo
        return photo


class Card(tk.Canvas):
    """Rounded-card container in the Invoiceeee style: the bottom layer is
    the SHARED window wallpaper image, negatively offset so the card shows
    exactly the wallpaper behind it (visible through the rounded corners);
    above it an opaque rounded rectangle; widgets live in `card.inner`.
    """

    RADIUS = 14

    def __init__(self, master, bg=CARD, radius=None, **kw):
        self.radius = radius or self.RADIUS
        super().__init__(master, bg=master["bg"] if hasattr(master, "keys")
                         else CONTENT, highlightthickness=0, bd=0, **kw)
        self._card_bg = bg
        self._root_win = None
        self._wp_photo = None
        self._bg_item = self.create_image(0, 0, anchor="nw")
        self.inner = tk.Frame(self, bg=bg)
        self._win = self.create_window(0, 0, anchor="nw", window=self.inner)
        self.bind("<Configure>", lambda e: self.redraw())
        # canvas has no content-based size request of its own: mirror the
        # inner frame's requested height so pack() gives the card room
        self.inner.bind("<Configure>", self._sync_size)

    def set_root_win(self, root_win):
        """Needed to compute the negative wallpaper offset."""
        self._root_win = root_win

    def set_colors(self, bg=None, surface=None):
        """Recolor after a theme/background change."""
        if bg:
            self.config(bg=bg)
        if surface:
            self._card_bg = surface
            self.inner.config(bg=surface)
        self.redraw()

    def _sync_size(self, _e=None):
        need = self.inner.winfo_reqheight() + self.radius + 10
        self.config(height=need)

    def refresh_wallpaper(self, photo):
        """Called by the window after the wallpaper was repainted: share the
        same PhotoImage and align it so the card 'punches through'."""
        self._wp_photo = photo
        if photo is not None:
            self.itemconfigure(self._bg_item, image=photo)
            self.after_idle(self._sync_offset)
        else:
            self.itemconfigure(self._bg_item, image="")

    def _sync_offset(self):
        """Offset the shared wallpaper so this card shows the region right
        behind it (rounded corners reveal it)."""
        if self._root_win is None:
            return
        try:
            x = self.winfo_rootx() - self._root_win.winfo_rootx()
            y = self.winfo_rooty() - self._root_win.winfo_rooty()
            self.coords(self._bg_item, -x, -y)
        except Exception:
            pass

    def redraw(self):
        # Only remove the decorative layer (tag "card_bg") - NEVER delete
        # the window item holding `inner`, or all child widgets vanish.
        self.delete("card_bg")
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 4 or h < 4:
            return
        r = min(self.radius, w // 2, h // 2)
        import math
        pts = []

        def arc(cx, cy, a0, a1):
            steps = r // 2 or 1
            for i in range(steps + 1):
                a = math.radians(a0 + (a1 - a0) * i / steps)
                pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))

        arc(r, r, 180, 270); arc(w - r, r, 270, 360)
        arc(w - r, h - r, 0, 90); arc(r, h - r, 90, 180)
        self.create_polygon(pts, smooth=True, fill=self._card_bg,
                            outline="", tags="card_bg")
        self.coords(self._win, r // 2 + 8, r // 2 + 4)
        self.itemconfigure(self._win, width=w - r - 16, height=h - r - 10)
        # stack: shared wallpaper (bottom) < rounded body < content
        self.tag_lower(self._bg_item)
        self.tag_raise(self._win)


def shade(hex_color, factor):
    """Darken (factor < 1) / lighten (factor > 1) a #rrggbb color."""
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % (max(0, min(255, int(r * factor))),
                               max(0, min(255, int(g * factor))),
                               max(0, min(255, int(b * factor))))


def luminance(hex_color):
    """Relative luminance 0..1 (used to warn about too-bright backgrounds)."""
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255


def apply_dark_theme(root, background=None, surface=None):
    """Apply the dark ttk styles. `background` only recolors the window
    surface (root + gaps around the rounded cards); widget panels stay in
    the fixed dark palette so text contrast is guaranteed - unless
    `surface` (a (card, card_in) color pair derived from a wallpaper) is
    given, in which case panels blend with the image. Re-run any time."""
    background = background or CONTENT
    if luminance(background) > 0.55:
        # keep text readable even if a bright custom color slips through
        background = shade(background, 0.5)
    card_c, card_in = surface if surface else (CARD, CARD_IN)
    if luminance(card_c) > 0.45:  # fusion color must stay dark enough
        card_c = shade(card_c, 0.6)
        card_in = shade(card_in, 0.6)
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    root.configure(bg=background)
    style.configure(".", background=card_c, foreground=TEXT, font=FONT,
                    borderwidth=0, focuscolor=ACCENT)
    style.configure("TFrame", background=card_c)
    style.configure("TLabel", background=card_c, foreground=TEXT)
    style.configure("Sub.TLabel", background=card_c, foreground=SUB)
    # Notebook (tabs)
    style.configure("TNotebook", background=background, borderwidth=0,
                    tabmargins=(8, 6, 8, 0))
    style.configure("TNotebook.Tab", background=card_in, foreground=SUB,
                    padding=(16, 7), borderwidth=0)
    style.map("TNotebook.Tab",
              background=[("selected", card_c), ("active", card_in)],
              foreground=[("selected", TEXT), ("active", TEXT)],
              expand=[("selected", (0, 0, 0, 1))])
    style.configure("TButton", background=card_c, foreground=TEXT,
                    borderwidth=0, focusthickness=0, padding=(12, 5))
    style.map("TButton",
              background=[("pressed", ACCENT), ("active", card_in)],
              foreground=[("disabled", SUB)])
    style.configure("Danger.TButton", background=DANGER, foreground="#ffffff")
    style.map("Danger.TButton",
              background=[("pressed", "#ff8a63"), ("active", "#ff8a63")])
    # Treeview (default style name so every tree picks it up unchanged)
    style.configure("Treeview", background=card_in, foreground=TEXT,
                    fieldbackground=card_in, rowheight=28, borderwidth=0,
                    font=FONT)
    style.configure("Treeview.Heading", background=card_c,
                    foreground=SUB, font=("Microsoft YaHei", 10, "bold"),
                    relief="flat", borderwidth=0, padding=(8, 5))
    style.map("Treeview", background=[("selected", ACCENT)],
              foreground=[("selected", "#ffffff")])
    style.map("Treeview.Heading", background=[("active", card_in)])
    style.configure("Vertical.TScrollbar", background=card_c,
                    troughcolor=background, borderwidth=0, arrowsize=12)
    # Entry / Combobox / Spinbox / Checkbutton (default style names)
    style.configure("TEntry", fieldbackground=card_in, foreground=TEXT,
                    insertcolor=TEXT, borderwidth=0, padding=5)
    style.configure("TCombobox", fieldbackground=card_in,
                    foreground=TEXT, background=CARD, arrowcolor=SUB,
                    borderwidth=0, padding=5)
    style.map("TCombobox",
              fieldbackground=[("readonly", card_in)],
              foreground=[("readonly", TEXT)])
    root.option_add("*TCombobox*Listbox.background", card_in)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
    style.configure("TSpinbox", fieldbackground=card_in, foreground=TEXT,
                    background=card_c, arrowcolor=SUB, borderwidth=0, padding=4)
    style.map("TSpinbox",
              fieldbackground=[("readonly", card_in)],
              foreground=[("readonly", TEXT)],
              arrowcolor=[("active", ACCENT)])
    style.configure("TCheckbutton", background=card_c,
                    foreground=TEXT, focuscolor=CARD, font=FONT)
    style.map("TCheckbutton", background=[("active", card_c)],
              indicatorcolor=[("selected", ACCENT), ("!selected", card_in)])
    return background
