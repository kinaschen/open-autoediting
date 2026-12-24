import argparse
import tempfile
import unittest
from pathlib import Path

from pipeline_config import merge_args_with_config


class ConfigTests(unittest.TestCase):
    def load(self, name, text, **overrides):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            path.write_text(text, encoding="utf-8")
            return merge_args_with_config(argparse.Namespace(config=path, **overrides))

    def test_override_preserves_explicit_false_and_zero(self):
        args = self.load("test.yaml", "strategy1_enabled: yes\nseed: 5\nmin-scene-len: 3.5",
                         strategy1_enabled=False, seed=0, min_scene_len=None)
        self.assertFalse(args.strategy1_enabled)
        self.assertEqual(args.seed, 0)
        self.assertEqual(args.min_scene_len, 3.5)
        self.assertEqual(args.encoder, "auto")

    def test_json_paths_and_invalid_settings(self):
        args = self.load("test.json", '{"output_root": "中文目录"}')
        self.assertEqual(args.output_root, Path("中文目录"))
        for text in ["unknown: 1", "quality: unknown", "strategy1_enabled: invalid"]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.load("test.yaml", text)
