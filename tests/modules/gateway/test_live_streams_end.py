"""A console page that stays open must not hold up the shutdown: it took 5 s and printed two pages of red text."""
from __future__ import annotations

import asyncio

import pytest

from modules.gateway import readiness


@pytest.fixture(autouse=True)
def _idle():
    readiness.mark_gateway_idle()
    yield
    readiness.mark_gateway_idle()


def test_an_endless_stream_ends_with_the_program() -> None:
    closed: list[bool] = []

    async def endless():
        try:
            yield 1
            await asyncio.sleep(60)
        finally:
            closed.append(True)

    async def listen() -> list[int]:
        got = []
        async for item in readiness.until_the_end(endless(), look_every_s=0.02):
            got.append(item)
            readiness.mark_gateway_stopping()
        return got

    assert asyncio.run(asyncio.wait_for(listen(), 2.0)) == [1] and closed == [True]


def test_a_short_stream_passes_unchanged() -> None:
    async def three():
        for number in range(3):
            yield number
            await asyncio.sleep(0.03)

    async def listen() -> list[int]:
        return [item async for item in readiness.until_the_end(three(), look_every_s=0.01)]

    assert asyncio.run(listen()) == [0, 1, 2]


def test_a_listener_that_leaves_closes_the_stream() -> None:
    closed: list[bool] = []

    async def endless():
        try:
            while True:
                yield 1
                await asyncio.sleep(0.01)
        finally:
            closed.append(True)

    async def leave() -> None:
        async def listen() -> None:
            async for _ in readiness.until_the_end(endless()):
                pass

        task = asyncio.create_task(listen())
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(leave())
    assert closed == [True]


def test_ctrl_c_tells_the_streams_first() -> None:
    import uvicorn

    from scripts.run_robot import RobotServer

    server = RobotServer(uvicorn.Config(lambda: None))
    server.handle_exit(2, None)
    assert readiness.is_gateway_stopping() and server.should_exit
