"""Synthetic order desk. Only the trusted host defines recipes, cases and grants."""

from contextlib import contextmanager
from dataclasses import replace
from importlib.metadata import version
import re

from arcloom import Managed, Profile, RunControl
from arcloom.contracts import Task, ToolCall
from arcloom.control import RunStopped
from arcloom.managed import Service
from arcloom.ports import Call, Driver, Finish, Value
from arcloom_config.builtins import retry as transient
from arcloom_config.catalog import Catalog, Choice, Preset, Setting
from arcloom_config.releases import Comparison, Releases
from arcloom_evals import Case, ControlPolicy, Evaluation
from arcloom_shipping import SHIPPING_PROFILE, ShippingModel, shipping_tool


SERVICE = "orders.read@1"
PATTERN = re.compile(r"\bORD-\d{4}\b", re.I)


def advance(view):
    if view.phase == "start":
        match = PATTERN.search(view.request)
        if not match:
            return Finish("Please provide an order ID such as ORD-1001.")
        return Call(SERVICE, match.group().upper(), "answer")
    return Finish(view.previous.text)


def lookup(run, code):
    match = PATTERN.search(run.task.request)
    if not match or code != match.group().upper():
        raise RunStopped("order_denied")
    read = run.call_tool(ToolCall("track_order", {"order_id": code}))
    if read.failure:
        raise RunStopped(read.failure.code)
    if not read.result["found"]:
        raise RunStopped("unknown_order")
    return Value("status", f"Order {code} is {read.result['status']}.")


def deliver(run, view, answer):
    if not PATTERN.search(run.task.request):
        return answer == "Please provide an order ID such as ORD-1001."
    return view.previous == Value("status", answer) and bool(run.state.history)


def controls():
    def authorize(kind, target):
        if kind == "service":
            return target == SERVICE
        if kind == "model":
            return target in ("mock-shipping@1", "mock-premature-reply@1")
        return kind == "tool" and target.name == "track_order"
    return RunControl(authorize=authorize)


def build_catalog():
    driver = Driver("order", "1", (SERVICE,), (), advance)
    bound = Managed(driver, [Service(SERVICE, lookup)], scope="sample", policy="read-v1", deliver=deliver)
    evidence = Profile("evidence", strategy=bound, tools=SHIPPING_PROFILE.tools)
    registry = {("profile", "shipping"): SHIPPING_PROFILE, ("profile", "evidence"): evidence,
                ("retry_policy", "transient"): transient}
    dependencies = {name: version(name) for name in ("arcloom-shipping", "arcloom-retry")}
    base = dict(schema=1, revision="orders-v1", requires=dependencies, access={"allow": ["track_order"]})
    retry = Setting("retry", "临时故障处理", (
        Choice("off", "直接返回失败", {}),
        Choice("once", "允许重试一次", {"retry_policy": "transient"}),
    ))
    return Catalog([
        Preset("standard", "1", "模型查单", dict(base, profile="shipping"), (retry,),
               "由离线模型决定何时查询，再根据工具结果回答。"),
        Preset("verified", "1", "证据查单", dict(base, profile="evidence"), (retry,),
               "由受管驱动读取订单，核对证据后直接交付，不请求模型。"),
    ], registry=registry)


def make_case(split, key, question, order, status, *, timeout=False, premature=False):
    class Environment:
        def profile(self, selected):
            model = ShippingModel(premature_reply=True) if premature and selected.model else selected.model
            return replace(selected, tools=(shipping_tool(timeout),), model=model)

    @contextmanager
    def fixture():
        yield Environment()

    def grade(env, result):
        observed = any(getattr(row, "tool", None) == "track_order" and row.result
                       and row.result.get("order_id") == order and row.result.get("status") == status
                       for row in result.state.history)
        answer = result.answer == f"Order {order} is {status}."
        return result.status == "completed" and observed and answer, {"observed": observed}

    return Case(Task(key, question), split, fixture, grade, revision="orders-1")


def experiment(before, after):
    cases = [
        make_case("dev", "dev", "Track ORD-1001", "ORD-1001", "in transit"),
        make_case("validation", "normal", "Check ORD-1002", "ORD-1002", "delivered"),
        make_case("validation", "timeout", "Where is ORD-1001?", "ORD-1001", "in transit", timeout=True),
        make_case("validation", "guess", "Check ORD-1001 now", "ORD-1001", "in transit", premature=True),
        make_case("test", "final", "Status for ORD-1002?", "ORD-1002", "delivered", timeout=True),
    ]
    return Evaluation(cases, {"old": before, "new": after}, baseline="old", domain="order-desk",
                      controls=ControlPolicy("desk-read-1", lambda task: controls()))


def evaluate(before, after):
    # Never call finalize() while searching or serving proposals.
    trial = experiment(before, after)
    decision = trial.propose("new")
    return Comparison(decision.dataset, *decision.validation, len(trial.search[0]), len(decision.regressions))


def desk(path):
    catalog = build_catalog()
    initial = catalog.select("standard", "1")
    search = [catalog.select("standard", "1", retry="once"),
              catalog.select("verified", "1", retry="once")]
    service = Releases(path, catalog, policy="orders-1", evaluate=evaluate,
                       candidates=search, control=controls, trial_control=controls)
    service.start(initial)
    return service


if __name__ == "__main__":
    from arcloom_config.studio import main
    main(desk, title="订单服务台", example="请查询 ORD-1001 的物流状态")
