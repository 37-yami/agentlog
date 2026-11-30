"""Wallpaper rendering regressions; no display server is required."""
import os
import tempfile
import unittest
from unittest.mock import patch

from agentlog.gui import theme


@unittest.skipUnless(theme.HAS_PIL, "Pillow is optional")
class TestWallpaper(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="agentlog-wallpaper-")
        self.addCleanup(self.tmp.cleanup)

    def image(self, image, name="wallpaper.png", **options):
        path = os.path.join(self.tmp.name, name)
        image.save(path, **options)
        return theme.Wallpaper(path, "image")

    def test_cover_crops_center_without_stretching(self):
        source = theme.Image.new("RGB", (300, 100), "red")
        theme.ImageDraw.Draw(source).rectangle((100, 0, 199, 99), fill="blue")
        rendered = self.image(source).render(100, 100, dim=0)
        self.assertEqual(rendered.size, (100, 100))
        self.assertEqual(rendered.getpixel((50, 50)), (0, 0, 255))
        self.assertEqual(rendered.getpixel((10, 50)), (0, 0, 255))

    def test_contain_keeps_entire_image_and_letterboxes(self):
        wp = self.image(theme.Image.new("RGB", (300, 100), "red"))
        rendered = wp.render(300, 300, dim=0, fit="contain")
        self.assertEqual(rendered.getpixel((150, 150)), (255, 0, 0))
        self.assertEqual(rendered.getpixel((150, 10)), (16, 24, 32))

    def test_transparent_png_is_composited_on_theme_background(self):
        wp = self.image(theme.Image.new("RGBA", (20, 20), (255, 255, 255, 0)))
        self.assertEqual(wp.render(20, 20, dim=0).getpixel((10, 10)), (16, 24, 32))

    def test_exif_orientation_is_respected(self):
        source = theme.Image.new("RGB", (60, 20), "red")
        exif = source.getexif()
        exif[274] = 6
        wp = self.image(source, "rotated.jpg", exif=exif)
        self.assertEqual(wp._base().size, (20, 60))

    def test_invalid_image_falls_back_and_reports_error(self):
        wp = theme.Wallpaper(os.path.join(self.tmp.name, "missing.png"), "image")
        self.assertEqual(wp.render(160, 100).size, (160, 100))
        self.assertTrue(wp.error)
        self.assertIsNone(wp.fusion_colors())
        self.assertEqual(wp.render(320, 200).size, (320, 200))

    def test_broken_image_falls_back(self):
        path = os.path.join(self.tmp.name, "broken.png")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("not a picture")
        wp = theme.Wallpaper(path)
        self.assertIsNotNone(wp.render(160, 100))
        self.assertTrue(wp.error)

    def test_solid_and_missing_pillow_are_supported(self):
        self.assertIsNone(theme.Wallpaper(mode="solid").render(100, 100))
        with patch.object(theme, "HAS_PIL", False):
            self.assertIsNone(theme.Wallpaper().render(100, 100))

    def test_dim_is_clamped_and_full_dim_matches_background(self):
        wp = self.image(theme.Image.new("RGB", (20, 20), "white"))
        self.assertEqual(wp.render(20, 20, dim=9).getpixel((0, 0)), (16, 24, 32))
        self.assertEqual(wp.render(20, 20, dim=-1).getpixel((0, 0)), (255, 255, 255))

    def test_light_wallpaper_surfaces_stay_readable(self):
        wp = self.image(theme.Image.new("RGB", (20, 20), "white"))
        for surface in wp.fusion_colors(opacity=.72):
            self.assertLess(theme.luminance(surface), .45)

    def test_photo_cache_includes_fit_mode(self):
        wp = self.image(theme.Image.new("RGB", (200, 100), "red"))
        with patch.object(theme.ImageTk, "PhotoImage", side_effect=lambda img: object()) as photo:
            first = wp.photo(100, 100, fit="cover")
            self.assertIs(wp.photo(100, 100, fit="cover"), first)
            self.assertIsNot(wp.photo(100, 100, fit="contain"), first)
            self.assertEqual(photo.call_count, 2)


if __name__ == "__main__":
    unittest.main()
