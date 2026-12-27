"""Wan 2.1 VACE 1.3B, auto-orientation, V2V restyle strength and the conservative V2V prompt enhancer."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import video_gen as vg  # noqa: E402
from plugins import video as pv  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="aigui-vace-test-"))


def make_clip(path, w, h):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=size={w}x{h}:rate=8:duration=1",
                    "-pix_fmt", "yuv420p", str(path)], check=True, timeout=60)
    return path


class VaceRegistryTests(unittest.TestCase):
    def test_model_entry(self):
        m = vg.MODELS["wan-vace-1.3b"]
        self.assertEqual(m["label"], "Wan 2.1 VACE 1.3B (edit, quality)")
        self.assertIn("v2v", m["modes"])
        self.assertIn("t2v", m["modes"])
        names = {f["name"]: f for f in m["files"]}
        self.assertEqual(set(names), {"wan2.1_vace_1.3B_fp16.safetensors", "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
                                      "wan_2.1_vae.safetensors"})
        self.assertEqual(names["wan2.1_vace_1.3B_fp16.safetensors"]["size"], 4309519800)
        self.assertEqual(names["wan2.1_vace_1.3B_fp16.safetensors"]["dir"], "diffusion_models")
        self.assertTrue(names["wan2.1_vace_1.3B_fp16.safetensors"]["url"].startswith(
            "https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/"))
        wan = {f["name"] for f in vg.MODELS["wan-1.3b"]["files"]}
        self.assertTrue({"umt5_xxl_fp8_e4m3fn_scaled.safetensors", "wan_2.1_vae.safetensors"} <= wan)

    def test_plugin_lists_model(self):
        field = next(f for f in pv.VideoPlugin.settings if f["key"] == "model")
        self.assertIn("wan-vace-1.3b", [c["value"] for c in field["choices"]])

    def test_frame_count(self):
        self.assertEqual(vg.frame_count("wan-vace-1.3b", 5), 81)


class VaceWorkflowTests(unittest.TestCase):
    def test_v2v_structure(self):
        wf = vg.build_workflow("wan-vace-1.3b", "motorcycles on fire", "default", 5, 7, "v2v", "", "src.mp4", 0.45)
        self.assertEqual(wf["1"]["inputs"]["unet_name"], "wan2.1_vace_1.3B_fp16.safetensors")
        self.assertEqual(wf["2"]["inputs"]["type"], "wan")
        self.assertEqual(wf["12"]["inputs"]["vae_name"], "wan_2.1_vae.safetensors")
        self.assertEqual(wf["8"]["inputs"]["shift"], 8.0)
        v = wf["5"]
        self.assertEqual(v["class_type"], "WanVaceToVideo")
        self.assertEqual(v["inputs"]["control_video"], ["22", 0])
        self.assertEqual(v["inputs"]["length"], 81)
        self.assertEqual(v["inputs"]["batch_size"], 1)
        self.assertEqual(v["inputs"]["strength"], 1.0)
        self.assertEqual((v["inputs"]["width"], v["inputs"]["height"]), (832, 480))
        self.assertEqual(wf["20"]["class_type"], "LoadVideo")
        self.assertEqual(wf["21"]["class_type"], "GetVideoComponents")
        ks = wf["10"]["inputs"]
        self.assertEqual((ks["denoise"], ks["cfg"], ks["sampler_name"], ks["scheduler"], ks["steps"]),
                         (1.0, 6.0, "uni_pc", "simple", 20))
        self.assertEqual(ks["positive"], ["5", 0])
        self.assertEqual(ks["negative"], ["5", 1])
        self.assertEqual(ks["latent_image"], ["5", 2])
        self.assertEqual(wf["13"]["class_type"], "TrimVideoLatent")
        self.assertEqual(wf["13"]["inputs"], {"samples": ["10", 0], "trim_amount": ["5", 3]})
        self.assertEqual(wf["11"]["inputs"]["samples"], ["13", 0])
        self.assertEqual(wf["91"]["class_type"], "SaveVideo")
        self.assertEqual(wf["90"]["inputs"]["fps"], 16.0)

    def test_t2v_without_control_video(self):
        wf = vg.build_workflow("wan-vace-1.3b", "a cat", "default", 3, 1, "t2v")
        self.assertNotIn("control_video", wf["5"]["inputs"])
        self.assertNotIn("20", wf)
        self.assertEqual(wf["5"]["inputs"]["strength"], 1.0)
        self.assertEqual(wf["10"]["inputs"]["denoise"], 1.0)
        self.assertEqual(wf["91"]["class_type"], "SaveVideo")

    def test_v2v_without_video_falls_back(self):
        wf = vg.build_workflow("wan-vace-1.3b", "a cat", "default", 3, 1, "v2v", "", "")
        self.assertNotIn("control_video", wf["5"]["inputs"])

    def test_strength_mapping(self):
        self.assertEqual(vg.vace_control_strength(0.25), 1.0)
        self.assertEqual(vg.vace_control_strength(0.45), 1.0)
        self.assertEqual(vg.vace_control_strength(0.55), 1.0)
        self.assertAlmostEqual(vg.vace_control_strength(0.8), 0.75)
        self.assertAlmostEqual(vg.vace_control_strength(0.9), 0.7)
        wf = vg.build_workflow("wan-vace-1.3b", "x", "default", 3, 1, "v2v", "", "src.mp4", 0.8)
        self.assertAlmostEqual(wf["5"]["inputs"]["strength"], 0.75)
        self.assertEqual(wf["10"]["inputs"]["denoise"], 1.0)

    def test_output_picker_prefers_save_node(self):
        outputs = {"20": {"images": [{"filename": "src.mp4", "type": "input"}]},
                   "91": {"images": [{"filename": "vace_00001_.mp4", "type": "output"}]}}
        self.assertEqual(vg._first_video(outputs)["filename"], "vace_00001_.mp4")


class OrientationTests(unittest.TestCase):
    def test_target_size(self):
        self.assertEqual(vg.target_size("ltx-2b", 1080, 1920), (512, 768))
        self.assertEqual(vg.target_size("ltx-2b", 1920, 1080), (768, 512))
        self.assertEqual(vg.target_size("ltx-2b"), (768, 512))
        for m in ("wan-1.3b", "wan-vace-1.3b"):
            self.assertEqual(vg.target_size(m, 1080, 1920), (480, 832))
            self.assertEqual(vg.target_size(m, 1920, 1080), (832, 480))
            self.assertEqual(vg.target_size(m, 720, 720), (832, 480))

    def test_portrait_workflows(self):
        w, h = vg.target_size("ltx-2b", 1080, 1920)
        wf = vg.build_workflow("ltx-2b", "x", "default", 3, 1, "v2v", "", "s.mp4", 0.45, width=w, height=h)
        self.assertEqual((wf["22"]["inputs"]["width"], wf["22"]["inputs"]["height"]), (512, 768))
        wf = vg.build_workflow("ltx-2b", "x", "default", 3, 1, "i2v", "s.png", "", 0.45, width=w, height=h)
        self.assertEqual((wf["5"]["inputs"]["width"], wf["5"]["inputs"]["height"]), (512, 768))
        for m in ("wan-1.3b", "wan-vace-1.3b"):
            w, h = vg.target_size(m, 1080, 1920)
            wf = vg.build_workflow(m, "x", "default", 3, 1, "v2v", "", "s.mp4", 0.45, width=w, height=h)
            self.assertEqual((wf["22"]["inputs"]["width"], wf["22"]["inputs"]["height"]), (480, 832))
        wf = vg.build_workflow("wan-vace-1.3b", "x", "default", 3, 1, "t2v", width=480, height=832)
        self.assertEqual((wf["5"]["inputs"]["width"], wf["5"]["inputs"]["height"]), (480, 832))

    def test_source_size_probe(self):
        p = make_clip(TMP / "portrait.mp4", 180, 320)
        self.assertEqual(vg.source_size(p), (180, 320))
        l = make_clip(TMP / "land.mp4", 320, 180)
        self.assertEqual(vg.source_size(l), (320, 180))
        self.assertEqual(vg.source_size(TMP / "missing.mp4"), (0, 0))

    def test_generate_one_orients_from_source(self):
        p = make_clip(TMP / "portrait2.mp4", 180, 320)
        seen = {}

        def fake_submit(method, url, payload=None, timeout=None):
            seen["wf"] = payload["prompt"]
            raise vg.ig.ComfyError("stop here")
        with mock.patch.object(vg.ig, "_http_json", side_effect=fake_submit), \
                mock.patch.object(vg, "prepare_source_video", return_value="src.mp4"):
            for m in ("ltx-2b", "wan-1.3b", "wan-vace-1.3b"):
                with self.assertRaises(vg.VideoError):
                    vg._generate_one("x", TMP / "o.mp4", m, "default", 2, "v2v", "", str(p), 0.45,
                                     1, "http://x", None, None)
                wf = seen["wf"]
                exp = (512, 768) if m == "ltx-2b" else (480, 832)
                self.assertEqual((wf["22"]["inputs"]["width"], wf["22"]["inputs"]["height"]), exp, m)


class StrengthSettingTests(unittest.TestCase):
    def test_setting(self):
        f = next(f for f in pv.VideoPlugin.settings if f["key"] == "strength")
        self.assertEqual(f["label"], "Video restyle strength")
        self.assertEqual(f["default"], "0.45")
        vals = [float(c["value"]) for c in f["choices"]]
        self.assertEqual(min(vals), 0.25)
        self.assertGreaterEqual(max(vals), 0.8)
        self.assertIn(0.8, vals)  # previously saved "0.8" stays a valid choice
        self.assertIn("original", f["help"])

    def test_ltx_v2v_compression_and_denoise(self):
        wf = vg.build_workflow("ltx-2b", "x", "default", 3, 1, "v2v", "", "s.mp4", 0.45)
        self.assertEqual(wf["23"]["inputs"]["img_compression"], 15)
        self.assertEqual(wf["13"]["inputs"]["denoise"], 0.45)
        wf = vg.build_workflow("ltx-2b", "x", "default", 3, 1, "i2v", "s.png", "")
        self.assertEqual(wf["21"]["inputs"]["img_compression"], 35)

    def test_wan_v2v_strength(self):
        wf = vg.build_workflow("wan-1.3b", "x", "default", 3, 1, "v2v", "", "s.mp4", 0.55)
        self.assertEqual(wf["10"]["inputs"]["denoise"], 0.55)


class V2VEnhancerTests(unittest.TestCase):
    def capture(self, mode):
        seen = []

        def fake(messages, *a, **k):
            seen.append(messages)
            return "Motorcycles in the street catch fire, with flames and smoke, while the street stays the same."
        with mock.patch.object(vg.pe, "chat_text", side_effect=fake):
            vg.enhance_prompt("remake video and make motorcycles burning in it", "default", "m", mode=mode)
        return seen[0][0]["content"]

    def test_v2v_rules(self):
        sysmsg = self.capture("v2v")
        for phrase in ("Preserve the original video's composition, background", "camera angle, camera motion",
                       "Describe ONLY the modification", "rapid or shaky camera", "unless the user explicitly asked"):
            self.assertIn(phrase, sysmsg)

    def test_t2v_unchanged(self):
        self.assertNotIn("VIDEO-TO-VIDEO EDIT", self.capture("t2v"))


if __name__ == "__main__":
    unittest.main()
