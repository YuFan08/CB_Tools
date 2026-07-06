import unittest

from cb_tools.network.extractor import parse_ajax_response


class ParseAjaxResponseTest(unittest.TestCase):
    def test_keeps_original_master_url(self) -> None:
        stream = parse_ajax_response(
            "some_model",
            {
                "room_status": "public",
                "url": "https://example.test/live/playlist.m3u8",
                "cmaf_edge": True,
            },
        )

        if stream is None or str(stream.stream_url) != "https://example.test/live/playlist.m3u8":
            raise AssertionError


if __name__ == "__main__":
    unittest.main()
