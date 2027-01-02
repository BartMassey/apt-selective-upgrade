PREFIX ?= $(HOME)/.local
BINDIR ?= $(PREFIX)/bin
DATADIR ?= $(PREFIX)/share/apt-selective-upgrade

SOLVERDIR = $(DESTDIR)/usr/lib/apt/solvers
LIBEXECDIR = $(DESTDIR)/usr/local/libexec
PINFILE = $(DESTDIR)/etc/apt/preferences.d/90-selective-stable
APTCONFDIR = $(DESTDIR)/etc/apt/apt.conf.d
UUPLUGIN = $(DESTDIR)/etc/unattended-upgrades/plugins/apt_selective_gc.py
SYSTEMDDIR = $(DESTDIR)/etc/systemd/system
SCHEDULE ?= daily
UNIT = apt-selective-upgrade
LEGACY_HOOK = $(SYSTEMDDIR)/apt-daily-upgrade.service.d/selective-upgrades.conf

.DEFAULT_GOAL := help
.PHONY: help install uninstall install-helper link check
.PHONY: install-system install-solver install-unattended
.PHONY: uninstall-system uninstall-solver uninstall-unattended
help:
	@echo "sudo make install         Enable selective upgrades and automatic stable pins"
	@echo "sudo make uninstall       Remove the native APT solver integration"
	@echo "make install-helper       Install the optional solver frontend"
	@echo "make link                 Link the helper to this source checkout"
	@echo "make check                Run tests"
	@echo "sudo make install-unattended  Install the solver and daily timer"
	@echo "sudo make install-unattended SCHEDULE=weekly  Use Sundays at 04:00"
	@echo "sudo make uninstall-system  Remove both system integrations"
	@echo "Reload systemd and enable apt-selective-upgrade.timer as described in INSTALL.md."

install-helper:
	install -d "$(DESTDIR)$(BINDIR)" "$(DESTDIR)$(DATADIR)"
	install -m 755 apt-selective-upgrade "$(DESTDIR)$(BINDIR)/apt-selective-upgrade"
	install -m 644 bash-integration.sh README.md INSTALL.md DESIGN.md selective-upgrade.conf "$(DESTDIR)$(DATADIR)/"

link:
	install -d "$(BINDIR)" "$(DATADIR)"
	ln -sfn "$(CURDIR)/apt-selective-upgrade" "$(BINDIR)/apt-selective-upgrade"
	ln -sfn "$(CURDIR)/bash-integration.sh" "$(DATADIR)/bash-integration.sh"

check:
	./apt-selective-upgrade --help
	bash -n bash-integration.sh
	/usr/bin/python3 -B -m unittest -v test_solver.py

# System installation targets do not run upgrades or start timers.
install: install-solver
uninstall: uninstall-solver

install-system: install-unattended

install-solver:
	install -D -m 644 apt_selective_gc.py "$(UUPLUGIN)"
	install -d "$(SOLVERDIR)" "$(APTCONFDIR)" "$(LIBEXECDIR)"
	install -m 755 apt-selective-nightly "$(LIBEXECDIR)/apt-selective-nightly"
	install -m 755 apt-selective-pins "$(LIBEXECDIR)/apt-selective-pins"
	install -m 755 selective-upgrade-solver "$(SOLVERDIR)/selective-upgrade"
	ln -sfn selective-upgrade "$(SOLVERDIR)/selective-upgrade-targets"
	ln -sfn selective-upgrade "$(SOLVERDIR)/selective-upgrade-nightly"
	install -m 644 apt-selective-upgrade.conf "$(DESTDIR)/etc/apt/apt-selective-upgrade.conf"
	install -m 644 90selective-upgrade "$(APTCONFDIR)/90selective-upgrade"
ifeq ($(DESTDIR),)
	"$(LIBEXECDIR)/apt-selective-pins" --apply
endif

install-unattended: check-schedule install-solver
	install -d "$(SYSTEMDDIR)" "$(LIBEXECDIR)"
	install -m 755 apt-selective-upgrade "$(LIBEXECDIR)/apt-selective-upgrade"
	install -m 644 $(UNIT).service "$(SYSTEMDDIR)/$(UNIT).service"
	install -m 644 $(UNIT)-$(SCHEDULE).timer "$(SYSTEMDDIR)/$(UNIT).timer"
	if test -f "$(LEGACY_HOOK)"; then rm -f "$(LEGACY_HOOK)"; fi

.PHONY: check-schedule
check-schedule:
ifneq ($(SCHEDULE),daily)
ifneq ($(SCHEDULE),weekly)
	$(error SCHEDULE must be daily or weekly)
endif
endif
	@if test -e "$(LEGACY_HOOK)" && ! cmp -s legacy-selective-upgrades.conf "$(LEGACY_HOOK)"; then \
	    echo "Review locally modified $(LEGACY_HOOK) before installing." >&2; exit 1; \
	fi

uninstall-system: uninstall-unattended uninstall-solver

uninstall-solver:
	./apt-selective-pins --remove "$(PINFILE)"
	rm -f "$(LIBEXECDIR)/apt-selective-pins" "$(UUPLUGIN)"
	rm -f "$(LIBEXECDIR)/apt-selective-nightly" "$(SOLVERDIR)/selective-upgrade-nightly"
	rm -f "$(APTCONFDIR)/90selective-upgrade" "$(SOLVERDIR)/selective-upgrade" \
	    "$(SOLVERDIR)/selective-upgrade-targets" "$(DESTDIR)/etc/apt/apt-selective-upgrade.conf"

uninstall-unattended:
	rm -f "$(SYSTEMDDIR)/$(UNIT).service" "$(SYSTEMDDIR)/$(UNIT).timer"
	rm -f "$(LIBEXECDIR)/apt-selective-upgrade"
