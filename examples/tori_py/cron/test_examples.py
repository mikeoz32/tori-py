from __future__ import annotations

import pytest
from tori_py_cron import TaskRunState

from examples.tori_py.cron.distributed_in_memory import run_distributed_demo
from examples.tori_py.cron.local import run_local_demo


@pytest.mark.asyncio
async def test_local_example_runs_and_projects_a_cron_lifecycle() -> None:
    state = await run_local_demo()

    assert state.task_calls >= 1
    assert state.requests
    states = {event.state for event in state.events}
    assert TaskRunState.STARTED in states
    assert TaskRunState.SUCCEEDED in states


@pytest.mark.asyncio
async def test_three_app_example_calls_worker_and_deduplicates_projection() -> None:
    state = await run_distributed_demo()

    assert state.reconciled_indexes == {"search"}
    assert any(
        event.state is TaskRunState.STARTED for event in state.projected_events.values()
    )
    succeeded = next(
        event
        for event in state.projected_events.values()
        if event.state is TaskRunState.SUCCEEDED
    )
    previous_count = len(state.projected_events)
    state.record(succeeded)
    assert len(state.projected_events) == previous_count
