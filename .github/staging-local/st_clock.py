"""Ends pytest between two tests before the job's limit, so that what ran keeps its results, and writes how far each file came."""
import json, os, pathlib, sys, time
_st = pathlib.Path(os.environ["RUNNER_TEMP"], "st")
_end = int((_st / "job.begin").read_text()) + 60 * 43
_was = os.environ.pop("ST_PYTHONPATH", "")
del os.environ["PYTHONPATH"]            # only this file needed it, not what the tests start
if _was:
    os.environ["PYTHONPATH"] = _was
    sys.path[1:1] = [p for p in _was.split(os.pathsep) if p not in sys.path]
_all, _done, _s = {}, {}, {}


def pytest_collection_finish(session):
    for i in session.items:
        f = i.nodeid.split("::")[0]
        _all[f] = _all.get(f, 0) + 1


def pytest_runtest_logreport(report):
    f = report.nodeid.split("::")[0]
    _s[f] = _s.get(f, 0) + report.duration
    _done[f] = _done.get(f, 0) + (report.when == "teardown")


def pytest_runtest_teardown(item, nextitem):
    if nextitem is not None and time.time() > _end:
        item.session.shouldstop = "out of time"


def pytest_sessionfinish(session):
    if str(session.shouldstop) == "out of time":
        with open(_st / "late.jsonl", "a") as f:
            f.write(json.dumps({k: [round(_s.get(k, 0), 1), _done.get(k, 0), n] for k, n in _all.items()}) + "\n")
