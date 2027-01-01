"""The routing eval runs the production pipeline; check it with a scripted Ollama."""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from byon_bench.routing import run_cases

ROOT = Path(__file__).resolve().parents[2]


class _Planner(BaseHTTPRequestHandler):
    def log_message(self, *a: Any) -> None:
        pass

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        question = body["messages"][-1]["content"]
        if "service history" in question:
            plan = {
                "outcome": "tools",
                "steps": [{"tool": "service.get_history", "args": {"customer_id": "C1024"}}],
            }
        elif "C1024" in question:
            plan = {
                "outcome": "tools",
                "steps": [{"tool": "crm.get_customer", "args": {"customer_id": "C1024"}}],
            }
        elif "return policy" in question:
            plan = {
                "outcome": "tools",
                "steps": [{"tool": "knowledge.search", "args": {"query": "returns"}}],
            }
        elif "How many SUVs" in question:
            plan = {
                "outcome": "tools",
                "steps": [{"tool": "inventory.stock_summary", "args": {"body_type": "SUV"}}],
            }
        else:  # a wrong choice, to prove failures are reported
            plan = {
                "outcome": "tools",
                "steps": [{"tool": "inventory.search_vehicles", "args": {}}],
            }
        data = json.dumps({"message": {"content": json.dumps(plan)}, "done": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def test_routing_eval_scores_real_pipeline(tmp_path: Path) -> None:
    import yaml

    from byon.config.deployment import load_deployment

    spec = yaml.safe_load(
        "defaults: {role: sales_consultant, attributes: {dealership_id: D03}}\n"
        "cases:\n"
        "  - question: How many SUVs do we have?\n"
        "    expect: [{tool: inventory.stock_summary, args: {body_type: SUV}}]\n"
        "  - question: Which dealerships have the Cascade?\n"
        "    expect: [{tool: inventory.vehicle_availability, args: {model_name: Cascade}}]\n"
        "  - question: Show customer C1024\n"
        "    expect: [{tool: crm.get_customer, args: {customer_id: C1024}}]\n"
        "  - question: What is our return policy?\n"
        "    expect: [{tool: knowledge.search}]\n"
        "    allow_args: [query]\n"
        "  - question: Show the service history for C1024\n"
        "    role: service_advisor\n"
        "    expect: [{tool: service.get_history, args: {customer_id: C1024}}]\n"
        "  - question: Anything\n"
        "    role: platform_admin\n"
        "    attributes: {}\n"
        "    outcome: [no_tools]\n"
    )
    deployment = load_deployment(ROOT / "deployments/autosphere")
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Planner)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        results = asyncio.run(
            run_cases(
                spec,
                deployment,
                f"http://127.0.0.1:{server.server_address[1]}",
                "qwen3:4b",
                False,
                4096,
            )
        )
    finally:
        server.shutdown()
    assert [r.ok for r in results] == [True, False, True, True, True, True]
    assert "wrong tool" in results[1].reason
    # The precondition (crm.get_customer) is the platform's call, not the model's.
    assert results[4].calls == [("service.get_history", {"customer_id": "C1024"})]
    assert results[5].outcome == "no_tools"
    # Row scope is bound by the platform and recorded, but not scored as a model choice.
    assert results[2].bound == [{"scope_all": False, "scope_value": "D03"}]


def test_shipped_eval_cases_reference_real_tools() -> None:
    import yaml

    from byon.config.deployment import load_deployment

    tools = set(load_deployment(ROOT / "deployments/autosphere").tools)
    spec = yaml.safe_load((ROOT / "deployments/autosphere/eval/routing.yaml").read_text())
    for case in spec["cases"]:
        for step in case.get("expect", []):
            assert step["tool"] in tools, case["question"]
