"""Runs the app as its own process, like one Vercel instance. Used by test_redis.py."""
import json
import sys
from concurrent.futures import ThreadPoolExecutor

import app as app_module

task, count = sys.argv[1], int(sys.argv[2])


def visit(_):
    return app_module.app.test_client().post(
        "/api/commit", json={"url": "https://github.com/o/r"},
        environ_base={"REMOTE_ADDR": "1.1.1.1"}).status_code


def allowance(_):
    with app_module.app.app_context():
        return app_module.use_daily_allowance("analysis")


def analysis(address):
    with app_module.app.test_request_context(environ_base={"REMOTE_ADDR": address}):
        try:
            app_module.use_analysis_allowance()
            return True
        except app_module.UserError:
            return False


def one_visitor(_):
    return analysis("1.1.1.1")


def many_visitors(n):
    return analysis(f"2.2.2.{n}")


TASKS = {"visit": visit, "allowance": allowance, "one_visitor": one_visitor, "many_visitors": many_visitors}

sys.stdin.readline()  # wait until every instance is ready, so that they compete
with ThreadPoolExecutor(8) as pool:
    print(json.dumps(list(pool.map(TASKS[task], range(count)))))
