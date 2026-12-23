"""D15-2: a number in .env that isn't one names the setting, so data/logs/crashes.log says what to fix."""
from __future__ import annotations

import pytest

from basil.config import Settings


def test_a_bad_number_in_the_env_names_the_setting() -> None:
    with pytest.raises(ValueError, match="PORT in .env must be a whole number"):
        Settings.from_env({"BASIL_PORT": "87 65"})
    with pytest.raises(ValueError, match="DAILY_BUDGET_USD in .env must be a number"):
        Settings.from_env({"BASIL_DAILY_BUDGET_USD": "two"})
