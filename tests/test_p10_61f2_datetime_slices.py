"""P10.61F2: timestamps converted in slices equal the conversion in one call."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from src import telemetry_presentation_batch as batch


@pytest.mark.parametrize("n", [0, 1, batch._DATETIME_SLICE, 2 * batch._DATETIME_SLICE + 3])
def test_sliced_conversion_is_exact(n):
    base = datetime(2026, 6, 1, 10, 0, 0, 123456)
    naive = [base + timedelta(microseconds=33367 * i) for i in range(n)]
    expected = np.array(naive, dtype="datetime64[us]").astype(np.int64)
    assert np.array_equal(batch._datetimes_to_us(naive), expected)
    aware = [t.replace(tzinfo=timezone.utc) for t in naive]
    assert np.array_equal(batch._datetimes_to_us(aware), expected)
    if n:
        with pytest.raises(batch._Unsupported):
            batch._datetimes_to_us([*naive, None])
