import pytest
from fakes import Counter, Doubler, Every, Recorder, RunningSum, StaleRecorder

from zonkey.core import Binding, Part, WiringError, check, wire
from zonkey.core.graph import wiring_table


def problems_of(parts: list) -> list[str]:
    with pytest.raises(WiringError) as e:
        check(parts)
    return e.value.problems


def test_unlisted_ports_use_channels_named_after_them() -> None:
    wp = wire("double", Doubler())
    assert wp.inputs == {"x": Binding("x")}
    assert wp.outputs == {"y": "y"}


def test_mapped_ports_prev_and_max_age() -> None:
    wp = wire("rec", StaleRecorder(), inputs={"value": "prev:n"}, max_age_ms={"value": 300})
    assert wp.inputs == {"value": Binding("n", prev=True, max_age_s=0.3)}


def test_valid_car_passes_with_no_warnings() -> None:
    parts = [
        wire("count", Counter()),
        wire("double", Doubler(), inputs={"x": "n"}),
        wire("rec", Recorder(), inputs={"value": "y"}),
    ]
    assert check(parts) == []


def test_unknown_ports() -> None:
    with pytest.raises(WiringError) as e:
        wire("double", Doubler(), inputs={"z": "n"}, outputs={"w": "out"}, where="car.yml:3")
    assert e.value.problems == [
        "car.yml:3: part 'double': unknown input port 'z' (ports: x)",
        "car.yml:3: part 'double': unknown output port 'w' (ports: y)",
    ]


def test_max_age_needs_a_port_that_accepts_stale() -> None:
    with pytest.raises(WiringError, match="doesn't accept Stale"):
        wire("rec", Recorder(), inputs={"value": "n"}, max_age_ms={"value": 100})


def test_input_with_no_writer() -> None:
    assert problems_of([wire("double", Doubler())]) == [
        "part 'double': input 'x' reads channel 'x', which no part writes"
    ]


def test_input_written_only_by_a_later_part() -> None:
    problems = problems_of([wire("double", Doubler(), inputs={"x": "n"}), wire("count", Counter())])
    assert len(problems) == 1
    assert "written by 'count', which runs later" in problems[0]
    assert "read 'prev:n'" in problems[0]


def test_part_reading_its_own_output_needs_prev() -> None:
    parts = [wire("count", Counter()), wire("sum", RunningSum(), inputs={"x": "n", "last": "y"})]
    assert "written by itself" in problems_of(parts)[0]

    parts = [
        wire("count", Counter()),
        wire("sum", RunningSum(), inputs={"x": "n", "last": "prev:y"}),
    ]
    assert check(parts) == []


def test_prev_input_needs_a_default() -> None:
    parts = [wire("count", Counter()), wire("double", Doubler(), inputs={"x": "prev:n"})]
    assert "has no value on the first tick" in problems_of(parts)[0]


def test_two_writers_of_one_channel() -> None:
    parts = [
        wire("a", Counter()),
        wire("b", Every(2)),
        wire("rec", Recorder(), inputs={"value": "n"}),
    ]
    assert problems_of(parts) == [
        "part 'b': channel 'n' is written by more than one part ('a.n', 'b.n')"
    ]


def test_type_mismatch() -> None:
    class WantsStr(Part):
        def step(self, n: str) -> None:
            pass

    problems = problems_of([wire("count", Counter()), wire("s", WantsStr())])
    assert problems == [
        "part 's': input 'n' expects str, but channel 'n' carries int (from 'count.n')"
    ]


def test_duplicate_names() -> None:
    parts = [wire("x", Counter()), wire("x", Doubler(), inputs={"x": "n"})]
    assert "duplicate part name" in problems_of(parts)[0]


def test_all_problems_are_reported_together() -> None:
    parts = [wire("double", Doubler()), wire("double", Doubler())]
    assert len(problems_of(parts)) >= 3


def test_unread_output_is_a_warning() -> None:
    assert check([wire("count", Counter())]) == [
        "part 'count': output 'n' writes channel 'n', which no part reads"
    ]


def test_wiring_table() -> None:
    parts = [
        wire("count", Counter()),
        wire("rec", StaleRecorder(), inputs={"value": "n"}, max_age_ms={"value": 250}),
    ]
    table = wiring_table(parts)
    assert "count  Counter" in table
    assert "value ← n (max 250 ms)" in table
    assert "n → n" in table


def test_unconnected_inputs_need_a_default() -> None:
    wp = wire("sum", RunningSum(), inputs={"x": "n", "last": None})
    assert wp.inputs["last"] == Binding(None)
    assert check([wire("count", Counter()), wp]) == [
        "part 'sum': output 'y' writes channel 'y', which no part reads"
    ]
    assert "(unconnected)" in wiring_table([wp])

    with pytest.raises(WiringError, match="input 'x' is unconnected, so it needs a default"):
        wire("double", Doubler(), inputs={"x": None})
