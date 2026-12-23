"""The growth check of the timing tests tells a linear operation from a quadratic one."""

from __future__ import annotations

import re

import pytest

from tests.support.timing import assert_scales_linearly


def _words(size: int) -> str:
    return "curl " * (size // 5)


def test_a_linear_operation_passes_and_its_result_is_returned() -> None:
    linear = re.compile(r"curl")

    masked = assert_scales_linearly(lambda text: linear.sub("***", text), _words, large=200_000)

    assert masked == "*** " * 40_000


def test_a_pattern_that_reads_the_rest_of_the_text_from_every_match_fails() -> None:
    # What the masking tests guard against: every "curl" looks for something
    # that is not there to the end of the text.
    quadratic = re.compile(r"curl.*?--never-there")

    with pytest.raises(AssertionError, match="linear growth allows 24 times"):
        assert_scales_linearly(quadratic.search, _words, large=40_000)
