"""
Coordinator + SubAgent — multi-agent execution under attenuated authority.

A Coordinator holds parent capabilities and decomposes a task into a small DAG of
specialist sub-agents. Each sub-agent gets a DERIVED token that is provably no
broader than the coordinator's — narrower tool, narrower args, shorter TTL — and
its calls are attributed to its agent_id in the audit log. Revoking a parent
mid-task cascades to every sub-agent atomically.

This is the layer OpenClaw lacks: in OpenClaw a plugin runs with the host's full
ambient authority. Here a sub-agent that gets prompt-injected can only do what
its narrow token permits, and the coordinator can yank it instantly.
"""

from dataclasses import dataclass, field


@dataclass
class SubTask:
    name: str                     # sub-agent id
    tool: str                     # which broker-mediated call it needs to make
    args: dict = field(default_factory=dict)
    parent_cap: int = None        # parent capability id (in the coordinator's hand)
    handler: object = None        # callable(args, call) -> result  (call(tool,args) goes through broker)
    depends_on: list = field(default_factory=list)


@dataclass
class SubAgentRun:
    name: str
    cap_id: int = None
    cap_decision: str = ""
    call_decision: str = ""
    allowed: bool = False
    result: object = None
    skipped_reason: str = ""


class Coordinator:
    """Holds parent caps; derives attenuated children for each sub-agent; runs the
    DAG; records every step into the broker's audit log under the sub-agent's id."""

    AGENT_ID = "coordinator"

    def __init__(self, broker):
        self.broker = broker

    def derive_for(self, sub):
        """Derive a sub-agent's token. Returns (cid_or_None, Decision)."""
        return self.broker.derive(sub.parent_cap, sub.tool, sub.args,
                                  agent_id=sub.name)

    def run_subagent(self, sub, results):
        run = SubAgentRun(name=sub.name)
        cid, dd = self.derive_for(sub)
        run.cap_decision = str(dd)
        if cid is None:
            run.skipped_reason = "no capability could be derived"
            return run
        run.cap_id = cid

        def gated_call(tool, args=None):
            return self.broker.check(tool, args or {}, agent_id=sub.name)

        gate = gated_call(sub.tool, sub.args)
        run.call_decision = str(gate)
        run.allowed = gate.allowed
        if not gate.allowed:
            return run

        if sub.handler:
            inputs = {dep: results.get(dep) for dep in sub.depends_on}
            run.result = sub.handler(sub.args, inputs, gated_call)
        else:
            run.result = f"{sub.tool}({sub.args}) ok"
        return run

    def run(self, dag):
        """Run sub-tasks respecting `depends_on`. Returns ordered list of SubAgentRun."""
        results = {}
        runs = []
        done = set()
        remaining = list(dag)
        while remaining:
            progressed = False
            for sub in list(remaining):
                if all(d in done for d in sub.depends_on):
                    run = self.run_subagent(sub, results)
                    runs.append(run)
                    if run.allowed and run.result is not None:
                        results[sub.name] = run.result
                    done.add(sub.name)
                    remaining.remove(sub)
                    progressed = True
            if not progressed:
                break    # unresolvable dependency
        return runs
