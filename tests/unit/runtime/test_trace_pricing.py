from datetime import datetime, timezone

import pytest

from core.observability.trace import estimate_cost


@pytest.mark.parametrize(
    ("model", "at", "expected"),
    [
        ("deepseek-v4-flash", datetime(2026, 8, 19, 0, 59, tzinfo=timezone.utc), 6.05),
        ("deepseek-v4-flash", datetime(2026, 8, 19, 1, 0, tzinfo=timezone.utc), 12.1),
        ("deepseek-v4-flash", datetime(2026, 8, 19, 4, 0, tzinfo=timezone.utc), 6.05),
        ("deepseek-v4-pro", datetime(2026, 8, 19, 6, 0, tzinfo=timezone.utc), 36.3),
    ],
)
def test_estimate_cost_uses_model_and_beijing_peak_periods(
    model: str, at: datetime, expected: float
) -> None:
    # 1M 未命中输入 + 1M 缓存命中输入 + 1M 输出。
    assert estimate_cost(2_000_000, 1_000_000, 1_000_000, model=model, at=at) == expected