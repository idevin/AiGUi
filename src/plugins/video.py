"""Video: local video generation (text / image / video to video) and ffmpeg editing through ComfyUI."""
from __future__ import annotations

import re

import video_gen as vg
import skill_context as sctx

from . import Plugin

_VIDEO_WORD = (r"(?:videos?|clips?|movies?|animations?|reels?|footage|timelapses?|time-lapses?|cutscenes?|intros?|outros?|"
              r"promos?|teasers?|trailers?|shorts?|gifs?|loops?|видео\w{0,3}|ролик\w*|клип\w*|анимаци\w*|мультик\w*|"
              r"мультфильм\w*|фильм\w*|футаж\w*|шортс\w*|рилс\w*|таймлапс\w*|интро|аутро|промо|тизер\w*|трейлер\w*|"
              r"заставк\w*|гифк?\w*)")
# "видео" must not swallow "видеокарту", "видеоредактор", "видеосвязь".
_VIDEO_NOUN = (r"(?:videos?|clips?|movies?|animations?|reels?|footage|timelapses?|time-lapses?|cutscenes?|intros?|outros?|"
               r"promos?|teasers?|trailers?|shorts?|gifs?|видео(?:ролик\w*|клип\w*|ряд)?|ролик\w*|клип\w*|анимаци\w*|"
               r"мультик\w*|мультфильм\w*|фильм\w*|футаж\w*|шортс\w*|рилс\w*|таймлапс\w*|интро|аутро|промо|тизер\w*|"
               r"трейлер\w*|заставк\w*|гифк?\w*)")
_MAKE = (r"(?:generate|make|create|render|produce|animate|shoot|film|build|draw|compose|design|"
         r"сгенерируй\w*|сгенери|сгенерить|сгенерь|сгенерировать|сделай\w*|сделать|создай\w*|создать|нарисуй\w*|"
         r"сними|снять|анимируй\w*|оживи\w*|оживить|отрендери\w*|отрендерь|собери|собрать|смонтируй|запиши)")

GEN_RE = re.compile(
    r"^\s*/video\b"
    r"|\b" + _MAKE + r"\b[^.!?\n]{0,40}?\b" + _VIDEO_NOUN + r"\b"
    r"|\b(?:text|image)[- ]to[- ]video\b"
    r"|\b(?:restyle|re-style|restyling)\b"
    r"|\b(?:переделай|переделать|перерисуй|стилизуй)\b[^.!?\n]{0,30}\b(?:видео|ролик\w*|клип\w*)\b"
    r"|\b(?:animate|оживи|оживить|анимируй)\b",
    re.I)

# Requests that talk about video but want text back: scripts, advice, explanations.
_TEXT_TASK_RE = re.compile(
    r"\b(?:напиши|написать|сочини|придумай|расскажи|рассказать|опиши|описать|объясни|посоветуй|порекомендуй|"
    r"подскажи|переведи|перескажи|сравни|перечисли|сценари\w*|write|tell|describe|explain|recommend|suggest|"
    r"advise|compare|list|summari[sz]e|translate|script|screenplay|storyboard text)\b",
    re.I)

# Pure questions / analysis about an attached video: these stay with the chat model.
_INFO_RE = re.compile(
    r"^\s*(?:а\s+|и\s+|ну\s+|please\s+|пожалуйста\s+)?(?:что|чего|о\s+ч[её]м|какой|какая|какое|какие|каков\w*|сколько|"
    r"почему|зачем|где|когда|кто|чей|чья|есть\s+ли|можно\s+ли|как|опиши|описать|перескажи|транскриб\w*|"
    r"расшифруй|расшифровать|расскажи|объясни|проанализируй|анализ|перечисли|покажи\s+что|what|what's|whats|"
    r"which|who|why|where|when|how|is|are|does|do|can\s+you\s+(?:tell|describe|explain)|describe|summari[sz]e|"
    r"transcribe|explain|analy[sz]e|tell\s+me|list|identify|recogni[sz]e|caption\s+this|extract\s+(?:the\s+)?(?:text|audio))\b"
    r"|\b(?:что\s+(?:на|в)\s+(?:этом\s+)?видео|о\s+ч[её]м\s+(?:это\s+)?видео|what's\s+in\s+(?:this|the)\s+video|"
    r"what\s+is\s+(?:in|on|happening\s+in)\s+(?:this|the)\s+video|how\s+long|how\s+many\s+frames|"
    r"как(?:ая|ой)\s+(?:длина|длительность|разрешение|кодек|размер|fps)|сколько\s+(?:длится|секунд|кадров))\b",
    re.I)

_EDIT_VERB = (r"(?:add|insert|put|place|overlay|composite|superimpose|paste|draw|remove|erase|delete|cut|trim|crop|"
              r"split|merge|concat\w*|stitch|join|combine|edit|modify|change|replace|swap|restyle|re-style|styl[iz]e\w*|"
              r"transform|turn|convert|speed|slow|reverse|flip|mirror|rotate|resize|scale|stabili[sz]e|mute|unmute|"
              r"blur|sharpen|fade|loop|reverse|colou?r|grade|upscale|enhance|"
              r"добав\w*|встав\w*|помест\w*|налож\w*|подстав\w*|дорисуй\w*|приклей\w*|посади|постав\w*|убер\w*|убра\w*|"
              r"удал\w*|сотр\w*|стереть|выреж\w*|выреза\w*|обреж\w*|обреза\w*|склей\w*|склеи\w*|объедин\w*|смонтируй\w*|"
              r"монтируй|отредактир\w*|редактир\w*|измен\w*|поменяй\w*|замен\w*|переделай\w*|перерисуй\w*|перекрась\w*|"
              r"перекраши\w*|перестилиз\w*|стилиз\w*|преврат\w*|ускор\w*|замедл\w*|переверн\w*|отзеркал\w*|отраз\w*|"
              r"поверн\w*|кропн\w*|кадрируй\w*|стабилизир\w*|размой|размыть|блюр\w*|зацикл\w*|обесцвет\w*|"
              r"сделай|сделать)")
_EDIT_VERB_RE = re.compile(r"\b" + _EDIT_VERB + r"\b", re.I)
_VIDEO_NOUN_RE = re.compile(r"\b" + _VIDEO_NOUN + r"\b", re.I)

# Image-to-video: motion requests for an attached picture.
_I2V_RE = re.compile(
    r"\b(?:animate|animation|bring\s+(?:it\s+|this\s+)?to\s+life|come\s+to\s+life|make\s+(?:it|this|him|her|them)\s+move|"
    r"move|moving|motion|turn\s+(?:it|this)\s+into\s+(?:a\s+)?video|to\s+video|pan|zoom|dolly|camera|"
    r"оживи\w*|оживить|анимируй\w*|анимаци\w*|сделай\s+(?:из\s+)?(?:это\w*\s+|картинк\w*\s+|фото\w*\s+)?(?:видео|ролик\w*)|"
    r"преврати\w*\s+(?:это\s+|картинку\s+|фото\s+)?в\s+(?:видео|ролик\w*|анимаци\w*)|заставь\w*\s+\w*\s*двига\w*|"
    r"двига\w*|движени\w*|шевели\w*|наезд|отъезд|панорам\w*|проезд\s+камер\w*|камер\w*|видео|ролик\w*)\b",
    re.I)

# Deterministic ffmpeg edits (as opposed to AI restyling / object insertion).
FFMPEG_RE = re.compile(
    r"\b(?:trim|cut|speed\s*up|speed|faster|slow\s*down|slow[- ]?mo(?:tion)?|slower|reverse|backwards?|flip|mirror|rotate|"
    r"crop|resize|scale|stabili[sz]e|deshake|mute|unmute|fade|blur|concat\w*|merge|join|stitch|watermark|"
    r"overlay|logo|subtitles?|captions?|pixel\w*|retro|vhs|vintage|grayscale|black\s+and\s+white|sepia|"
    r"colou?r\s+correct\w*|brightness|contrast|saturation|loop|"
    r"обрежь|обрезать|обреж\w*|вырежи|вырезать|подрежь|ускор\w*|замедл\w*|реверс\w*|задом\s+напер[её]д|"
    r"обратн\w*\s+(?:порядке|воспроизв\w*)|отзеркал\w*|отраж\w*|зеркал\w*|переверн\w*|поверн\w*|разверн\w*|"
    r"кропн\w*|кадрируй\w*|обрежь\s+края|измени\s+размер|поменяй\s+размер|уменьши|увеличь|масштаб\w*|разрешени\w*\s+\d+|"
    r"стабилизир\w*|убери\s+звук|убрать\s+звук|без\s+звука|выключи\s+звук|отключи\s+звук|заглуши|верни\s+звук|"
    r"плавн\w*\s+(?:появлен\w*|исчезан\w*)|затемнени\w*|фейд\w*|размой|размыть|размыти\w*|блюр\w*|"
    r"склей\w*|склеи\w*|объедини\w*|соедини\w*|надпись|водяной\s+знак|наложи|логотип|субтитр\w*|титр\w*|"
    r"пиксель\w*|пиксел\w*|ретро|винтаж|ч/б|ч[её]рно-бел\w*|сепия|цветокоррекц\w*|яркост\w*|контраст\w*|"
    r"насыщенност\w*|зацикл\w*|добавь\s+(?:звук|музык\w*|аудио|песн\w*|трек)|add\s+(?:audio|music|sound|song|track)|"
    r"add\s+(?:text|title|caption|subtitles?)|добавь\s+(?:текст|надпись|титр\w*|субтитр\w*|заголовок))\b",
    re.I)

EDIT_RE = re.compile(
    r"\b(?:trim|cut|speed\s*up|slow\s*down|faster|slower|watermark|overlay|logo|mute|retro|pixel\w*|filter|"
    r"обрежь|обрезать|вырежи|вырезать|ускор\w*|замедл\w*|надпись|водяной знак|наложи|логотип|пиксель\w*|пиксел\w*|"
    r"ретро|убери звук|без звука|добавь текст|add text|add title)\b",
    re.I)

_LEAD_RE = re.compile(
    r"^\s*(?:/video\s*|" + _MAKE + r"\s+(?:мне\s+|please\s+)?(?:a\s+|an\s+|the\s+)?(?:test\s+|тестов\w+\s+)?"
    r"(?:коротк\w+\s+)?" + _VIDEO_WORD + r"?\s*(?:ролик\w*\s*)?(?:of|with|где|в котором|:|,)?\s*)",
    re.I)


_SMALLTALK_RE = re.compile(
    r"^\s*(?:спасибо\w*|благодарю|thanks|thank\s+you|thx|ок|ok|okay|окей|привет\w*|hello|hi|hey|пока|bye|"
    r"хорошо|отлично|класс|супер|cool|nice|great|да|нет|yes|no|понятно|ясно|got\s+it)\s*[!.…]*\s*$",
    re.I)


def is_info_request(text):
    """A question or analysis request about a video, which the chat model should answer."""
    return bool(_INFO_RE.search(text or ""))


def is_ffmpeg_edit(text):
    """True when the request is a deterministic ffmpeg edit that parse_edit can carry out."""
    return bool(FFMPEG_RE.search(text or "") and vg.parse_edit(text))


def is_edit_request(text, has_video):
    if not has_video:
        return False
    if is_ffmpeg_edit(text):
        return True
    return bool(EDIT_RE.search(text or "") and vg.parse_edit(text))


def video_route(text, has_video=False, has_image=False):
    """Which Video skill mode a chat turn asks for: 't2v', 'i2v', 'v2v', 'edit', or '' for none."""
    t = sctx.fix_skill_typos(text or "").strip()
    if not t:
        return ""
    if re.match(r"^\s*/video\b", t, re.I):
        if has_video:
            return "edit" if is_ffmpeg_edit(t) else "v2v"
        return "i2v" if has_image else "t2v"
    info = is_info_request(t)
    if has_video:
        if info and not _EDIT_VERB_RE.search(t):
            return ""
        if is_ffmpeg_edit(t):
            return "edit"
        # With a video attached, any instruction goes to the Video skill; only questions stay in chat.
        if info:
            return ""
        if _TEXT_TASK_RE.search(t) and not _EDIT_VERB_RE.search(t):
            return ""
        if _SMALLTALK_RE.search(t):
            return ""
        return "v2v"
    if info:
        return ""
    if has_image and (_I2V_RE.search(t) or GEN_RE.search(t)):
        if _TEXT_TASK_RE.search(t) and not _I2V_RE.search(r"\b(?:animate|оживи|оживить|анимируй)\b") :
            if not re.search(r"\b(?:animate|оживи\w*|анимируй\w*|видео|ролик\w*|video)\b", t, re.I):
                return ""
        return "i2v"
    if _TEXT_TASK_RE.search(t) and not re.search(r"\b(?:сгенерируй\w*|сгенери|сгенерить|сгенерь|generate|render|отрендери\w*)\b", t, re.I):
        # "сделай видео по сценарию выше": asking for the video itself, not for a written script.
        wants_video = GEN_RE.search(t) and not re.search(
            r"\b(?:напиши|написать|сочини|придумай|расскажи|опиши|объясни|write|describe|explain|tell)\b", t, re.I)
        if not wants_video:
            return ""
    if GEN_RE.search(t):
        return "t2v"
    # "добавь в видео кота", "edit the clip": an edit verb aimed at a video, even if none is attached yet.
    if _EDIT_VERB_RE.search(t) and _VIDEO_NOUN_RE.search(t):
        return "t2v"
    if re.search(r"\b(?:в|на|к|из|into|in|on|to|from)\s+(?:это\w*\s+|the\s+|this\s+)?" + _VIDEO_NOUN + r"\b", t, re.I) \
            and _EDIT_VERB_RE.search(t):
        return "t2v"
    return ""


def is_video_request(text, has_video=False, has_image=False):
    return bool(video_route(text, has_video=has_video, has_image=has_image))


def clean_prompt(text):
    t = (text or "").strip()
    t = re.sub(r"^\s*/video\s*", "", t, flags=re.I)
    t2 = _LEAD_RE.sub("", t, count=1).strip(" ,:.-")
    t2 = re.sub(r"^(?:макс\w*\.?\s+)?(?:продолжительност\w*|длительност\w*|duration|length)\s*[:\-—]?\s*", "", t2, flags=re.I)
    t2 = t2.strip(" ,:.-")
    return t2 or t


def parse_duration(text):
    """Explicit clip length from the chat text ("10 секунд", "15s", "30 sec"), or 0 if none is given."""
    t = (text or "").lower()
    found = re.findall(r"(?<![\d.,:])(\d+)\s*(?:s\b|sec\b|secs\b|seconds?\b|сек\w*|с\b)", t)
    vals = [int(v) for v in found if 1 <= int(v) <= 30]
    if len(set(vals)) != 1:
        return 0.0
    return float(vals[0])


def detect_style(text):
    t = (text or "").lower()
    if re.search(r"pixel|пиксель|пиксел", t):
        return "pixel"
    if re.search(r"anime|аниме", t):
        return "anime"
    if re.search(r"\b2d\b|cartoon|мульт|2д|рисован", t):
        return "2d"
    if re.search(r"cinematic|кинематограф|киношн", t):
        return "cinematic"
    return ""


class VideoPlugin(Plugin):
    id = "video"
    name = "Video"
    description = ("Generate short videos locally with ComfyUI: text-to-video, image-to-video (attach an image) "
                   "and video restyling (attach a video). With a video attached you can also edit it: trim, "
                   "change speed, add text or a logo, pixel-art or retro filters. Turning the skill on downloads "
                   "the selected model.")
    icon = "skill-video.svg"
    panel = "video"
    default_enabled = False
    settings = (
        {"key": "model", "label": "Model", "type": "choice", "default": vg.DEFAULT_MODEL,
         "choices": [{"value": k, "label": v["label"]} for k, v in vg.MODELS.items()]},
        {"key": "duration", "label": "Duration", "type": "choice", "default": "3",
         "choices": [{"value": d, "label": f"{d} s"} for d in vg.DURATIONS]},
        {"key": "strength", "label": "Video restyle strength", "type": "choice", "default": "0.45",
         "choices": [{"value": "0.25", "label": "Very light (0.25)"}, {"value": "0.35", "label": "Light (0.35)"},
                     {"value": "0.45", "label": "Gentle (0.45)"}, {"value": "0.55", "label": "Medium (0.55)"},
                     {"value": "0.6", "label": "Medium+ (0.6)"}, {"value": "0.7", "label": "Strong (0.7)"},
                     {"value": "0.8", "label": "Very strong (0.8)"}, {"value": "0.9", "label": "Maximum (0.9)"}],
         "help": "How much an attached video is changed when restyling it. Lower values keep more of the "
                 "original video (composition, subjects, motion); higher values change it more and may "
                 "invent new details."},
        {"key": "enhance", "label": "Enhance prompt", "type": "bool", "default": True,
         "help": "Let the chat model turn your request into a detailed English video prompt before generating"},
    )

    def status(self):
        host = self.host
        snap = host.video_download_snapshot() if hasattr(host, "video_download_snapshot") else {}
        model = self.get("model")
        label = vg.model_info(model)["label"]
        if snap.get("running") and snap.get("model") == model:
            if snap.get("state") == "waiting_network":
                return True, f"Waiting for network… ({snap.get('percent', 0)}%)"
            return True, (f"Downloading {snap.get('file', '')} {snap.get('percent', 0)}% "
                          f"({vg.fmt_mb(snap.get('done'))} / {vg.fmt_mb(snap.get('total'))})…")
        if snap.get("state") == "error" and snap.get("model") == model:
            return False, f"Download failed: {snap.get('error', '')}"[:120]
        if not vg.model_ready(model):
            return False, f"{label}: not downloaded"
        if hasattr(host, "_comfy_online") and not host._comfy_online:
            return False, f"{label}: ready · ComfyUI offline"
        return True, f"{label}: ready"

    def download_info(self):
        host = self.host
        snap = host.video_download_snapshot() if hasattr(host, "video_download_snapshot") else {}
        model = self.get("model")
        missing = vg.missing_files(model)
        if snap.get("running") and snap.get("model") == model and snap.get("state") == "waiting_network":
            state, text = "waiting_network", f"Waiting for network… ({snap.get('percent', 0)}%)"
        elif snap.get("running") and snap.get("model") == model:
            state, text = "downloading", (f"Downloading {snap.get('file', '')} {snap.get('percent', 0)}% "
                                          f"({vg.fmt_mb(snap.get('done'))} / {vg.fmt_mb(snap.get('total'))})…")
        elif snap.get("state") == "error" and snap.get("model") == model:
            state, text = "error", f"Download failed: {snap.get('error', '')}"
        elif not missing:
            state, text = "ready", "Ready"
        else:
            need = sum(f["size"] for f in missing)
            state, text = "missing", f"Not downloaded ({vg.fmt_mb(need)})"
        return {"state": state, "text": text, "percent": int(snap.get("percent") or 0) if state in ("downloading", "waiting_network") else 0,
                "model": model, "size": vg.fmt_mb(vg.model_size(model))}
