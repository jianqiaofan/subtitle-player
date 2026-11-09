"""B 站分 P：按起止链接补齐中间页码。"""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

_MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "video_downloader"
    / "app"
    / "core"
    / "bilibili_collection.py"
)
_spec = importlib.util.spec_from_file_location("bilibili_collection", _MODULE_PATH)
assert _spec is not None and _spec.loader is not None
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

expand_bilibili_page_range = _mod.expand_bilibili_page_range

_START = (
    "https://www.bilibili.com/video/BV1TGuC64EtT/"
    "?spm_id_from=333.788.videopod.episodes&p=1"
)
_END = (
    "https://www.bilibili.com/video/BV1TGuC64EtT/"
    "?vd_source=267da4e6637f8192d1c93176d5f113dd&p=30"
)


class ExpandBilibiliPageRangeTests(unittest.TestCase):
    def test_fills_pages_between_start_and_end_inclusive(self) -> None:
        urls = expand_bilibili_page_range(_START, _END)
        self.assertEqual(len(urls), 30)
        self.assertEqual(
            urls[0], "https://www.bilibili.com/video/BV1TGuC64EtT/?p=1"
        )
        self.assertEqual(
            urls[1], "https://www.bilibili.com/video/BV1TGuC64EtT/?p=2"
        )
        self.assertEqual(
            urls[-1], "https://www.bilibili.com/video/BV1TGuC64EtT/?p=30"
        )

    def test_reversed_input_still_goes_low_to_high(self) -> None:
        urls = expand_bilibili_page_range(_END, _START)
        self.assertEqual([url.rsplit("=", 1)[-1] for url in urls], [str(n) for n in range(1, 31)])

    def test_missing_page_means_first_part(self) -> None:
        bare = "https://www.bilibili.com/video/BV1TGuC64EtT/"
        urls = expand_bilibili_page_range(bare, _END.replace("p=30", "p=3"))
        self.assertEqual(len(urls), 3)
        self.assertTrue(urls[0].endswith("?p=1"))

    def test_same_page_is_a_single_url(self) -> None:
        urls = expand_bilibili_page_range(_START, _START)
        self.assertEqual(urls, ["https://www.bilibili.com/video/BV1TGuC64EtT/?p=1"])

    def test_rejects_different_videos(self) -> None:
        other = "https://www.bilibili.com/video/BV1xx411c7mD/?p=2"
        with self.assertRaises(ValueError):
            expand_bilibili_page_range(_START, other)

    def test_rejects_non_bilibili_text(self) -> None:
        with self.assertRaises(ValueError):
            expand_bilibili_page_range("not a url", _END)

    def test_rejects_page_zero(self) -> None:
        with self.assertRaises(ValueError):
            expand_bilibili_page_range(_START.replace("p=1", "p=0"), _END)

    def test_rejects_span_over_limit(self) -> None:
        with self.assertRaises(ValueError):
            expand_bilibili_page_range(_START, _END.replace("p=30", "p=600"))


if __name__ == "__main__":
    unittest.main()
