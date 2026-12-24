import unittest

import fission


class FissionCanvasTests(unittest.TestCase):
    def test_portrait_uses_short_side_as_width(self):
        self.assertEqual(fission.canvas_size(1080, "9:16"), (1080, 1920))
        self.assertEqual(fission.canvas_size(720, "9:16"), (720, 1280))

    def test_landscape_uses_short_side_as_height(self):
        self.assertEqual(fission.canvas_size(1080, "16:9"), (1920, 1080))
        self.assertEqual(fission.canvas_size(720, "16:9"), (1280, 720))

    def test_rejects_unknown_ratio_and_size(self):
        with self.assertRaises(ValueError):
            fission.canvas_size(1080, "1:1")
        with self.assertRaises(ValueError):
            fission.canvas_size(1440, "9:16")


if __name__ == "__main__":
    unittest.main()
