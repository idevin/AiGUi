# AiGUi — Ollama Chat for KDE (ollama-kde)

**English** · [Русский](#русский)

Native KDE (Qt 6 / QML / Kirigami, PySide6) chat client for a local [Ollama](https://ollama.com) server.

Features: model picker and Ollama status, streaming answers with Stop, local chat history,
markdown with copyable code blocks, collapsible reasoning for thinking models (qwen3 etc.),
smooth animations, follows the system light/dark theme.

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
- Shortcuts: Enter — send, Shift+Enter — newline, Esc — stop, Ctrl+N — new chat

## Development

- Run from source: `make run` (or `python3 src/app.py`)
- Backend streaming self-test: `make test` (`TEST_MODEL=...` to override, default qwen3:8b)
- Install to /usr: `sudo make install` (`PREFIX=/usr/local` also works)
- Quick .deb: `make deb`
- Debian package: `dpkg-buildpackage -us -uc -b` (needs debhelper)

## License

MIT © 2026 Ilya

---

## Русский

Родной KDE-клиент (Qt 6 / QML / Kirigami, PySide6) для чата с локальным сервером [Ollama](https://ollama.com).

Возможности: выбор модели и статус Ollama, потоковые ответы с кнопкой «Стоп», локальная история
чатов, markdown с блоками кода и копированием, сворачиваемые «размышления» у думающих моделей
(qwen3 и др.), плавные анимации, светлая/тёмная тема по системе.

### Установка

**Ubuntu (PPA):**

```sh
sudo add-apt-repository ppa:ppp0-at/aigui
sudo apt update && sudo apt install ollama-kde
```

**Debian / Ubuntu / Kali (APT-репозиторий на GitHub Pages):**

```sh
sudo install -d -m 0755 /etc/apt/keyrings
curl -fsSL https://idevin.github.io/AiGUi/KEY.gpg | sudo gpg --dearmor -o /etc/apt/keyrings/aigui.gpg
echo "deb [signed-by=/etc/apt/keyrings/aigui.gpg] https://idevin.github.io/AiGUi stable main" | \
  sudo tee /etc/apt/sources.list.d/aigui.list
sudo apt update && sudo apt install ollama-kde
```

**Файл .deb:** скачайте `ollama-kde_*_all.deb` со страницы [Releases](https://github.com/idevin/AiGUi/releases)
и выполните `sudo apt install ./ollama-kde_*_all.deb`.

### Запуск

Команда `ollama-kde` или **Ollama Chat** в меню KDE. Нужен запущенный Ollama и хотя бы одна модель
(`ollama pull qwen3:8b`). Адрес сервера — переменная `OLLAMA_CHAT_URL`, данные — `~/.local/share/ollama-kde/`.
Горячие клавиши: Enter — отправить, Shift+Enter — новая строка, Esc — стоп, Ctrl+N — новый чат.

### Лицензия

MIT © 2026 Ilya
