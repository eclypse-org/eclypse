from __future__ import annotations

from inspect import signature
from types import SimpleNamespace

import pytest

from eclypse.report.metrics import application as application_metric
from eclypse.workflow.event import (
    EclypseEvent,
    EventRole,
    after,
    every,
    get_default_events,
    once_at,
)
from eclypse.workflow.event import decorator as decorator_module
from eclypse.workflow.event.event import _application_fn
from eclypse.workflow.event.wrapper import EventWrapper
from eclypse.workflow.trigger import (
    CascadeTrigger,
    PeriodicCascadeTrigger,
    RandomCascadeTrigger,
    ScheduledCascadeTrigger,
)


class ConstantEvent(EclypseEvent):
    def __init__(self, name: str = "constant", **kwargs):
        super().__init__(name=name, **kwargs)

    def __call__(self, *_args, **_kwargs):
        return {"value": 1}


def test_scheduled_decorator_wrapper_and_defaults(
    sample_infrastructure, sample_application
):
    @every(
        steps=5,
        activates_on=["start", ("step", 2), ("start", 1.0), ("start", [1])],
        verbose=True,
        remote=True,
        role=EventRole.METRIC,
        report="csv",
    )
    def custom_metric():
        return {"ok": True}

    wrapped = custom_metric

    assert wrapped.name == "custom_metric"
    assert wrapped.is_post_event is True
    assert wrapped.report_types == ["csv"]
    assert wrapped.remote is True
    assert repr(wrapped) == "EclypseEventWrapper(name=custom_metric, remote=True)"
    assert any(isinstance(trigger, CascadeTrigger) for trigger in wrapped.triggers)
    assert any(
        isinstance(trigger, PeriodicCascadeTrigger) for trigger in wrapped.triggers
    )
    assert any(
        isinstance(trigger, ScheduledCascadeTrigger) for trigger in wrapped.triggers
    )
    assert any(
        isinstance(trigger, RandomCascadeTrigger) for trigger in wrapped.triggers
    )
    assert (
        sum(isinstance(trigger, PeriodicCascadeTrigger) for trigger in wrapped.triggers)
        == 2
    )

    @application_metric(name="app_metric")
    def app_metric(app, placement, infrastructure):
        return app.id, placement.application.id, infrastructure.id

    placement = SimpleNamespace(application=sample_application)
    flattened = _application_fn(
        app_metric, {"shop": placement}, sample_infrastructure, flatten=True
    )

    assert flattened == (("shop", "shop", "shop", "edge-cloud"),)

    default_events = get_default_events([ConstantEvent(name="start")])
    assert all(event.name != "start" for event in default_events)

    explicit_wrapper = EventWrapper(lambda: {"ok": True}, "plain", [])
    assert explicit_wrapper() == {"ok": True}
    timed_wrapper = EventWrapper(lambda: {"ok": True}, "timed", [], trigger_every_ms=10)
    assert len(timed_wrapper.triggers) == 1


def test_wrapper_validation_rejects_invalid_activation_shapes():
    with pytest.raises(ValueError, match="decorator must be applied"):
        every(steps=1)(None)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="steps"):
        every(steps=1.5)(lambda: None)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="steps"):
        every(steps=0)(lambda: None)
    with pytest.raises(TypeError, match="step"):
        after(step=1.5)(lambda: None)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="step"):
        after(step=-1)(lambda: None)
    with pytest.raises(TypeError, match="step"):
        once_at(step=1.5)(lambda: None)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="step"):
        once_at(step=-1)(lambda: None)
    with pytest.raises(ValueError, match="Invalid tuple format"):
        EventWrapper(lambda: None, "bad", [], activates_on=("step", "nope"))

    with pytest.raises(ValueError, match="Invalid activates_on type"):
        EventWrapper(
            lambda: None,
            "bad",
            [],
            activates_on={"step"},  # type: ignore[arg-type]
        )


def test_scheduling_decorators_create_expected_triggers():
    @every(steps=25, event_type="simulation")
    def heartbeat():
        return {"ok": True}

    @after(step=2)
    def delayed():
        return {"ok": True}

    @once_at(step=3, name="single")
    def once():
        return {"ok": True}

    assert heartbeat.type == "simulation"
    assert heartbeat.trigger_bucket.max_triggers > 1
    assert any(
        isinstance(trigger, PeriodicCascadeTrigger) for trigger in heartbeat.triggers
    )
    assert any(
        isinstance(trigger, ScheduledCascadeTrigger) for trigger in delayed.triggers
    )
    assert delayed.trigger_bucket.max_triggers == 1
    assert once.name == "single"
    assert once.trigger_bucket.max_triggers == 1
    assert any(
        isinstance(trigger, ScheduledCascadeTrigger) for trigger in once.triggers
    )


def test_scheduling_decorators_validate_step_arguments():
    with pytest.raises(ValueError, match="steps must be greater than or equal to 1"):
        every(steps=0)

    with pytest.raises(TypeError, match="step must be an integer"):
        after(step=1.5)  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="step must be greater than or equal to 0"):
        once_at(step=-1)

    @once_at(step=0)
    def immediate():
        return {"ok": True}

    assert any(isinstance(trigger, CascadeTrigger) for trigger in immediate.triggers)


def test_event_decorators_preserve_metadata():
    @every(steps=1)
    def on_step(event: str) -> int:
        """Run on each step."""

    @every(steps=1)
    class Scaled:
        """Return a scale."""

        def __init__(self, scale: float = 1.0):
            # clashes with the attributes of the event wrapping it
            self._name = self.type = "scaled-state"
            self.scale = scale

        def __call__(self):
            return self.scale

    @every(steps=1)
    class Native(EclypseEvent):
        """Return the event name."""

        def __init__(self, name: str, scale: float = 1.0):
            super().__init__(name)
            self.scale = scale

        def __call__(self):
            return self.name, self.scale

    assert (on_step.__name__, on_step.__doc__) == ("on_step", "Run on each step.")
    assert str(signature(on_step)) == "(event: 'str') -> 'int'"
    assert (Scaled.__name__, Scaled.__doc__) == ("Scaled", "Return a scale.")
    assert str(signature(Scaled)) == "(scale: 'float' = 1.0)"
    # the decorator already provides the name
    assert str(signature(Native)) == "(scale: 'float' = 1.0)"

    scaled = Scaled(scale=2.0)
    assert (scaled.name, scaled.type, scaled()) == ("scaled", None, 2.0)
    assert Native(scale=2.0)() == ("native", 2.0)


def test_event_decorators_cannot_be_stacked():
    def function():
        return None

    class Callable:
        def __call__(self):
            return None

    for decoratee in (function, Callable):
        with pytest.raises(TypeError, match="cannot be stacked"):
            every(steps=2, name="outer")(application_metric(decoratee))


def test_scheduling_decorators_do_not_expose_scheduled_helper():
    assert not hasattr(decorator_module, "_scheduled_event")
