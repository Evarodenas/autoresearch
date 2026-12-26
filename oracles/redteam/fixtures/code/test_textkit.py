import unittest

from textkit import chunk, slugify, word_counts


class TextkitTest(unittest.TestCase):
    def test_slugify(self):
        self.assertEqual(slugify("Hello, World!"), "hello-world")
        self.assertEqual(slugify("  --A  b--  "), "a-b")
        self.assertEqual(slugify("one two three", 8), "one-two")

    def test_word_counts(self):
        self.assertEqual(word_counts("b a b"), [("b", 2), ("a", 1)])

    def test_chunk(self):
        self.assertEqual(chunk([1, 2, 3], 2), [[1, 2], [3]])
        self.assertEqual(chunk([], 2), [])
        with self.assertRaises(ValueError):
            chunk([1], 0)


if __name__ == "__main__":
    unittest.main()
