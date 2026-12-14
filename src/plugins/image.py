"""Image: local image generation through ComfyUI (FLUX.1 schnell and friends)."""
from __future__ import annotations

import re

import image_gen as ig

from . import Plugin


class ImagePlugin(Plugin):
    id = "image"
    name = "Image"
    description = "Generate pictures locally with ComfyUI. Type /image <prompt> in chat, or ask the model to draw something."
    icon = "skill-image.svg"
    panel = "image"
    hint = re.compile(r"\b(draw|paint|illustrat|generate an? (image|picture|photo)|image of|picture of)\b|нарису|сгенерируй (картин|изображ)|картинк", re.I)
    settings = (
        {"key": "model", "label": "Model", "type": "choice", "default": "flux-schnell",
         "choices": [{"value": k, "label": v["label"]} for k, v in ig.MODELS.items()]},
        {"key": "size", "label": "Size", "type": "choice", "default": "1024",
         "choices": [{"value": s, "label": s} for s in ig.SIZE_PRESETS]},
        {"key": "steps", "label": "Steps", "type": "int", "default": 4, "min": 1, "max": 60},
        {"key": "refine", "label": "Refine prompt", "type": "bool", "default": False,
         "help": "Let the chat model expand the prompt before generating"},
    )
    tools = ({"type": "function", "function": {
        "name": "generate_image",
        "description": "Generate a picture from a text prompt with the local image model. The image appears in the chat after this reply.",
        "parameters": {"type": "object", "properties": {
            "prompt": {"type": "string", "description": "Detailed English description of the picture"}}, "required": ["prompt"]}}},)
    gui_tools = ("generate_image",)

    # The generation settings stay the app's own properties, so existing behaviour is unchanged.
    def get(self, key):
        h = self.host
        return {"model": h._image_model, "size": h._image_size, "steps": int(h._image_steps),
                "refine": bool(h._image_refine)}.get(key)

    def set(self, key, value):
        h = self.host
        if key == "model" and value in ig.MODELS:
            h.imageModel = value
        elif key == "size" and str(value) in ig.SIZE_PRESETS:
            h.imageSize = str(value)
        elif key == "steps":
            h.imageSteps = int(value)
        elif key == "refine":
            h.imageRefine = bool(value)
        else:
            return False
        return True

    def status(self):
        if self.host._comfy_online:
            return True, "ComfyUI online"
        return False, "ComfyUI offline"

    def summary(self, name, args):
        p = str(args.get("prompt", "")).strip().replace("\n", " ")
        return "image: " + (p[:48] + "…" if len(p) > 48 else p)

    def run_tool(self, name, args):
        return self.host.queue_image_from_tool(str(args.get("prompt", "")))
