"""Shared test setup.

Keep every test run away from the user's live ComfyUI on 127.0.0.1:8188: a test that calls
Backend.stop() would otherwise send POST /interrupt and kill a real render. Tests that need a
ComfyUI must start their own mock HTTP server and pass its URL explicitly.
Set AIGUI_TEST_LIVE_COMFY=1 to opt in to the live server (e.g. the node-availability check).
"""
import os

if os.environ.get("AIGUI_TEST_LIVE_COMFY") != "1":
    os.environ["OLLAMA_KDE_COMFY_URL"] = "http://127.0.0.1:1"
