PLUGIN_NAME := decky-llm
DIST_DIR    := build/$(PLUGIN_NAME)
ZIP         := $(PLUGIN_NAME).zip

# Files and directories that go into the installable plugin.
PAYLOAD := dist main.py py_modules plugin.json package.json README.md LICENSE

.PHONY: help setup build test test-py test-js typecheck package clean deploy

help:
	@echo "make setup      Install JS and Python dev dependencies"
	@echo "make build      Bundle the frontend into dist/"
	@echo "make test       Run the Python and JavaScript test suites"
	@echo "make typecheck  Type-check the frontend without emitting"
	@echo "make package    Build and zip an installable plugin"
	@echo "make deploy     Copy the built plugin to a device over SSH"
	@echo "                (DECK_HOST=deck@steamdeck.local make deploy)"
	@echo "make clean      Remove build artefacts"

setup:
	pnpm install
	python3 -m pip install --user -e ".[dev]"

build:
	pnpm run build

typecheck:
	pnpm run typecheck

test: test-py test-js

test-py:
	python3 -m pytest

test-js:
	pnpm run test

package: build
	rm -rf $(DIST_DIR) $(ZIP)
	mkdir -p $(DIST_DIR)
	cp -r $(PAYLOAD) $(DIST_DIR)/
	find $(DIST_DIR) -name '__pycache__' -type d -prune -exec rm -rf {} +
	cd build && zip -r ../$(ZIP) $(PLUGIN_NAME) >/dev/null
	@echo "Built $(ZIP)"

deploy: package
	@test -n "$(DECK_HOST)" || (echo "Set DECK_HOST, e.g. DECK_HOST=deck@steamdeck.local" && exit 1)
	scp $(ZIP) $(DECK_HOST):/tmp/$(ZIP)
	@echo "Copied to $(DECK_HOST):/tmp/$(ZIP)."
	@echo "Install it from Decky's Developer -> Install Plugin from ZIP, or see docs/INSTALL.md."

clean:
	rm -rf build dist $(ZIP) .pytest_cache htmlcov .coverage
	find . -name '__pycache__' -type d -prune -exec rm -rf {} +
