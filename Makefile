SHELL := /bin/bash
CURRENT_DIR := $(shell dirname $(realpath $(lastword $(MAKEFILE_LIST))))

GREEN=`tput setaf 2`
RESET=`tput sgr0`

.PHONY: all
all: install

.PHONY: help
help: ## This help message
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}'

.PHONY: install
install: ## Create the virtualenv with the development tools
	@echo "$(GREEN)==> Install$(RESET)"
	uv sync

.PHONY: format
format: ## Format the Python code
	@echo "$(GREEN)==> Format$(RESET)"
	uv run ruff check --select I --fix src tests scripts
	uv run ruff format src tests scripts

.PHONY: lint
lint: ## Lint the Python code, the workflows and the action
	@echo "$(GREEN)==> Lint$(RESET)"
	uv run ruff check src tests scripts
	uv run ruff format --check src tests scripts
	uvx --from actionlint-py actionlint
	uvx zizmor --offline .

.PHONY: test
test: ## Run the tests (the sync tests need rclone on PATH)
	@echo "$(GREEN)==> Test$(RESET)"
	uv run pytest

.PHONY: update-rclone
update-rclone: ## Pin the latest rclone release (or VERSION=v1.x.y) in src/install_rclone.py
	@echo "$(GREEN)==> Update rclone$(RESET)"
	uv run python scripts/update_rclone.py $(VERSION)

.PHONY: release
release: ## Tag the next release: BUMP=patch|minor|major or VERSION=vX.Y.Z; dry run unless CONFIRM=yes
	@echo "$(GREEN)==> Release$(RESET)"
	uv run python scripts/release.py \
		$(if $(BUMP),--bump $(BUMP)) \
		$(if $(VERSION),--version $(VERSION)) \
		$(if $(filter yes,$(CONFIRM)),--confirm)

.PHONY: clean
clean: ## Remove the virtualenv and caches
	rm -rf .venv .pytest_cache .ruff_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
