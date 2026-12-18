PREFIX ?= /usr
DESTDIR ?=
LIBDIR ?= $(PREFIX)/lib
SYSCONFDIR ?= /etc
UNITDIR = $(DESTDIR)$(LIBDIR)/systemd/system
USERUNITDIR = $(DESTDIR)$(LIBDIR)/systemd/user
APPDIR = $(DESTDIR)$(LIBDIR)/oriole-fingerprint
PROGRAMS = oriole-fingerprint oriole-fingerprint-icon fp-env fp-storage
MODULES = unlock.py haptics.py storage.py logdw.py
PYTHON_FILES = $(addprefix src/,$(MODULES) oriole-fingerprint oriole-fingerprint-icon) tests/test_storage.py
SH_FILES = src/fp-env src/fp-storage tools/build-env.sh
CC ?= cc

.PHONY: install check

# The private Android root (/usr/lib/oriole-fingerprint/root) and the SELinux stub
# (/usr/lib/oriole-fingerprint/dummy.pol) are NOT installed here; see README.md.
install:
	for f in $(PROGRAMS) $(MODULES); do install -Dm755 src/$$f $(APPDIR)/$$f; done
	for u in oriole-fingerprint-storage.service oriole-fingerprint-trusty.service; do \
		install -Dm644 systemd/$$u $(UNITDIR)/$$u; \
	done
	mkdir -p $(UNITDIR)/multi-user.target.wants
	ln -sf ../oriole-fingerprint-storage.service $(UNITDIR)/multi-user.target.wants/oriole-fingerprint-storage.service
	ln -sf ../oriole-fingerprint-trusty.service $(UNITDIR)/multi-user.target.wants/oriole-fingerprint-trusty.service
	install -Dm644 systemd/oriole-fingerprint-icon.service $(USERUNITDIR)/oriole-fingerprint-icon.service
	mkdir -p $(USERUNITDIR)/graphical-session.target.wants
	ln -sf ../oriole-fingerprint-icon.service $(USERUNITDIR)/graphical-session.target.wants/oriole-fingerprint-icon.service
	install -Dm644 plasma/BottomIconIndicator.qml \
		$(DESTDIR)$(PREFIX)/share/plasma/shells/org.kde.plasma.mobileshell/contents/lockscreen/BottomIconIndicator.qml
	install -Dm644 pam/kde-fingerprint $(DESTDIR)$(SYSCONFDIR)/pam.d/kde-fingerprint
	# /etc takes precedence over the file from fprintd
	install -Dm644 systemd/fprintd.service $(DESTDIR)$(SYSCONFDIR)/systemd/system/fprintd.service
	ln -sf $(SYSCONFDIR)/systemd/system/fprintd.service $(UNITDIR)/multi-user.target.wants/fprintd.service

check:
	for f in $(SH_FILES); do sh -n $$f || exit 1; done
	python3 -B -c 'import ast, sys; [ast.parse(open(f).read(), f) for f in sys.argv[1:]]' $(PYTHON_FILES)
	$(CC) -fsyntax-only -Wall -D_GNU_SOURCE tools/fp-bridge.c
	$(CC) -fsyntax-only -Wall -D_GNU_SOURCE tools/libfpprop.c
	PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -v
