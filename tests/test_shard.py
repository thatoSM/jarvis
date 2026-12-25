import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shard  # noqa: E402


class Shard(unittest.TestCase):
    def test_every_test_file_is_in_exactly_one_part(self):
        files = shard.all_files()
        for parts in (1, 5, 8):
            self.assertEqual(sorted(sum(shard.split(files, parts), [])), files)


if __name__ == "__main__":
    unittest.main()
