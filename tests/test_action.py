"""Checks on ``action.yml`` that GitHub only enforces at release time."""

from pathlib import Path

import pytest
import yaml

ACTION = Path(__file__).parent.parent / "action.yml"


@pytest.fixture(scope="module")
def action() -> dict:
    """The parsed ``action.yml``."""
    return yaml.safe_load(ACTION.read_text(encoding="utf-8"))


def test_description_fits_the_marketplace(action):
    """GitHub refuses a release whose description is 125 characters or more."""
    assert 0 < len(action["description"]) < 125


@pytest.mark.parametrize("key", ["name", "description", "author"])
def test_metadata_is_set(action, key):
    assert action[key].strip()
