PREFIX ?= /usr
DESTDIR ?=
APPDIR = $(PREFIX)/share/ollama-kde
VERSION = $(shell sed -n 's/^VERSION = "\(.*\)"/\1/p' src/app.py)

LUPDATE ?= $(firstword $(wildcard /usr/lib/qt6/bin/lupdate) lupdate)
LRELEASE ?= $(firstword $(wildcard /usr/lib/qt6/bin/lrelease) lrelease)
# Languages with a translation file i18n/ollama-kde_<lang>.ts (none shipped yet; English is the source).
LANGS ?= $(patsubst i18n/ollama-kde_%.ts,%,$(wildcard i18n/ollama-kde_*.ts))

.PHONY: all install uninstall run test test-audio test-dsp test-qml test-image ts qm deb clean

all:
	@echo "Nothing to build (pure Python + QML). Use: make install | make deb | make run"

install:
	install -d $(DESTDIR)$(APPDIR)/qml
	install -m 0644 src/app.py src/app_control.py src/external_launch.py src/audio_analysis.py src/audio_plan.py src/dsp_executor.py src/image_gen.py src/project_index.py src/doc_reader.py src/pdf_export.py src/ollama_wait.py src/video_gen.py src/video_long.py src/music_gen.py src/stems_gen.py src/stems_mix.py src/stems_worker.py src/library.py src/dialog_dirs.py src/model_download.py src/prompt_enhancer.py src/chat_topic.py src/single_instance.py src/task_state.py src/skill_context.py src/vision.py $(DESTDIR)$(APPDIR)/
	install -d $(DESTDIR)$(APPDIR)/plugins
	install -m 0644 src/plugins/*.py $(DESTDIR)$(APPDIR)/plugins/
	install -d $(DESTDIR)$(APPDIR)/vendor
	cp -a vendor/. $(DESTDIR)$(APPDIR)/vendor/
	install -d $(DESTDIR)$(APPDIR)/i18n
	for f in i18n/*.qm; do [ -e "$$f" ] && install -m 0644 "$$f" $(DESTDIR)$(APPDIR)/i18n/ || true; done
	install -m 0644 src/qml/*.qml $(DESTDIR)$(APPDIR)/qml/
	install -m 0644 src/qml/qmldir $(DESTDIR)$(APPDIR)/qml/
	install -d $(DESTDIR)$(APPDIR)/qml/fonts
	install -m 0644 src/qml/fonts/*.ttf src/qml/fonts/OFL-*.txt $(DESTDIR)$(APPDIR)/qml/fonts/
	install -m 0644 data/ollama-kde.png $(DESTDIR)$(APPDIR)/ollama-kde.png
	for s in 16 22 24 32 48 64 128 256 512; do \
	  install -D -m 0644 data/icons/hicolor/$${s}x$${s}/apps/ollama-kde.png $(DESTDIR)$(APPDIR)/icons/hicolor/$${s}x$${s}/apps/ollama-kde.png; \
	done
	install -d $(DESTDIR)$(APPDIR)/icons
	install -m 0644 data/icons/new-chat-plus.svg data/icons/search-chats.svg data/icons/settings-gear.svg data/icons/empty-clock.svg data/icons/send-arrow.svg data/icons/send-stop.svg data/icons/attach-file.svg data/icons/attach-folder.svg data/icons/project-bot.svg data/icons/retry-anime.svg data/icons/menu-library.svg data/icons/menu-archive.svg data/icons/menu-unarchive.svg data/icons/menu-delete.svg data/icons/menu-copy.svg data/icons/menu-edit.svg data/icons/tool-wrench.svg data/icons/think-bulb.svg data/icons/model-chip.svg data/icons/model-check.svg data/icons/model-info.svg data/icons/model-unload.svg data/icons/model-pull.svg data/icons/model-settings.svg data/icons/skill-translator.svg data/icons/skill-voice.svg data/icons/skill-image.svg data/icons/skill-video.svg data/icons/skill-music.svg data/icons/skill-stems.svg data/icons/enhance-prompt.svg data/icons/menu-generate-image.svg $(DESTDIR)$(APPDIR)/icons/
	install -D -m 0755 bin/ollama-kde $(DESTDIR)$(PREFIX)/bin/ollama-kde
	sed -i 's|/usr/share/ollama-kde|$(APPDIR)|' $(DESTDIR)$(PREFIX)/bin/ollama-kde
	install -D -m 0644 data/ollama-kde.desktop $(DESTDIR)$(PREFIX)/share/applications/ollama-kde.desktop
	for s in 16 22 24 32 48 64 128 256 512; do \
	  install -D -m 0644 data/icons/hicolor/$${s}x$${s}/apps/ollama-kde.png $(DESTDIR)$(PREFIX)/share/icons/hicolor/$${s}x$${s}/apps/ollama-kde.png; \
	done
	rm -f $(DESTDIR)$(PREFIX)/share/icons/hicolor/scalable/apps/ollama-kde.svg $(DESTDIR)$(APPDIR)/ollama-kde.svg
	install -D -m 0644 data/io.github.idevin.AiGUi.metainfo.xml $(DESTDIR)$(PREFIX)/share/metainfo/io.github.idevin.AiGUi.metainfo.xml

uninstall:
	rm -rf $(DESTDIR)$(APPDIR)
	rm -f $(DESTDIR)$(PREFIX)/bin/ollama-kde $(DESTDIR)$(PREFIX)/share/applications/ollama-kde.desktop \
	      $(DESTDIR)$(PREFIX)/share/icons/hicolor/scalable/apps/ollama-kde.svg \
	      $(foreach s,16 22 24 32 48 64 128 256 512,$(DESTDIR)$(PREFIX)/share/icons/hicolor/$(s)x$(s)/apps/ollama-kde.png) \
	      $(DESTDIR)$(PREFIX)/share/metainfo/io.github.idevin.AiGUi.metainfo.xml

run:
	python3 src/app.py

test:
	python3 src/app.py --test-backend

test-audio:
	python3 src/app.py --test-audio

test-dsp:
	python3 src/app.py --test-dsp

test-qml:
	QT_QPA_PLATFORM=offscreen python3 src/app.py --test-qml

test-image:
	python3 src/app.py --test-image

# Translations: `make ts` refreshes the template i18n/ollama-kde.ts (and any
# i18n/ollama-kde_<lang>.ts) from the QML/Python sources; `make qm` compiles .qm files.
ts:
	$(LUPDATE) src/qml/*.qml src/*.py -ts i18n/ollama-kde.ts $(foreach l,$(LANGS),i18n/ollama-kde_$(l).ts)

qm:
	for l in $(LANGS); do $(LRELEASE) i18n/ollama-kde_$$l.ts -qm i18n/ollama-kde_$$l.qm; done

deb:
	sh packaging/build-deb.sh

clean:
	rm -rf build-deb *.deb
