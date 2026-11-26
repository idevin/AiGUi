# AiGUi: Ollama Chat for KDE (ollama-kde)

Native KDE (Qt 6 / QML / Kirigami, PySide6) chat client for a local [Ollama](https://ollama.com) server.

Features:

- model picker and Ollama status, streaming answers with Stop, local chat history;
- markdown with copyable code blocks, collapsible reasoning for thinking models (qwen3 etc.);
- smooth animations, follows the system light/dark theme;
- **audio analysis**: attach audio files and ask the model about them;
- **processing plans**: the model proposes a chain of edits; after you click Run they are applied locally and the result opens in Audacity 4 for review.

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

## Processing plans and Audacity 4

The model can propose a processing chain (normalize, loudness, EQ, compressor, fades, export, …)
through Ollama tool calling. If it writes the calls as text instead, they are parsed too.

- Proposed calls appear as a plan card. **Nothing is executed until you click Run.**
- The plan is applied **locally** with ffmpeg, numpy and scipy. The source file is never
  overwritten; the result is written next to it with a `_processed` suffix (or to the export
  path suggested by the model, if that path is not the source).
- The processed file is then opened in **Audacity 4** (`/usr/bin/audacity`) for review and any
  manual edits. Audacity 4.0 does not ship a scripting pipe or Macro Manager, so the app does not
  drive Audacity 4 over named pipes.
- The toolbar indicator shows whether Audacity 4 is running. You can start it from the indicator
  or with “Open in Audacity 4” on a card. A plan can still be run when Audacity is closed; the
  file is saved and can be opened afterwards.
- An experimental Audacity 3.x `mod-script-pipe` backend remains available with
  `OLLAMA_KDE_AUDACITY_BACKEND=pipe`. It is off by default and is not required.

The tool whitelist: import file, select all / time range, peak normalize, loudness normalization,
amplify, noise reduction (local spectral denoise), compressor, limiter, Filter Curve EQ,
bass/treble, high-pass, low-pass, fade in/out (applied at the project start/end without shrinking
the selection for later steps), truncate silence, export.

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
- Shortcuts: Enter: send, Shift+Enter: new line, Esc: stop, Ctrl+N: new chat, Ctrl+O: attach audio
- Environment: `OLLAMA_KDE_AUDACITY4` or `OLLAMA_KDE_AUDACITY` (Audacity 4 launcher, default `/usr/bin/audacity`),
  `OLLAMA_KDE_WHISPER_MODEL` (ggml model), `OLLAMA_KDE_AUDACITY_BACKEND=pipe` (experimental Audacity 3 scripting)

## Development

- Run from source: `make run` (or `python3 src/app.py`)
- Backend streaming self-test: `make test` (`TEST_MODEL=...` to override, default qwen3:8b)
- Install to /usr: `sudo make install` (`PREFIX=/usr/local` also works)
- Audio analysis self-test on a generated test signal: `make test-audio`
  (`python3 src/app.py --test-audio [file] [--ask]`; `--ask` also asks the model for a processing plan)
- Local DSP plan executor (no Audacity required): `make test-dsp`
- Offscreen QML smoke test: `make test-qml`
- Experimental Audacity 3 pipe roundtrip (`OLLAMA_KDE_AUDACITY_BACKEND=pipe`, Audacity 3 running
  with mod-script-pipe): `make test-audacity`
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
