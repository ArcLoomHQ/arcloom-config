"""Offline release acceptance. A synthetic reviewer approves only the expected sample."""

from pathlib import Path
import tempfile

from arcloom.contracts import Task
from arcloom_config.releases import Conflict
from harness_desk import desk, experiment


def check():
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "order.sqlite"
        builder, reviewer = desk(path), desk(path)
        task = Task("sample", "Where is ORD-1001?")
        parent = builder.current()["id"]
        with builder.lease() as (_, old):
            search = builder.optimize(parent)
            reviews = builder.state()["reviews"]
            assert len(reviews) == search["tested"] == 2
            best, = [row for row in reviews if row["id"] == search["best"]]
            desired = reviewer.catalog.select("verified", "1", retry="once")
            assert best["definition"] == desired
            score = best["score"]
            assert (score["before"], score["after"], score["regressions"]) == (1, 3, 0)
            print("validation", score["before"], score["after"], score["total"])
            assert builder.current()["id"] == parent
            accepted = reviewer.publish(best["id"], approve=lambda key: key == best["id"])
            original = old.profile.build().run(task)
            new_record, new_result = builder.run(task)
            assert original.answer == new_result.answer == "Order ORD-1001 is in transit."
            print("pinned", original.steps, new_result.steps, new_record["generation"])
            # Keep the held-out comparison outside authoring, search and approval.
            with reviewer.lease() as (_, new):
                run = experiment(old.profile, new.profile)
                choice = run.propose("new")
                assert choice.accepted
                frozen = run.finalize()
                baseline = sum(row["passed"] for row in frozen["baseline_test"])
                print("held-out", baseline, frozen["summary"]["passed"])
                assert (baseline, frozen["summary"]["passed"]) == (0, 1)

        reopened = desk(path)
        prior = reopened.state()["history"][-1]
        restored = reopened.restore(accepted["id"], parent, approve=lambda key: key == prior["restore"])
        assert restored["generation"] == 3 and restored["id"] != parent
        assert restored["lock"] == builder.current()["lock"]
        assert reopened.state()["history"][0]["fingerprint"] == prior["fingerprint"]
        try:
            reviewer.publish(best["id"], approve=lambda _: True)
        except Conflict:
            print("restored", restored["generation"], "stale rejected")
        else:
            raise AssertionError("A stale approval cannot be used twice")


if __name__ == "__main__":
    check()
