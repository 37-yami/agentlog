"""Theme migration, contrast, and Qt appearance integration regressions."""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentlog.gui.appearance import (
    PRESETS, blend, contrast, make_tokens, normalize_settings,
)
from agentlog.gui.desktop_data import load_settings


class TestAppearanceTokens(unittest.TestCase):
    def test_legacy_preferences_migrate_without_losing_the_picture(self):
        old = dict(bg_mode="image", bg_image="wallpaper.png", bg_blur=18,
                   bg_dim=.6, panel_opacity=.94, output_formats=["md", "json"])
        result = normalize_settings(old)
        self.assertEqual(result["bg_image"], "wallpaper.png")
        self.assertEqual(result["output_formats"], ["md", "json"])
        self.assertLessEqual(result["bg_blur"], 2)
        self.assertLessEqual(result["bg_dim"], .18)
        self.assertLessEqual(result["panel_opacity"], .3)
        self.assertEqual(old["bg_blur"], 18)

    def test_saved_v2_preferences_are_not_reset(self):
        settings = dict(appearance_version=2, bg_blur=17, bg_dim=.7,
                        panel_opacity=.82, color_scheme="light")
        result = normalize_settings(settings)
        for key, value in settings.items():
            self.assertEqual(result[key], value)

    def test_defaults_preserve_image_details(self):
        result = normalize_settings({})
        self.assertEqual(result["bg_blur"], 0)
        self.assertLess(result["panel_opacity"], .4)
        self.assertEqual(result["color_scheme"], "auto")

    def test_malformed_preferences_are_safe(self):
        result = normalize_settings(dict(bg_blur="invalid", bg_color="bad",
                                         panel_opacity=[], favorite_colors=["invalid", "#AABBCC", "#aabbcc"],
                                         bg_image={}, bg_mode="invalid", bg_fit="invalid"))
        self.assertEqual(result["favorite_colors"], ["#aabbcc"])
        self.assertEqual(result["bg_image"], "")
        self.assertEqual(result["bg_fit"], "cover")

    def test_auto_mode_follows_picture_instead_of_old_solid_color(self):
        self.assertFalse(make_tokens({"bg_color": "#000000"}, "#eeeeee")["dark"])
        self.assertTrue(make_tokens({"bg_color": "#ffffff"}, "#222222")["dark"])

    def test_manual_scheme_overrides_auto(self):
        self.assertTrue(make_tokens({"color_scheme": "dark"}, "#ffffff")["dark"])
        self.assertFalse(make_tokens({"color_scheme": "light"}, "#000000")["dark"])

    def test_forced_modes_keep_readable_text_on_opposite_background(self):
        for color, mode in (("#ffffff", "dark"), ("#000000", "light")):
            tokens = make_tokens({"bg_color": color, "color_scheme": mode})
            displayed = blend(color, tokens["surface"], tokens["veil"])
            self.assertGreaterEqual(contrast(tokens["text"], displayed), 4.5)
            self.assertGreaterEqual(contrast(tokens["muted"], displayed), 3)

    def test_presets_cover_light_and_dark_and_keep_text_readable(self):
        modes = set()
        for _, color in PRESETS:
            tokens = make_tokens({"bg_color": color})
            modes.add(tokens["dark"])
            self.assertGreaterEqual(contrast(tokens["text"], color), 4.5)
            self.assertGreaterEqual(contrast(tokens["text"], tokens["surface"]), 4.5)
            self.assertGreaterEqual(contrast(tokens["on_accent"], tokens["accent"]), 4.5)
        self.assertEqual(modes, {False, True})

    def test_surfaces_are_tinted_by_the_image(self):
        red = make_tokens({}, "#9b5242")
        blue = make_tokens({}, "#42529b")
        self.assertNotEqual(red["surface"], blue["surface"])
        self.assertNotEqual(red["accent"], blue["accent"])


HAS_QT = importlib.util.find_spec("PyQt6") is not None
if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QColor
    from PyQt6.QtWidgets import QApplication, QFrame
    from agentlog.gui.qt_app import AppearanceDialog, Backdrop, DesktopWindow
    from agentlog.gui.desktop_widgets import widget_tokens


@unittest.skipUnless(HAS_QT, "Qt is an optional GUI dependency")
class TestDesktopAppearance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="agentlog-appearance-")
        self.addCleanup(self.tmp.cleanup)
        self.config = Path(self.tmp.name) / "settings.json"
        with patch.object(DesktopWindow, "create_tray", lambda window: setattr(window, "tray", None)), \
                patch.object(DesktopWindow, "autostart_enabled", return_value=False):
            self.window = DesktopWindow(self.tmp.name, self.config, autoload=False)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.status_timer.stop()
        self.window.pool.waitForDone()
        self.window._quitting = True
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_one_wallpaper_covers_sidebar_title_and_status(self):
        root = self.window.centralWidget()
        self.assertIs(root, self.window.backdrop)
        sidebar = self.window.findChild(QFrame, "Sidebar")
        self.assertTrue(root.isAncestorOf(sidebar))
        self.assertIs(self.window.title_bar.parentWidget(), root)
        self.assertIs(self.window.statusBar().parentWidget(), root)
        self.assertTrue(self.window.windowFlags() & Qt.WindowType.FramelessWindowHint)

    def test_every_section_and_delegate_follows_the_same_mode(self):
        for color, dark in (("#edf0f4", False), ("#21362f", True)):
            self.window.apply_appearance(dict(self.window.settings, bg_mode="solid", bg_color=color))
            self.app.processEvents()
            for widget in (self.window.title_bar, self.window.detail,
                           self.window.file_table, self.window.statusBar()):
                self.assertEqual(widget_tokens(widget)["dark"], dark)
            self.assertEqual(self.window.tokens["text"], widget_tokens(self.window.session_table)["text"])

    def test_dialog_cancel_does_not_change_the_window_or_settings(self):
        before = dict(self.window.settings)
        dialog = AppearanceDialog(before, self.window)
        dialog.pick_preset("#edf0f4")
        dialog.blur.setValue(0)
        dialog.reject()
        self.assertEqual(self.window.settings, before)
        self.assertFalse(self.config.exists())

    def test_presets_apply_and_survive_reloading(self):
        dialog = AppearanceDialog(self.window.settings, self.window)
        dialog.pick_preset("#dde7df")
        dialog.accept()
        self.assertEqual(len(dialog.swatches), 8)
        self.assertFalse(dialog.preview.tokens["dark"])
        self.assertTrue(self.window.persist(**dialog.settings))
        self.window.apply_appearance(dialog.settings)
        restored = normalize_settings(load_settings(self.config))
        self.assertEqual(restored["bg_color"], "#dde7df")
        self.assertEqual(restored["bg_mode"], "solid")
        self.assertEqual(restored["bg_blur"], 0)

    def test_custom_colors_are_saved_as_favorites(self):
        dialog = AppearanceDialog(self.window.settings, self.window)
        with patch("agentlog.gui.qt_app.QColorDialog.getColor", return_value=QColor("#d3cbbd")):
            dialog.pick_color()
        dialog.accept()
        self.window.persist(**dialog.settings)
        restored = AppearanceDialog(load_settings(self.config), self.window)
        self.assertEqual(restored.settings["favorite_colors"], ["#d3cbbd"])
        restored.remove_favorite("#d3cbbd")
        self.assertEqual(restored.settings["favorite_colors"], [])
        restored.reject()

    def test_explicit_scheme_persists_when_picking_presets(self):
        dialog = AppearanceDialog(self.window.settings, self.window)
        dialog.scheme.setCurrentIndex(dialog.scheme.findData("dark"))
        dialog.pick_preset("#edf0f4")
        dialog.accept()
        self.assertTrue(dialog.preview.tokens["dark"])
        self.assertEqual(dialog.settings["color_scheme"], "dark")

    def test_resize_handles_and_maximize_restore_work(self):
        self.assertEqual(len(self.window.resize_handles), 8)
        self.window.resize(1200, 760)
        self.app.processEvents()
        self.assertEqual(self.window.resize_handles[1].x(), self.window.width() - 5)
        self.window.title_bar.toggle_maximized()
        self.app.processEvents()
        self.assertTrue(self.window.isMaximized())
        self.assertTrue(all(not handle.isVisible() for handle in self.window.resize_handles))
        self.window.title_bar.toggle_maximized()
        self.app.processEvents()
        self.assertFalse(self.window.isMaximized())

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "Pillow is optional")
    def test_image_theme_and_cache_follow_changes_without_reopening_on_opacity(self):
        from PIL import Image
        path = Path(self.tmp.name) / "bright.png"
        Image.new("RGB", (80, 50), "#eeeeee").save(path)
        settings = dict(self.window.settings, bg_mode="image", bg_image=str(path), color_scheme="auto", bg_blur=0)
        with patch("PIL.Image.open", wraps=Image.open) as opened:
            self.window.apply_appearance(settings)
            self.assertFalse(self.window.tokens["dark"])
            self.window.apply_appearance(dict(settings, panel_opacity=.2))
            self.window.apply_appearance(dict(settings, color_scheme="dark"))
            self.assertTrue(self.window.tokens["dark"])
            self.assertEqual(opened.call_count, 1)
            self.window.apply_appearance(dict(settings, bg_blur=3))
            self.assertEqual(opened.call_count, 2)

    def test_missing_image_has_readable_fallback(self):
        self.window.apply_appearance(dict(self.window.settings, bg_mode="image",
                                           bg_image=str(Path(self.tmp.name) / "missing.png")))
        self.assertTrue(self.window.backdrop.error)
        self.assertTrue(self.window.backdrop.pixmap.isNull())
        self.assertGreater(contrast(self.window.tokens["text"], self.window.tokens["surface"]), 4.5)


if __name__ == "__main__":
    unittest.main()
