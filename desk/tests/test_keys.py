"""What the desk takes for a key and refuses.

The keys here are made up, and put together from parts so that the check for
secrets (docs/secrets.md) does not find them in this file.

  python3 -I -m unittest discover -s desk/tests
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import desk  # noqa: E402

MIXED = "aB3dE5gH7jK9mN1pQ3sT5vW7yZ2bC4eF6hJ8kL0n"


class Keys(unittest.TestCase):

    def test_known_kinds_are_refused(self):
        for start, rest in (("fud_", "0a1b2c3d" * 8), ("fui_", "0a1b2c3d" * 8), ("fuk_", "0a1b2c3d" * 8),
                            ("sk-", "ant-" + MIXED), ("sk-", "or-v1-" + "0a1b2c3d" * 8),
                            ("ghp_", MIXED[:36]), ("github_pat_", MIXED), ("glpat-", MIXED[:20]),
                            ("xoxb-", "123456789012-" + MIXED[:24]), ("hf_", MIXED[:34]), ("npm_", MIXED[:36]),
                            ("AKIA", "ABCDEFGHIJKLMNOP"), ("AIza", MIXED[:35]),
                            ("2", MIXED[:26] + "_" + MIXED[:21]),
                            ("-----BEGIN ", "PRIVATE KEY-----"), ("-----BEGIN ", "OPENSSH PRIVATE KEY-----")):
            for text in (start + rest, f"The log says: token={start}{rest}.", f"line\n{start}{rest}\nline"):
                with self.subTest(start=start, text=text[:12]), self.assertRaises(desk.Refused):
                    desk.no_key(text)

    def test_a_text_file_is_read_too(self):
        with self.assertRaises(desk.Refused):
            desk.checked([("run.log", ("NGROK=2" + MIXED[:26] + "_" + MIXED[:21]).encode())])

    def test_plain_words_pass(self):
        for text in ("The task-force-of-the-town-is-here", "npm_config_cache_directory_of_the_project",
                     "hf_hub_download_from_the_model_page", "commit " + "0a1b2c3d" * 5, "sha256 " + "0a1b2c3d" * 8,
                     "-----BEGIN CERTIFICATE-----", "https://github.com/freeunitorg/freeunit/pull/1234",
                     "0193f2a4-7b1c-7d3e-9f5a-1b2c3d4e5f60", "The key fud_ goes into the header"):
            with self.subTest(text=text):
                self.assertEqual(desk.no_key(text), text)


if __name__ == "__main__":
    unittest.main()
