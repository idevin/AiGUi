import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import video_long as vl  # noqa: E402


class DurationParsing(unittest.TestCase):
    def test_russian_and_english(self):
        cases = {
            "сделай фрактальные анимации из картинки длительностью 5 минут. Придумай сценарий": 300.0,
            "ролик продолжительностью около 5 минут": 300.0,
            "2 мин 30 сек": 150.0,
            "2 минуты 30 секунд": 150.0,
            "90 seconds": 90.0,
            "1.5 min": 90.0,
            "1,5 минуты": 90.0,
            "полторы минуты": 90.0,
            "5-minute video": 300.0,
            "a minute": 60.0,
            "полминуты": 30.0,
            "видео длительностью 1:30": 90.0,
            "сделай видео 10 секунд про кота": 10.0,
            "generate a 15s video of rain": 15.0,
            "30 sec video": 30.0,
        }
        for text, want in cases.items():
            self.assertEqual(vl.parse_requested_duration(text), want, text)

    def test_none_or_conflicting(self):
        self.assertEqual(vl.parse_requested_duration("video of a cat"), 0.0)
        self.assertEqual(vl.parse_requested_duration("3 cats running"), 0.0)
        self.assertEqual(vl.parse_requested_duration("video 5 s and 10 s"), 0.0)

    def test_request_overrides_setting_and_caps(self):
        self.assertEqual(vl.resolve_duration("видео 5 минут", "3"), (300.0, ""))
        self.assertEqual(vl.resolve_duration("видео про кота", "15"), (15.0, ""))
        self.assertEqual(vl.resolve_duration("видео про кота", "auto"), (3.0, ""))
        secs, note = vl.resolve_duration("видео на 12 минут", "3")
        self.assertEqual(secs, 600.0)
        self.assertIn("limited to 10 min", note)
        self.assertEqual(vl.resolve_duration("обрежь видео до 5 секунд", "3", is_edit=True)[0], 3.0)


class ScenePlanning(unittest.TestCase):
    def test_scenes_cover_target_with_crossfades(self):
        for target in (31, 45, 60, 90, 150, 300, 600):
            lens = vl.plan_scenes(target)
            self.assertGreaterEqual(len(lens), 2)
            self.assertAlmostEqual(vl.xfade_length(lens), target, places=2, msg=str(target))
            for L in lens:
                self.assertLessEqual(L, vl.SCENE_SECONDS + 0.5)
                passes = vl.scene_passes(L)
                self.assertGreaterEqual(sum(passes), L - 1e-6)
                self.assertTrue(all(p <= vl.PASS_SECONDS for p in passes))

    def test_five_minutes_scene_count(self):
        self.assertEqual(len(vl.plan_scenes(300)), 31)
        self.assertEqual(len(vl.plan_scenes(60)), 7)

    def test_scenario_helpers(self):
        scenes = vl.parse_scenario_json('noise {"scenes": [{"title": "A", "prompt": "Crystals glow softly"}, "Light flows around the crystals"]} end')
        self.assertEqual(len(scenes), 2)
        self.assertEqual(len(vl.fit_scene_count(scenes, 5)), 5)
        self.assertEqual(len(vl.fit_scene_count(scenes * 4, 3)), 3)
        self.assertEqual(len(vl.fallback_scenario("glowing crystals", 4)), 4)
        self.assertIn("Scene 2", vl.scenario_text(scenes))


if __name__ == "__main__":
    unittest.main()
