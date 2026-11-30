"""Lightcone on the session's Slurm queue (components/lightcone).

The shared session has 4 GB, so its queue's node is smaller than the 2-CPU,
8-GiB shape a fixed catalog would ask for (neurodesk/neurodesktop#1393). lc
must still launch on it, run, materialize an output, skip unchanged work,
rebuild after a spec change and release the allocation.
"""
import json

SPEC = """\
version: "0.0.14"
name: "scidesktop test"
inputs: []
outputs:
  - id: answer
    type: data
    format: txt
    recipe:
      command: "python -c \\"from pathlib import Path; Path('{output}').write_text('42')\\""
      resources: {cpus: 1, memory: "1Gi"}
"""


def lc_json(session, args, cwd="/tmp"):
    return json.loads(session.out(f"cd {cwd} && lc {args} --json"))


def current_allocations(session, cwd):
    status = lc_json(session, "compute status", cwd)
    return [c["id"] for c in status["clusters"]], status["errors"]


def test_lc_runs_an_analysis_on_the_session_queue(session):
    session.out("/opt/slurm/bin/slurm-session wait")

    # lc chooses the standard shape at the queue's size: here the node's memory.
    offer = lc_json(session, "compute resources")["offers"][0]["resources"]
    cpus, memory = offer["cpus"], int(offer["memory"] * 1024)
    node_cpus, node_memory = map(int, session.out("sinfo -h -o '%c %m' | head -1").split())
    assert node_memory < 8192
    assert (cpus, memory) == (min(node_cpus, 2), min(node_memory, 8192))

    root = session.out("d=$(mktemp -d)/analysis && mkdir -p $d && echo $d")
    session.out(f"""
        set -e
        cd {root}
        git init -q && git config user.name "scidesktop test" && git config user.email test@scidesktop.invalid
        lc init . --json >/dev/null
        sed -i 's/^\\[project\\]$/[project]\\nlicense = "MIT"/' pyproject.toml
        cat > astra.yaml <<'SPEC'
{SPEC}SPEC
        git add -A && git commit -qm "Define the answer"
    """)

    cluster = lc_json(session, f"compute launch --cpus {cpus} --memory {memory}MB", root)["id"]
    try:
        session.out(f"cd {root} && lc compute status {cluster} --wait --json")
        assert session.out(f"""cd {root} && lc run {cluster} -- python -c "print('ready')" """) == "ready"

        session.out(f"cd {root} && lc materialize {cluster} baseline/answer")
        assert session.out(f"cat {root}/results/baseline/answer.txt") == "42"

        # An unchanged output is not rebuilt.
        manifest = f"{root}/results/baseline/.answer.manifest.json"
        before = session.out(f"sha256sum {manifest}")
        session.out(f"cd {root} && lc materialize {cluster} baseline/answer")
        assert session.out(f"sha256sum {manifest}") == before
        session.out(f"cd {root} && lc materialize --check baseline/answer")

        # A spec change makes the output stale, and lc materialize rebuilds it.
        session.out(f"cd {root} && sed -i 's/42/43/' astra.yaml && git commit -qam 'Change the answer'")
        assert lc_json(session, "status", root)["outputs"][0]["status"] == "stale"
        session.out(f"cd {root} && lc materialize {cluster} baseline/answer")
        assert session.out(f"cat {root}/results/baseline/answer.txt") == "43"

        # The session's queue keeps no accounting, so lc cannot look up an ended
        # allocation by ID (sacct fails); it leaves the list of current ones instead.
        assert cluster in current_allocations(session, root)[0]
    finally:
        session.sh(f"cd {root} && lc compute down {cluster} --json")

    # Released: no current allocation, no error, and nothing on stderr.
    for _ in range(60):
        run = session.sh(f"cd {root} && lc compute status --json")
        if run.returncode == 0 and not run.stderr.strip():
            status = json.loads(run.stdout)
            if not status["clusters"] and not status["errors"]:
                break
        session.out("sleep 1")
    else:
        raise AssertionError(f"not released:\n{run.stdout}{run.stderr}")
