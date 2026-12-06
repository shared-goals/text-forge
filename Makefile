# text-forge Makefile
#
# Development tools for text-forge contributors.
#
# Content repos use their own Makefile + the text-forge CLI commands
# (whattodo is the reference content repo); see README.md.

SHELL := /bin/bash

TEXT_FORGE_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))

# Tooling
UV := uv --project $(TEXT_FORGE_DIR)
UV_RUN := $(UV) run
PYTHON := $(UV_RUN) python

.PHONY: help install format test clean info release
.DEFAULT_GOAL := help

help: ## Show available make targets
	@awk 'BEGIN {FS = ":.*?## "}; \
		/^##@/ { printf "\n%s\n", substr($$0, 5); next } \
		/^[a-zA-Z0-9_-]+:.*?##/ { \
			n = split($$2, parts, " \| "); \
			printf "  make %-12s %s\n", $$1, parts[1]; \
			for (i = 2; i <= n; i++) printf "%20s%s\n", "", parts[i]; \
		}' $(MAKEFILE_LIST)
	@echo ""
	@echo "Content repos (whattodo is the reference) use their own Makefile + text-forge CLI."

##@ Development

install: ## Sync Python dependencies (uv sync)
	@echo "==> Syncing dependencies via uv sync..."
	@$(UV) sync
	@echo "✓ Dependencies installed"

format: ## Run Ruff check --fix and Ruff format
	@echo "==> Running Ruff fix and format..."
	@$(UV_RUN) ruff check --fix $(TEXT_FORGE_DIR)
	@$(UV_RUN) ruff format $(TEXT_FORGE_DIR)
	@echo "✓ Code formatted"

test: ## Full pytest suite (fixtures in tests/; includes the editor i18n consistency test)
	@echo "==> Running the test suite..."
	@$(PYTHON) -m pytest
	@echo "✓ Tests passed"

clean: ## Remove test artifacts and Python caches
	@echo "==> Cleaning test artifacts and caches..."
	@rm -rf tests/fixtures/build
	@find $(TEXT_FORGE_DIR) -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	@find $(TEXT_FORGE_DIR) -type d -name .pytest_cache -exec rm -rf {} + 2>/dev/null || true
	@echo "✓ Cleaned"

info: ## Show project paths
	@echo "text-forge paths:"
	@echo "  TEXT_FORGE_DIR: $(TEXT_FORGE_DIR)"
	@echo "  Tests:          tests/"
	@echo "  Fixtures:       tests/fixtures/"

##@ Release

release: ## Tag and push release (triggers PyPI publish via CI/CD)
	@echo "==> Creating release..."
	@CURRENT=$$(grep '^version = ' pyproject.toml | cut -d'"' -f2); \
	if [ -z "$$CURRENT" ]; then \
		echo "Error: Could not extract version from pyproject.toml"; \
		exit 1; \
	fi; \
	echo "Current version: $$CURRENT"; \
	echo "Bump type? [patch/minor/major] (default: patch)"; \
	read BUMP; \
	BUMP=$${BUMP:-patch}; \
	IFS='.' read -r MAJOR MINOR PATCH <<< "$$CURRENT"; \
	case "$$BUMP" in \
		patch) NEW="$$MAJOR.$$MINOR.$$((PATCH + 1))" ;; \
		minor) NEW="$$MAJOR.$$((MINOR + 1)).0" ;; \
		major) NEW="$$((MAJOR + 1)).0.0" ;; \
		*) echo "Error: Invalid bump type. Use patch, minor, or major"; exit 1 ;; \
	esac; \
	echo "New version: $$NEW"; \
	sed -i.bak "s/^version = \"$$CURRENT\"/version = \"$$NEW\"/" pyproject.toml && rm pyproject.toml.bak; \
	$(UV) lock; \
	echo "Commit message (default: chore: bump version to v$$NEW). Press Ctrl+C to cancel."; \
	read -r COMMIT_MESSAGE; \
	COMMIT_MESSAGE=$${COMMIT_MESSAGE:-chore: bump version to v$$NEW}; \
	git add -A; \
	git commit -m "$$COMMIT_MESSAGE"; \
	git tag -a "v$$NEW" -m "Release v$$NEW"; \
	git push origin main "v$$NEW"; \
	echo "✓ Released v$$NEW (CI/CD will publish to PyPI)"; \
	echo "→ Watch workflow: https://github.com/shared-goals/text-forge/actions"
