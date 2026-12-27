"""ComfyUI 0.46 lists loader nodes (LoadVideo, ...) in history outputs with type "input".

The result pickers must return the file written by the save node, never the uploaded source.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import image_gen as ig  # noqa: E402
import music_gen as mg  # noqa: E402
import video_gen as vg  # noqa: E402


def video_outputs():
    # Real shape from ComfyUI 0.46.0 /history for a Wan video-to-video job: node 20 first.
    return {
        "20": {"images": [{"filename": "aigui_src_9053b070.mp4", "subfolder": "", "type": "input"}],
                "animated": [True]},
        "91": {"images": [{"filename": "wan_00004_.mp4", "subfolder": "aigui_video", "type": "output"}],
                "animated": [True]},
    }


class VideoPickerTests(unittest.TestCase):
    def test_v2v_picks_save_video_not_load_video(self):
        outs = video_outputs()
        self.assertEqual(list(outs)[0], "20")
        meta = vg._first_video(outs)
        self.assertEqual(meta["filename"], "wan_00004_.mp4")
        self.assertEqual(meta["type"], "output")
        self.assertEqual(meta["subfolder"], "aigui_video")

    def test_input_and_temp_only_returns_none(self):
        outs = {"20": {"images": [{"filename": "src.mp4", "subfolder": "", "type": "input"}]},
                "30": {"images": [{"filename": "preview.mp4", "subfolder": "", "type": "temp"}]}}
        self.assertIsNone(vg._first_video(outs))

    def test_preferred_save_node_wins_over_other_outputs(self):
        outs = {"50": {"images": [{"filename": "other.mp4", "subfolder": "", "type": "output"}]},
                "91": {"images": [{"filename": "wan_00005_.mp4", "subfolder": "aigui_video", "type": "output"}]}}
        self.assertEqual(vg._first_video(outs)["filename"], "wan_00005_.mp4")

    def test_missing_type_counts_as_output(self):
        outs = {"91": {"images": [{"filename": "ltx_00001_.mp4", "subfolder": "aigui_video"}]}}
        self.assertEqual(vg._first_video(outs)["filename"], "ltx_00001_.mp4")

    def test_t2v_single_output(self):
        outs = {"91": {"images": [{"filename": "ltx_00002_.mp4", "subfolder": "aigui_video", "type": "output"}]}}
        self.assertEqual(vg._first_video(outs)["filename"], "ltx_00002_.mp4")


class ImagePickerTests(unittest.TestCase):
    def test_skips_loader_input_before_save_image(self):
        outs = {"20": {"images": [{"filename": "source.png", "subfolder": "", "type": "input"}]},
                "9": {"images": [{"filename": "aigui_00010_.png", "subfolder": "", "type": "output"}]}}
        self.assertEqual(ig._first_image(outs)["filename"], "aigui_00010_.png")

    def test_sdxl_save_node_7(self):
        outs = {"1": {"images": [{"filename": "source.png", "subfolder": "", "type": "input"}]},
                "7": {"images": [{"filename": "aigui_00011_.png", "subfolder": "", "type": "output"}]}}
        self.assertEqual(ig._first_image(outs)["filename"], "aigui_00011_.png")

    def test_temp_preview_skipped(self):
        outs = {"8": {"images": [{"filename": "prev.png", "subfolder": "", "type": "temp"}]}}
        self.assertIsNone(ig._first_image(outs))


class AudioPickerTests(unittest.TestCase):
    def test_skips_load_audio_input_before_save_audio(self):
        outs = {"7": {"audio": [{"filename": "aigui_music_src.wav", "subfolder": "", "type": "input"}]},
                "11": {"audio": [{"filename": "ace15_00006.mp3", "subfolder": "aigui_music", "type": "output"}]}}
        self.assertEqual(mg._first_audio(outs)["filename"], "ace15_00006.mp3")

    def test_input_only_returns_none(self):
        outs = {"7": {"audio": [{"filename": "src.wav", "subfolder": "", "type": "input"}]}}
        self.assertIsNone(mg._first_audio(outs))


class WanWiringTests(unittest.TestCase):
    def test_t2v_empty_latent_and_plain_conditioning(self):
        wf = vg.wan_workflow("a fox in snow", "default", 1, 3, mode="t2v")
        self.assertEqual(wf["5"]["class_type"], "EmptyHunyuanLatentVideo")
        self.assertNotIn("WanImageToVideo", vg.workflow_classes(wf))
        ks = wf["10"]["inputs"]
        self.assertEqual(ks["latent_image"], ["5", 0])
        self.assertEqual(ks["positive"], ["3", 0])
        self.assertEqual(ks["negative"], ["4", 0])
        self.assertEqual(ks["denoise"], 1.0)
        self.assertEqual(wf["8"]["inputs"]["shift"], 8.0)
        self.assertEqual(ks["sampler_name"], "uni_pc")
        self.assertEqual(ks["scheduler"], "simple")

    def test_v2v_encoded_latent_and_plain_conditioning(self):
        wf = vg.wan_workflow("make it explode", "default", 5, 3, mode="v2v", video_name="src.mp4", denoise=0.8)
        self.assertNotIn("WanImageToVideo", vg.workflow_classes(wf))
        self.assertEqual(wf["6"]["class_type"], "VAEEncode")
        ks = wf["10"]["inputs"]
        self.assertEqual(ks["latent_image"], ["6", 0])
        self.assertEqual(ks["positive"], ["3", 0])
        self.assertEqual(ks["negative"], ["4", 0])
        self.assertEqual(ks["denoise"], 0.8)
        self.assertEqual(wf["91"]["class_type"], "SaveVideo")


if __name__ == "__main__":
    unittest.main()
