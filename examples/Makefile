EXAMPLES_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
PROJECT_DIR := $(abspath $(EXAMPLES_DIR)/..)

DATASET_FILE ?= GCF-000001735.4.json
CACHE_DIR ?= /tmp/ivcap-cache
LOG_LEVEL ?= DEBUG

.PHONY: test-import

test-import:
	cd "$(PROJECT_DIR)" && CACHE_DIR="$(CACHE_DIR)" LOG_LEVEL="$(LOG_LEVEL)" poetry run python scripts/import-genome.py "$(EXAMPLES_DIR)/$(DATASET_FILE)"