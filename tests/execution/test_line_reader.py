"""Line splitting of child-process output without a line-length limit."""

from __future__ import annotations

import asyncio

import pytest

from bionodulo.execution.line_reader import LineSplitter, iter_lines


def _split(chunks: list[bytes], **kwargs: int) -> list[str]:
    splitter = LineSplitter(**kwargs)
    lines: list[str] = []
    for chunk in chunks:
        lines.extend(splitter.feed(chunk))
    lines.extend(splitter.finish())
    return lines


async def _read_all(data: bytes, *, chunk_size: int, **kwargs: int) -> list[str]:
    stream = asyncio.StreamReader()
    stream.feed_data(data)
    stream.feed_eof()
    return [line async for line in iter_lines(stream, chunk_size=chunk_size, **kwargs)]


@pytest.mark.asyncio
async def test_a_200_kb_line_is_one_line() -> None:
    line = "x" * (200 * 1024)

    lines = await _read_all(f"{line}\nnext\n".encode(), chunk_size=64 * 1024)

    assert lines == [line, "next"]


@pytest.mark.asyncio
async def test_carriage_return_progress_is_split_into_frames() -> None:
    frames = "".join(f"\r{percent:3d}%" for percent in range(0, 101, 25))

    lines = await _read_all(f"start\n{frames}\ndone".encode(), chunk_size=7)

    assert lines == ["start", "", "  0%", " 25%", " 50%", " 75%", "100%", "done"]


@pytest.mark.parametrize("chunk_size", [1, 2, 3, 64 * 1024])
@pytest.mark.asyncio
async def test_crlf_is_one_terminator_wherever_the_chunks_split(chunk_size: int) -> None:
    lines = await _read_all(b"one\r\ntwo\r\n\r\nfour\r", chunk_size=chunk_size)

    assert lines == ["one", "two", "", "four"]


def test_a_crlf_split_across_chunks_ends_one_line() -> None:
    assert _split([b"one\r", b"\ntwo\r", b"three"]) == ["one", "two", "three"]


def test_a_character_split_across_chunks_is_decoded_whole() -> None:
    encoded = "naïve café ünïcode\n".encode()

    assert _split([encoded[index:index + 1] for index in range(len(encoded))]) == ["naïve café ünïcode"]


def test_invalid_utf8_is_replaced_not_fatal() -> None:
    assert _split([b"ok\xff\xfe\n", b"\xe2\x82"]) == ["ok��", "�"]


def test_unterminated_tail_is_yielded_at_eof_and_empty_stream_yields_nothing() -> None:
    assert _split([b"a\nb"]) == ["a", "b"]
    assert _split([b"a\n"]) == ["a"]
    assert _split([]) == []


def test_max_line_chars_cuts_long_lines_and_counts_what_was_left_out() -> None:
    lines = _split([b"x" * 10, b"y" * 10, b"\nshort\n", b"z" * 25], max_line_chars=8)

    assert lines == [
        "xxxxxxxx [... 12 more characters]",
        "short",
        "zzzzzzzz [... 17 more characters]",
    ]


def test_max_line_chars_must_be_positive() -> None:
    with pytest.raises(ValueError):
        LineSplitter(max_line_chars=0)
