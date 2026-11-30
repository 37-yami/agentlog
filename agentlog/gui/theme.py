"""Coordinated dark surfaces and cached wallpaper rendering for the GUI."""
import tkinter as tk
from tkinter import ttk

# Palette (fixed dark widget colors; the window background is user-selectable)
CONTENT = "#101820"
CARD = "#1a252f"
CARD_IN = "#202e39"
ACCENT = "#5dd6bb"
TEXT = "#edf3f6"
SUB = "#a0b1bf"
DANGER = "#ed8c96"
FONT = ("Microsoft YaHei", 10)

# Preset background colors (dark-coordinated)
PRESET_COLORS = ["#12131b", "#0e1626", "#191226", "#0f1a17",
                 "#1d1712", "#141a24"]

try:
    from PIL import (Image, ImageDraw, ImageFilter, ImageOps, ImageTk)
    HAS_PIL = True
except ImportError:  # pragma: no cover
    HAS_PIL = False


class Wallpaper:
    """Window background. Three modes:

    - "generated" (default): a midnight / teal gradient drawn at runtime;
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
        self._glass = {}        # region / size / appearance -> PhotoImage
        self.error = None

    def _generate(self, w, h):
        """A restrained teal / midnight gradient, without external assets."""
        sw, sh = 320, 200
        img = Image.new("RGB", (sw, sh), CONTENT)
        glow = Image.new("RGB", (sw, sh), CONTENT)
        draw = ImageDraw.Draw(glow)
        draw.ellipse((40, -160, 410, 190), fill="#20585b")
        draw.ellipse((-100, 70, 170, 320), fill="#243658")
        glow = glow.filter(ImageFilter.GaussianBlur(65))
        return Image.blend(img, glow, .75).resize((w, h), Image.Resampling.LANCZOS)

    def _base(self):
        if self._img is None:
            if self.mode == "image" and self.path:
                with Image.open(self.path) as source:
                    source = ImageOps.exif_transpose(source)
                    rgba = source.convert("RGBA")
                    matte = Image.new("RGBA", rgba.size, CONTENT)
                    self._img = Image.alpha_composite(matte, rgba).convert("RGB")
            else:
                self._img = self._generate(1600, 1000)
        return self._img

    def invalidate(self):
        self._img = None
        self._photo = None
        self._photo_img = None
        self._size = None
        self._glass.clear()
        self.error = None

    def render(self, w, h, dim=0.25, fit="cover"):
        """Render independently of Tk, preserving aspect ratio and EXIF rotation.

        Invalid images fall back to the built-in wallpaper and retain an error
        for the caller to report. Letterboxing uses the theme background.
        """
        if not HAS_PIL or w < 4 or h < 4 or self.mode == "solid":
            return None
        try:
            source = self._base()
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            self.error = str(exc)
            self._img = self._generate(1600, 1000)
            source = self._img
        size = (w, h)
        if fit == "contain":
            contained = ImageOps.contain(source, size, Image.Resampling.LANCZOS)
            img = Image.new("RGB", size, CONTENT)
            img.paste(contained, ((w - contained.width) // 2,
                                 (h - contained.height) // 2))
        else:
            img = ImageOps.fit(source, size, Image.Resampling.LANCZOS)
        return Image.blend(img, Image.new("RGB", size, CONTENT),
                           max(0.0, min(1.0, dim)))

    def photo(self, w, h, dim=0.25, fit="cover"):
        """PhotoImage at window size (cover-crop), optionally blended
        toward the dark chrome color (`dim`, 0.0 = original). Also keeps
        the PIL copy for alignment. None if unavailable (solid mode /
        no Pillow)."""
        if not HAS_PIL or w < 4 or h < 4 or self.mode == "solid":
            return None
        if self._size == (w, h, dim, fit) and self._photo is not None:
            return self._photo
        try:
            img = self.render(w, h, dim, fit)
            self._glass.clear()
            self._photo_img = img
            self._photo = ImageTk.PhotoImage(img)
            self._size = (w, h, dim, fit)
            return self._photo
        except OSError:
            return None

    def fusion_colors(self, opacity=0.88):
        """Dark, opaque (card, input) colors tinted by the image average."""
        if not HAS_PIL or self.mode != "image" or self.error or not self.path:
            return None
        try:
            avg = self._base().resize((1, 1), Image.LANCZOS).getpixel((0, 0))
            base = "#%02x%02x%02x" % avg
            return blend(base, CARD, opacity), blend(base, CARD_IN, opacity)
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
        ck = (key, x, y, w, h, radius, brightness)
        if ck in self._glass:
            return self._glass[ck]
        img = win_img.crop((x, y, x + w, y + h))
        img = Image.blend(img, Image.new("RGB", (w, h), CARD), 1 - brightness)
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h - 1],
                                               radius=radius, fill=255)
        rgba = img.convert("RGBA")
        rgba.putalpha(mask)
        photo = ImageTk.PhotoImage(rgba)
        self._glass[ck] = photo
        return photo


class Card(tk.Canvas):
    """Rounded surface with wallpaper-aligned corners; content is in inner."""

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
        if int(float(self.cget("height"))) != need:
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
        self._sync_offset()


def blend(first, second, amount):
    """Blend two RGB colors; amount is the contribution of the second."""
    amount = max(0.0, min(1.0, amount))
    a = [int(first[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(second[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * amount)
                                   for x, y in zip(a, b))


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
        if style.theme_use() != "clam":
            style.theme_use("clam")
    except tk.TclError:
        pass
    root.configure(bg=background)
    style.configure(".", background=card_c, foreground=TEXT, font=FONT,
                    borderwidth=0, focuscolor=ACCENT)
    style.configure("TFrame", background=card_c)
    style.configure("TLabel", background=card_c, foreground=TEXT)
    style.configure("Sub.TLabel", background=card_c, foreground=SUB)
    style.configure("Title.TLabel", background=card_c, foreground=TEXT,
                    font=("Microsoft YaHei", 13, "bold"))
    # Notebook (tabs)
    style.configure("TNotebook", background=background, borderwidth=0,
                    tabmargins=(0, 0, 0, 8))
    style.configure("TNotebook.Tab", background=card_in, foreground=SUB,
                    padding=(18, 9), borderwidth=0)
    style.map("TNotebook.Tab",
              background=[("selected", card_c), ("active", card_in)],
              foreground=[("selected", ACCENT), ("active", TEXT)],
              expand=[("selected", (0, 0, 0, 1))])
    style.configure("TButton", background=card_c, foreground=TEXT,
                    borderwidth=0, focusthickness=1, focuscolor=ACCENT, padding=(14, 7))
    style.map("TButton",
              background=[("pressed", card_in), ("active", card_in)],
              foreground=[("disabled", SUB)])
    style.configure("Accent.TButton", background=ACCENT, foreground=CONTENT,
                    font=("Microsoft YaHei", 10, "bold"))
    style.map("Accent.TButton", background=[("disabled", card_in),
              ("pressed", "#42b79e"), ("active", "#81e5cf")],
              foreground=[("disabled", SUB), ("!disabled", CONTENT)])
    style.configure("Danger.TButton", background=card_c, foreground=DANGER)
    style.map("Danger.TButton",
              background=[("pressed", "#50323d"), ("active", "#3c2c36")])
    # Treeview (default style name so every tree picks it up unchanged)
    style.configure("Treeview", background=card_in, foreground=TEXT,
                    fieldbackground=card_in, rowheight=34, borderwidth=0,
                    font=FONT)
    style.configure("Treeview.Heading", background=card_c,
                    foreground=SUB, font=("Microsoft YaHei", 10, "bold"),
                    relief="flat", borderwidth=0, padding=(10, 9))
    style.map("Treeview", background=[("selected", ACCENT)],
              foreground=[("selected", CONTENT)])
    style.map("Treeview.Heading", background=[("active", card_in)])
    style.configure("Vertical.TScrollbar", background=card_c,
                    troughcolor=background, borderwidth=0, arrowsize=12)
    style.configure("Horizontal.TScrollbar", background=card_c,
                    troughcolor=background, borderwidth=0, arrowsize=12)
    style.configure("Horizontal.TScale", background=card_c,
                    troughcolor=card_in, borderwidth=0)
    # Entry / Combobox / Spinbox / Checkbutton (default style names)
    style.configure("TEntry", fieldbackground=card_in, foreground=TEXT,
                    insertcolor=TEXT, borderwidth=0, padding=5)
    style.configure("TCombobox", fieldbackground=card_in,
                    foreground=TEXT, background=card_c, arrowcolor=SUB,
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
