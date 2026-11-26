PREFIX ?= /usr
DESTDIR ?=
APPDIR = $(PREFIX)/share/ollama-kde
VERSION = $(shell sed -n 's/^VERSION = "\(.*\)"/\1/p' src/app.py)

.PHONY: all install uninstall run test deb clean

all:
	@echo "Nothing to build (pure Python + QML). Use: make install | make deb | make run"

install:
	install -d $(DESTDIR)$(APPDIR)/qml
	install -m 0644 src/app.py $(DESTDIR)$(APPDIR)/app.py
	install -m 0644 src/qml/*.qml $(DESTDIR)$(APPDIR)/qml/
	install -m 0644 data/ollama-kde.svg $(DESTDIR)$(APPDIR)/ollama-kde.svg
	install -D -m 0755 bin/ollama-kde $(DESTDIR)$(PREFIX)/bin/ollama-kde
	sed -i 's|/usr/share/ollama-kde|$(APPDIR)|' $(DESTDIR)$(PREFIX)/bin/ollama-kde
	install -D -m 0644 data/ollama-kde.desktop $(DESTDIR)$(PREFIX)/share/applications/ollama-kde.desktop
	install -D -m 0644 data/ollama-kde.svg $(DESTDIR)$(PREFIX)/share/icons/hicolor/scalable/apps/ollama-kde.svg
	install -D -m 0644 data/io.github.idevin.AiGUi.metainfo.xml $(DESTDIR)$(PREFIX)/share/metainfo/io.github.idevin.AiGUi.metainfo.xml

uninstall:
	rm -rf $(DESTDIR)$(APPDIR)
	rm -f $(DESTDIR)$(PREFIX)/bin/ollama-kde $(DESTDIR)$(PREFIX)/share/applications/ollama-kde.desktop \
	      $(DESTDIR)$(PREFIX)/share/icons/hicolor/scalable/apps/ollama-kde.svg \
	      $(DESTDIR)$(PREFIX)/share/metainfo/io.github.idevin.AiGUi.metainfo.xml

run:
	python3 src/app.py

test:
	python3 src/app.py --test-backend

deb:
	sh packaging/build-deb.sh

clean:
	rm -rf build-deb *.deb
