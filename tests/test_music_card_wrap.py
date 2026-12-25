"""MusicCard: long multi-line prompts used as the title must wrap inside the card."""
import re
import unittest
from pathlib import Path

QML = Path(__file__).resolve().parent.parent / "src" / "qml" / "MusicCard.qml"


def block(src, marker):
    """Return the {...} body of the QML item that contains marker."""
    at = src.index(marker)
    # find the opening brace of the enclosing item
    depth = 0
    i = at
    while i > 0:
        i -= 1
        if src[i] == "}":
            depth += 1
        elif src[i] == "{":
            if depth == 0:
                break
            depth -= 1
    depth = 0
    for j in range(i, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[i:j + 1]
    raise AssertionError("unbalanced braces")


class MusicCardWrapTests(unittest.TestCase):
    def setUp(self):
        self.src = QML.read_text(encoding="utf-8")

    def test_title_wraps(self):
        title = block(self.src, 'objectName: "musicCardTitle"')
        self.assertIn("wrapMode: Text.Wrap", title)
        self.assertIn("Layout.fillWidth: true", title)
        self.assertIn("Layout.minimumWidth: 0", title)
        self.assertNotIn("elide:", title)

    def test_text_labels_can_shrink(self):
        for marker in ('objectName: "musicCardStatus"', 'objectName: "musicEnhancedPrompt"'):
            with self.subTest(marker):
                self.assertIn("Layout.minimumWidth: 0", block(self.src, marker))

    def test_card_clips(self):
        self.assertRegex(self.src, r"radius: Kirigami\.Units\.largeSpacing\n\s*clip: true")


if __name__ == "__main__":
    unittest.main()
