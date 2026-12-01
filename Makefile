PREFIX ?= $(HOME)/.local
BINDIR ?= $(PREFIX)/bin
DATADIR ?= $(PREFIX)/share/apt-selective-upgrade

SOLVERDIR = $(DESTDIR)/usr/lib/apt/solvers
LIBEXECDIR = $(DESTDIR)/usr/local/libexec
APTCONFDIR = $(DESTDIR)/etc/apt/apt.conf.d
SYSTEMDDIR = $(DESTDIR)/etc/systemd/system/apt-daily-upgrade.service.d

.DEFAULT_GOAL := help
.PHONY: help install link check install-system install-solver install-unattended uninstall-system uninstall-solver uninstall-unattended
help:
	@echo "make install              Install the user-local helper"
	@echo "make link                 Link the helper to this source checkout"
	@echo "make check                Run tests"
	@echo "sudo make install-solver  Enable native APT upgrade integration"
	@echo "sudo make install-unattended  Add the daily selective upgrade pass"
	@echo "sudo make install-system  Install both system integrations"
	@echo "sudo make uninstall-system  Remove both system integrations"
	@echo "Run sudo systemctl daemon-reload after changing unattended integration."

install:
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
install-system: install-solver install-unattended

install-solver:
	install -d "$(SOLVERDIR)" "$(APTCONFDIR)"
	install -m 755 selective-upgrade-solver "$(SOLVERDIR)/selective-upgrade"
	install -m 644 90selective-upgrade "$(APTCONFDIR)/90selective-upgrade"

install-unattended:
	install -d "$(LIBEXECDIR)" "$(SYSTEMDDIR)"
	install -m 755 apt-selective-upgrade "$(LIBEXECDIR)/apt-selective-upgrade"
	install -m 644 selective-upgrades.conf "$(SYSTEMDDIR)/selective-upgrades.conf"

uninstall-system: uninstall-solver uninstall-unattended

uninstall-solver:
	rm -f "$(APTCONFDIR)/90selective-upgrade" "$(SOLVERDIR)/selective-upgrade"

uninstall-unattended:
	rm -f "$(SYSTEMDDIR)/selective-upgrades.conf" "$(LIBEXECDIR)/apt-selective-upgrade"
