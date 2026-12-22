# The editor: a local code viewer and editor on 127.0.0.1. See GUIDELINES.md.
# make venv once, then make run: it uses the editor's venv by itself (or the active venv).

# Machine-local choices (venv places, lock exemptions) go in local.mk, git-ignored; it may set any variable below.
-include local.mk

VENV ?= $(CURDIR)/.venv
# The plugins' own packages live in a venv of their own; a plugin runs them as a separate process (see docs/plugins.md).
PLUGINS_VENV ?= $(CURDIR)/.venv-plugins
# Packages exempt from the two-week rule when locking, as name=date pairs (e.g. set in local.mk to follow a pin
# another project already runs).
LOCK_EXEMPT ?=
# Portable across macOS and Linux: dates from Python (on PATH, as uv needs it anyway), SHA-256 from sha256sum or shasum.
TWO_WEEKS_AGO := $(shell python3 -c 'import datetime; print(datetime.date.today() - datetime.timedelta(days=14))')
SHA256 := $(shell command -v sha256sum >/dev/null 2>&1 && echo sha256sum || echo shasum -a 256)
# The licence texts of the vendored code, from the same npm packages (static/vendor/licenses).
LICENSES := codemirror@5.65.16/LICENSE:codemirror-LICENSE.txt mermaid@12.4.1/LICENSE:mermaid-LICENSE.txt \
	mermaid@12.4.1/THIRD_PARTY_NOTICES:mermaid-THIRD_PARTY_NOTICES.txt \
	@xterm/xterm@5.5.0/LICENSE:xterm-LICENSE.txt @xterm/addon-fit@0.10.0/LICENSE:addon-fit-LICENSE.txt \
	@xterm/addon-canvas@0.6.0/LICENSE:addon-canvas-LICENSE.txt
PID_FILE := .editor.pid
LOG_FILE := editor.log
CM := https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16
# Mermaid for the Markdown preview: 12.4.1 is the npm tarball's dist/mermaid.min.js (checked against the registry hash).
MERMAID := https://cdn.jsdelivr.net/npm/mermaid@12.4.1/dist/mermaid.min.js
# xterm.js for the terminal tab (MIT), npm UMD builds via jsDelivr: the terminal itself and the fit addon.
XTERM := https://cdn.jsdelivr.net/npm/@xterm/xterm@5.5.0
XTERM_FIT := https://cdn.jsdelivr.net/npm/@xterm/addon-fit@0.10.0
XTERM_CANVAS := https://cdn.jsdelivr.net/npm/@xterm/addon-canvas@0.6.0
# Fonts (Fontsource on jsDelivr, latin subset): package@version and weights. Checked against jsDelivr's
# published SHA-256 when added; licences in $(VENDOR)/fonts.
FONTSOURCE := https://cdn.jsdelivr.net/npm/@fontsource
FONTS := jetbrains-mono@5.3.0:400,700 ibm-plex-mono@5.3.0:400,700 source-code-pro@5.3.1:400,700 \
	ubuntu-mono@5.3.0:400,700 cascadia-code@5.3.0:400,700 vt323@5.3.0:400 selawik@5.2.1:300,400,600
VENDOR := static/vendor
# Downloaded once by `make vendor`; nothing loads from the internet at run time. Themes: the editor's colour schemes
# (Worktree → Appearance), checked against cdnjs's SRI hashes when added.
VENDOR_FILES := \
	codemirror.min.js codemirror.min.css addon/mode/simple.min.js \
	addon/fold/foldcode.min.js addon/fold/foldgutter.min.js addon/fold/foldgutter.css \
	addon/fold/brace-fold.min.js addon/fold/comment-fold.min.js addon/fold/indent-fold.min.js \
	addon/fold/markdown-fold.min.js addon/fold/xml-fold.min.js \
	addon/dialog/dialog.min.js addon/dialog/dialog.css \
	addon/search/search.min.js addon/search/searchcursor.min.js addon/search/jump-to-line.min.js \
	addon/search/matchesonscrollbar.min.js addon/search/matchesonscrollbar.css addon/search/match-highlighter.min.js \
	addon/edit/matchbrackets.min.js addon/edit/closebrackets.min.js addon/edit/closetag.min.js addon/edit/continuelist.min.js \
	addon/comment/comment.min.js addon/comment/continuecomment.min.js \
	addon/selection/active-line.min.js addon/display/placeholder.min.js addon/display/fullscreen.min.js addon/display/fullscreen.css \
	addon/hint/show-hint.min.js addon/hint/show-hint.css addon/hint/anyword-hint.min.js \
	theme/material-darker.min.css theme/eclipse.min.css theme/idea.min.css theme/neat.min.css \
	theme/elegant.min.css theme/solarized.min.css theme/duotone-light.min.css theme/base16-light.min.css \
	theme/dracula.min.css theme/monokai.min.css theme/nord.min.css theme/darcula.min.css \
	theme/gruvbox-dark.min.css theme/oceanic-next.min.css theme/ayu-dark.min.css \
	theme/tomorrow-night-eighties.min.css \
	mode/python/python.min.js mode/javascript/javascript.min.js mode/xml/xml.min.js mode/yaml/yaml.min.js \
	mode/markdown/markdown.min.js mode/shell/shell.min.js mode/css/css.min.js mode/sql/sql.min.js \
	mode/dockerfile/dockerfile.min.js mode/toml/toml.min.js \
	mode/perl/perl.min.js mode/clike/clike.min.js mode/go/go.min.js mode/rust/rust.min.js mode/ruby/ruby.min.js \
	mode/lua/lua.min.js mode/htmlmixed/htmlmixed.min.js mode/php/php.min.js mode/properties/properties.min.js \
	mode/nginx/nginx.min.js mode/diff/diff.min.js mode/jinja2/jinja2.min.js mode/groovy/groovy.min.js \
	mode/protobuf/protobuf.min.js mode/powershell/powershell.min.js mode/cmake/cmake.min.js mode/swift/swift.min.js \
	mode/r/r.min.js mode/haskell/haskell.min.js mode/erlang/erlang.min.js mode/clojure/clojure.min.js

# The tarball for sharing (make dist). The one version lives in editor/__init__.py (__version__, SEMVER).
VERSION := $(shell sed -n 's/^__version__ = "\(.*\)"/\1/p' editor/__init__.py)
DIST_DIR := lgp7-ide-$(VERSION)
DIST_TAR := $(DIST_DIR).tar.gz
# Never in the tarball: git's data and every git-ignored runtime or local file (keep in step with .gitignore).
DIST_EXCLUDES := $(foreach name,.git .venv .venv-plugins __pycache__ '*.pyc' .mcp-token .editor.pid editor.log settings.user.toml lgp7-ide.db local.mk note.txt .dist-staging $(DIST_TAR),--exclude=$(name) --exclude=./$(name))

.PHONY: help mcp-token mcp-token-new mcp-config check-requirements tests lock venv plugins-lock plugins-venv vendor vendor-check dist serve run stop status logs test

help: ## List the targets
	@grep -hE '^[a-z-]+:.*##' Makefile | sed 's/:.*## / — /'

lock: ## Pin the editor's packages with hashes: requirements.in -> requirements.txt (releases 2+ weeks old)
	uv pip compile requirements.in --generate-hashes --python-version 3.11 \
		--exclude-newer "$(TWO_WEEKS_AGO)" -o requirements.txt

venv: ## Create the venv (or bring it up to date) and install the pinned packages, hashes checked (uv)
	uv venv --allow-existing --python ">=3.11" $(VENV)
	VIRTUAL_ENV=$(VENV) uv pip sync --require-hashes requirements.txt
	@echo "Ready: make run (it uses $(VENV) by itself)"

plugins-lock: ## Pin the plugins' packages with hashes: plugins/requirements.in -> plugins/requirements.txt (releases 2+ weeks old)
	uv pip compile plugins/requirements.in --generate-hashes --python-version 3.11 \
		--exclude-newer "$(TWO_WEEKS_AGO)" $(foreach package,$(LOCK_EXEMPT),--exclude-newer-package "$(package)") \
		-o plugins/requirements.txt

plugins-venv: ## Create the plugins' venv and install their pinned packages, hashes checked
	uv venv --allow-existing --python ">=3.11" $(PLUGINS_VENV)
	VIRTUAL_ENV=$(PLUGINS_VENV) uv pip install --require-hashes -r plugins/requirements.txt
	@echo "Plugins' Python: $(PLUGINS_VENV)/bin/python (set as python in [plugins.sql] of settings.user.toml)"

vendor: ## Download CodeMirror, Mermaid and the fonts into static/vendor and record their checksums
	@mkdir -p $(VENDOR)/fonts
	@for file in $(VENDOR_FILES); do curl -fsSL --proto '=https' "$(CM)/$$file" -o "$(VENDOR)/$$(basename $$file)" || exit 1; done
	@curl -fsSL --proto '=https' "$(MERMAID)" -o "$(VENDOR)/mermaid.min.js"
	@curl -fsSL --proto '=https' "$(XTERM)/lib/xterm.js" -o "$(VENDOR)/xterm.js"
	@curl -fsSL --proto '=https' "$(XTERM)/css/xterm.css" -o "$(VENDOR)/xterm.css"
	@curl -fsSL --proto '=https' "$(XTERM_FIT)/lib/addon-fit.js" -o "$(VENDOR)/addon-fit.js"
	@curl -fsSL --proto '=https' "$(XTERM_CANVAS)/lib/addon-canvas.js" -o "$(VENDOR)/addon-canvas.js"
	@for font in $(FONTS); do package=$${font%%:*}; name=$${package%@*}; \
		curl -fsSL --proto '=https' "$(FONTSOURCE)/$$package/LICENSE" -o "$(VENDOR)/fonts/LICENSE-$$name.txt" || exit 1; \
		for weight in $$(echo $${font#*:} | tr , ' '); do \
			curl -fsSL --proto '=https' "$(FONTSOURCE)/$$package/files/$$name-latin-$$weight-normal.woff2" \
				-o "$(VENDOR)/fonts/$$name-$$weight.woff2" || exit 1; \
		done; done
	@mkdir -p $(VENDOR)/licenses
	@for item in $(LICENSES); do curl -fsSL --proto '=https' "https://cdn.jsdelivr.net/npm/$${item%%:*}" -o "$(VENDOR)/licenses/$${item#*:}" || exit 1; done
	@cd $(VENDOR) && $(SHA256) *.js *.css fonts/*.woff2 > SHA256SUMS
	@echo "Vendored $(words $(VENDOR_FILES)) CodeMirror files, Mermaid and $(words $(FONTS)) fonts; checksums in $(VENDOR)/SHA256SUMS"

vendor-check: ## Check the vendored files against their checksums
	@cd $(VENDOR) && $(SHA256) -c --quiet SHA256SUMS

dist: vendor-check ## Tar the editor for sharing: lgp7-ide-0.8.tar.gz, a folder with no local or secret files inside
	@rm -rf .dist-staging && mkdir -p .dist-staging/$(DIST_DIR)
	@tar -cf - $(DIST_EXCLUDES) . | tar -xf - -C .dist-staging/$(DIST_DIR)
	@tar -czf $(DIST_TAR) -C .dist-staging $(DIST_DIR)
	@rm -rf .dist-staging
	@echo "Made $(DIST_TAR): $$(tar -tzf $(DIST_TAR) | wc -l) files, $$(du -h $(DIST_TAR) | cut -f1)"
	@tar -tzf $(DIST_TAR) | grep -E '\.git/|\.venv|__pycache__|\.pyc$$|\.mcp-token|\.editor\.pid|editor\.log|settings\.user\.toml|local\.mk' \
		&& { echo "LEAK: a local or secret file is in $(DIST_TAR)"; exit 1; } || echo "Checked: no local or secret files inside"

# The Python the editor runs with: the active venv's, else the editor's venv (make venv).
PYTHON := $(if $(VIRTUAL_ENV),python,$(VENV)/bin/python)

serve: vendor-check ## Start the editor in the background, no browser window — remote use: open the printed URL from another machine
	@test -x "$$(command -v $(PYTHON))" || { echo "No venv: run make venv first"; exit 1; }
	@test ! -f $(PID_FILE) || { echo "Already running (pid $$(cat $(PID_FILE))); make stop first"; exit 1; }
	@nohup $(PYTHON) -m editor >> $(LOG_FILE) 2>&1 & echo $$! > $(PID_FILE)
	@$(PYTHON) -m editor.browser --no-open || { kill $$(cat $(PID_FILE)) 2>/dev/null; rm -f $(PID_FILE); tail -5 $(LOG_FILE); exit 1; }
	@sleep 0.5; kill -0 $$(cat $(PID_FILE)) 2>/dev/null || { rm -f $(PID_FILE); echo "The editor stopped: is the port taken by another one?"; tail -3 $(LOG_FILE); exit 1; }

run: serve ## Start the editor and open it as its own window when Chromium/Chrome is installed (NO_BROWSER=1 to not open it)
	@$(PYTHON) -m editor.browser $(if $(NO_BROWSER),--no-open)

stop: ## Stop the editor
	@test -f $(PID_FILE) || { echo "Not running"; exit 0; }
	@kill $$(cat $(PID_FILE)) 2>/dev/null || true
	@rm -f $(PID_FILE)
	@echo "Stopped"

status: ## Say whether the editor runs
	@test -f $(PID_FILE) && kill -0 $$(cat $(PID_FILE)) 2>/dev/null && echo "Running (pid $$(cat $(PID_FILE)))" || echo "Not running"

logs: ## Follow the log
	@tail -f $(LOG_FILE)

mcp-token: ## Print the MCP token (made when missing)
	@$(PYTHON) -m editor.mcp_token

mcp-token-new: ## Replace the MCP token with a new one (restart the editor, update every client)
	@$(PYTHON) -m editor.mcp_token --new

mcp-config: ## Print an MCP client configuration (JSON) with the URL and the token filled in
	@$(PYTHON) -m editor.mcp_token --config

check-requirements: ## Check what the editor and its plugins need on this machine, and report (changes nothing)
	@python3 -m editor.requirements_check --venv "$(VENV)" --plugins-venv "$(PLUGINS_VENV)"

tests: test ## Same as test

test: ## Run the tests (plugin tests needing the plugins' venv skip without it)
	EDITOR_PLUGINS_VENV="$(PLUGINS_VENV)" $(PYTHON) -m unittest discover -s tests -t . -v

walkthrough: ## Re-take the walkthrough screenshots into walkthrough/ (walkthrough/shoot.py; needs Chromium/Chrome)
	@$(PYTHON) walkthrough/shoot.py
