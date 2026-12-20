# Local equivalents of the CI jobs (.github/workflows/ci.yml).
SHELL := /bin/bash
# Needs: bash, shellcheck, bats, python3.

SHELL_FILES := src/gtnh src/gtnh-priv ct/gtnh.sh install/gtnh-install.sh \
               misc/gtnh-standalone.sh misc/gtnh-update-test.sh misc/prepare-publish.sh misc/install-shim.func \
               tools/migrate-discopanel.sh

.PHONY: all lint test test-bash test-python

all: lint test

lint:
	@for f in $(SHELL_FILES); do bash -n "$$f" || exit 1; done
	shellcheck -x -S warning src/gtnh src/gtnh-priv misc/gtnh-standalone.sh misc/gtnh-update-test.sh misc/prepare-publish.sh
	shellcheck -x -S error ct/gtnh.sh install/gtnh-install.sh misc/install-shim.func tools/migrate-discopanel.sh
	python3 -c "import ast; ast.parse(open('src/gtnh-web', encoding='utf-8').read())"
	@! git ls-files -z 2>/dev/null | xargs -0 grep -lI $$'\r' || { echo "CRLF line endings found"; exit 1; }

test: test-bash test-python

test-bash:
	bats tests/bats

test-python:
	@if [ -d tests/python ]; then python3 -m unittest discover -s tests/python -v; else echo "no tests/python yet"; fi
