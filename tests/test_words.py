import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import words


class SendWord(unittest.TestCase):
    def test_sends(self):
        for said, left in [
            ("Run the tests again. Done.", "Run the tests again."),
            ("Run the tests again, done", "Run the tests again"),
            ("Can you check it? Done!", "Can you check it?"),
            ("First line.\nDone.", "First line."),
            ("Done.", ""),
        ]:
            self.assertEqual(words.split_send(said, "done"), (left, True), said)

    def test_stays_text(self):
        for said in ["Tell me when you're done.", "Is it done?", "Are we finished? Done?", "Done with that one.",
                     "It is well done.", "Done. Now the next one.", ""]:
            self.assertEqual(words.split_send(said, "done"), (said, False), said)

    def test_off(self):
        self.assertEqual(words.split_send("Done.", ""), ("Done.", False))


class Lists(unittest.TestCase):
    def file(self, text):
        f = tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8")
        self.addCleanup(os.unlink, f.name)
        with f:
            f.write(text)
        return f.name

    def test_fixes(self):
        path = self.file("\ufeff# a comment\nget hub => GitHub\ncue => queue\nback slash => \\1\nbroken line\n")
        self.assertEqual(words.apply_fixes("Push it to Get Hub, then cue it. A rescue.", path),
                         "Push it to GitHub, then queue it. A rescue.")
        self.assertEqual(words.apply_fixes("back slash", path), "\\1")

    def test_prompt(self):
        self.assertEqual(words.prompt(self.file("# names\nKubernetes\n\n  Postgres \n")), "Kubernetes, Postgres.")
        self.assertEqual(words.prompt(self.file("# nothing yet\n")), "")
        self.assertEqual(words.prompt("does/not/exist"), "")

    def test_junk(self):
        for text in ["", ".", "[BLANK_AUDIO]", "(music)", "*sighs*", "…"]:
            self.assertTrue(words.is_junk(text), text)
        for text in ["Okay.", "Call f(x).", "[1] is the first", "7"]:
            self.assertFalse(words.is_junk(text), text)


if __name__ == "__main__":
    unittest.main()
