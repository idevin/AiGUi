<p align="center"><img src=".github/assets/readme-header.jpg" alt="AiGUi header" width="100%"></p>

# AiGUi: Ollama Chat for KDE (ollama-kde)

Native KDE (Qt 6 / QML / Kirigami, PySide6) chat client for a local [Ollama](https://ollama.com) server.

Features:

- model picker and Ollama status, streaming answers with Stop, local chat history;
- markdown with copyable code blocks, collapsible reasoning for thinking models (qwen3 etc.);
- a dark user interface only (the desktop light/dark scheme is ignored), in a calm Bento style:
  graphite rounded cards, soft shadows and a sparing crimson accent (Inter font, SIL OFL, bundled);
- an info column on the right with live values from Ollama and the GPU: model and quantization,
  context used of the loaded window, GPU memory (nvidia-smi) and tokens/s of the last reply. It is
  polled every 3 s only while visible, can be collapsed (the state is remembered) and hides itself on
  narrow windows;
- **audio analysis**: attach audio files and ask the model about them;
- **processing plans**: the model proposes a chain of edits; after you click Run they are
  applied locally (ffmpeg / scipy) to a new file.

## Audio analysis

Drag an audio file (WAV, FLAC, MP3, OGG, M4A, ...) into the chat or use the paperclip button
(Ctrl+O). Everything is analysed locally in a background thread:

| Metric | How |
| --- | --- |
| Format, codec, sample rate, channels, duration, tags | `ffprobe` |
| Integrated loudness (LUFS), loudness range, max short-term loudness | ITU-R BS.1770-4 (built-in implementation, K-weighting + gating) |
| Sample peak, true peak (4x oversampling), clipping events | numpy / scipy |
| RMS, crest factor, PLR, DC offset, stereo correlation | numpy |
| Dynamic range, noise floor, silence regions | 50 ms frame RMS statistics |
| Spectral balance (low / mid / high), centroid, roll-off | Welch PSD (scipy) |
| Tempo (BPM), key estimate | librosa when it works (`python3-librosa`), otherwise a built-in spectral-flux / chroma estimator |
| Speech transcription | whisper.cpp (optional, see below) |

The app shows an animated waveform, a spectrogram and the key metrics as a card. The compact
JSON report is added to the chat context, so you can ask questions such as "is this ready for
Spotify?" or "why does it sound muddy?". The model cannot hear audio; it reasons from the report.

Speech transcription is optional: install `whisper.cpp-tools` and put a ggml model into
`~/.local/share/ollama-kde/whisper/` (for example `ggml-base-q5_1.bin` from
[ggerganov/whisper.cpp](https://huggingface.co/ggerganov/whisper.cpp)), or point
`OLLAMA_KDE_WHISPER_MODEL` at a model file. Then enable the **Speech** switch.

## App control (X11)

With **Settings → App control** on (the default), the model can work with your
desktop apps when you ask it to, for example "open Dolphin in ~/Downloads",
"pause the music", "set volume to 30%" or "what windows are open?".

Tools, in order of preference: D-Bus (MPRIS media keys, KWin, Dolphin, Konsole,
Klipper, Plasma), then AT-SPI accessibility (`ui_tree`, `ui_click`, `ui_set_text`),
then a vision fallback (`screen_look` with `qwen2.5vl:7b`, plus xdotool click/type/key).
It also has `list_windows`, `focus_window`, `close_window`, `minimize`, `launch_app`
(.desktop files), `volume` (wpctl/pactl), `notify`, `open_path` and `open_url`.

Read-only tools (listing windows, reading the UI tree, looking at the screen,
reading volume or media status) run right away. Every action that changes something
shows an inline card with **Allow**, **Allow for this chat** and **Deny**, and only
runs after you allow it. Deny is reported back to the model as an error.

Needs an X11 session (Wayland is not supported yet). Helpers: `wmctrl`, `xdotool`,
`wpctl` or `pactl`, `notify-send`, ImageMagick `import`, `gir1.2-atspi-2.0`.

## Processing plans

The model can propose a processing chain (normalize, loudness, EQ, compressor, fades, export, …)
through Ollama tool calling. If it writes the calls as text instead, they are parsed too.

- Proposed calls appear as a plan card. **Nothing is executed until you click Run.**
- After you click Run, the steps are applied **locally** with ffmpeg, numpy and scipy. The source
  file is never overwritten; the result is written next to it with a `_processed` suffix (or to
  the export path suggested by the model, if that path is not the source).

The tool whitelist: import file, select all / time range, peak normalize, loudness normalization,
amplify, compressor, limiter, Filter Curve EQ, bass/treble, high-pass, low-pass, fade in/out
(applied without shrinking the selection for later steps), truncate silence, export.

## Install

### Ubuntu (PPA)

```sh
sudo add-apt-repository ppa:ppp0-at/aigui
sudo apt update && sudo apt install ollama-kde
```

### Debian / Ubuntu / Kali (APT repository on GitHub Pages)

```sh
sudo install -d -m 0755 /etc/apt/keyrings
curl -fsSL https://idevin.github.io/AiGUi/KEY.gpg | sudo gpg --dearmor -o /etc/apt/keyrings/aigui.gpg
echo "deb [signed-by=/etc/apt/keyrings/aigui.gpg] https://idevin.github.io/AiGUi stable main" | \
  sudo tee /etc/apt/sources.list.d/aigui.list
sudo apt update && sudo apt install ollama-kde
```

Signing key fingerprint: `D00C D93E B2D3 A4AE 036C  9A9D 3B73 AE56 4E18 0DC2`

### .deb from Releases

Download `ollama-kde_*_all.deb` from [Releases](https://github.com/idevin/AiGUi/releases) and run
`sudo apt install ./ollama-kde_*_all.deb`.

## Usage

Run `ollama-kde` or start **Ollama Chat** from the KDE menu. Ollama must be running
(`ollama serve`) with at least one model pulled (e.g. `ollama pull qwen3:8b`).

- Ollama URL: `OLLAMA_CHAT_URL` (default `http://127.0.0.1:11434`)
- Data: `~/.local/share/ollama-kde/` (settings.json, chats/*.json)
- Spectrogram cache: `~/.cache/ollama-kde/spectrograms/`
- Shortcuts: Enter: send, Shift+Enter: new line, Esc: stop, Ctrl+N: new chat, Ctrl+O: attach a file or folder
- Environment: `OLLAMA_KDE_WHISPER_MODEL` (ggml model)

## Development

- Run from source: `make run` (or `python3 src/app.py`)
- Backend streaming self-test: `make test` (`TEST_MODEL=...` to override, default qwen3:8b)
- Install to /usr: `sudo make install` (`PREFIX=/usr/local` also works)
- Audio analysis self-test on a generated test signal: `make test-audio`
  (`python3 src/app.py --test-audio [file] [--ask] [--execute]`; `--ask` also asks the model
  for a processing plan, `--execute` runs that plan locally)
- Local DSP plan executor: `make test-dsp`
- Offscreen QML smoke test (saves a window grab): `make test-qml`
- Quick .deb: `make deb`
- Debian package: `dpkg-buildpackage -us -uc -b` (needs debhelper)

## Translations

The user interface is written in English, which is the only language shipped. All QML strings use
`qsTr()`, so translations can be added later with the standard Qt tools
(`qt6-l10n-tools` provides `lupdate` and `lrelease`; `pyside6-lupdate` / `pyside6-lrelease` work too):

1. `make ts` refreshes the template `i18n/ollama-kde.ts` from the sources.
2. Copy it to `i18n/ollama-kde_<lang>.ts` (for example `ollama-kde_de.ts`), set the `language`
   attribute and translate it with Qt Linguist or any `.ts` editor; run `make ts` again to keep it in sync.
3. `make qm` compiles `i18n/ollama-kde_<lang>.qm`; `make install` copies compiled files to
   `/usr/share/ollama-kde/i18n/`.

Translations are not selected automatically. To test one, run `OLLAMA_KDE_LANG=<lang> ollama-kde`.

## License

MIT © 2026 Ilya
