DOCS_IMAGE := ivcap-genomics-docs
DOCS_DOCKER := docker run --rm -v "$(CURDIR):/project" -w /project/docs $(DOCS_IMAGE)

.PHONY: test lint format docs-image docs-build docs-serve docs-clean help

## test: run the unit tests
test:
	poetry run python -m pytest -q tests

## lint: run ruff checks
lint:
	poetry run ruff check src tests scripts

## format: run ruff format
format:
	poetry run ruff format src tests scripts

## docs-image: build the MkDocs Docker image
docs-image:
	docker build -t $(DOCS_IMAGE) docs/

## docs-build: build the documentation site in strict mode (requires docs-image)
docs-build:
	$(DOCS_DOCKER) build --strict

## docs-serve: preview the documentation at http://localhost:8000 (requires docs-image)
docs-serve:
	docker run --rm -p 8000:8000 -v "$(CURDIR):/project" -w /project/docs $(DOCS_IMAGE) serve --dev-addr=0.0.0.0:8000

## docs-clean: remove generated documentation site
docs-clean:
	rm -rf docs/site

## help: list available targets
help:
	@grep -E '^## ' $(MAKEFILE_LIST) | sed 's/^## //'