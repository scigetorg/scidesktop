"""Viash Hub (components/viash-hub) as a terminal runs it, with no network:
a login shell of the notebook user, after the image's start hooks.

- `viash-catalog list`, `info`, `run-cmd` and `json` read the curated catalog,
  check the architecture and validate the package flags.
- `viash-catalog init --image` exports the container it is given through
  Viash's Nextflow `directives.container` (not `<name>:latest`).
- `viash-catalog init --force` does not write through a symlink.
- `viash test --engine native`, `viash run` and `viash build --runner
  nextflow` compile and run offline with `/etc/scidesktop/nextflow/scidesktop.config`.

No network needs a container of its own (`docker run --rm`), and Nextflow
writes its state to the home, so they do not run in the shared session.
"""
import pytest
from harness.session import run_once

OFFLINE = r'''
    set -euo pipefail
    work="$(mktemp -d)"
    cd "${work}"

    viash-catalog list | grep -q "^openpipelines" && echo "list_openpipelines=ok"
    viash-catalog list --domain genomics | grep -q "^biobox" && echo "list_biobox=ok"
    viash-catalog info openpipelines --arch amd64 | grep -q "openpipelines-bio/openpipeline" && echo "info=ok"
    viash-catalog run-cmd openpipelines multiomics/process_samples --slurm --arch amd64 \
        | grep -q -- "NXF_SYNTAX_PARSER=v1 nextflow run openpipelines-bio/openpipeline.*-c /etc/scidesktop/nextflow/scidesktop.config -profile apptainer,slurm" \
        && echo "run_cmd=ok"
    if ! viash-catalog run-cmd openpipelines qc/qc --arch arm64 >/dev/null 2>&1 \
        && viash-catalog run-cmd openpipelines qc/qc --arch arm64 --allow-unsupported-arch >/dev/null 2>"${work}/arm.err" \
        && grep -qi "warning:" "${work}/arm.err"; then
        echo "arch_guard=ok"
    fi
    viash-catalog json | /opt/conda/bin/python3 -c '
import json, sys
d = json.load(sys.stdin)
assert d["schemaVersion"] == 1
ids = {p["id"] for p in d["packages"]}
assert {"openpipelines", "openpipelines-spatial", "biobox", "openproblems-batch-integration"} <= ids, ids
assert all(p["architectures"] for p in d["packages"])
print("json=ok")
'

    # Symlink overwrite protection
    mkdir -p "${work}/sym_dir"
    echo keep > "${work}/outside.txt"
    ln -s "${work}/outside.txt" "${work}/sym_dir/config.vsh.yaml"
    if ! viash-catalog init sym_comp --dir "${work}/sym_dir" --force >/dev/null 2>&1 \
        && [ "$(cat "${work}/outside.txt")" = "keep" ]; then
        echo "symlink_guard=ok"
    fi

    # Container-bridged scaffold must export the exact supplied container in Nextflow main.nf
    viash-catalog init bridged_qc --dir "${work}/bridged_qc" --lang python \
        --image ghcr.io/scigetorg/scidesktop:latest >/dev/null
    viash build "${work}/bridged_qc/config.vsh.yaml" --runner nextflow \
        --output "${work}/nf_bridged" >/dev/null 2>&1
    if grep -q "\"container\" : \"ghcr.io/scigetorg/scidesktop:latest\"" "${work}/nf_bridged/main.nf" \
        && ! grep -q "\"container\" : \"bridged_qc:latest\"" "${work}/nf_bridged/main.nf"; then
        echo "init_bridge=ok"
    fi

    # Native Python component: unit-test, run, and execute Nextflow VDSL3 module offline
    viash-catalog init seq_qc --dir "${work}/seq_qc" --lang python >/dev/null
    viash test "${work}/seq_qc/config.vsh.yaml" --engine native >/dev/null 2>&1 \
        && echo "viash_test=ok"
    printf ">s1\nACGT\n" > "${work}/in.fa"
    viash run "${work}/seq_qc/config.vsh.yaml" --engine native -- \
        --input "${work}/in.fa" --output "${work}/run_out.txt" >/dev/null 2>&1
    grep -qxF "component=seq_qc" "${work}/run_out.txt" \
        && grep -qxF "lines=2" "${work}/run_out.txt" \
        && echo "viash_run=ok"

    viash build "${work}/seq_qc/config.vsh.yaml" --engine native --runner nextflow \
        --output "${work}/nf_seq_qc" >/dev/null 2>&1
    NXF_OFFLINE=true NXF_SYNTAX_PARSER=v1 nextflow run "${work}/nf_seq_qc/main.nf" \
        -c "${SCIDESKTOP_NEXTFLOW_CONFIG}" -profile apptainer \
        -work-dir "${work}/nf_work" \
        --id s1 --input "${work}/in.fa" --output qc.txt --publish_dir "${work}/nf_out" >/dev/null 2>&1
    grep -qxF "component=seq_qc" "${work}/nf_out/qc.txt" \
        && grep -qxF "lines=2" "${work}/nf_out/qc.txt" \
        && echo "viash_nextflow=ok"
'''


@pytest.fixture(scope="module")
def offline(ref):
    """With no network and no Slurm queue."""
    run = run_once(ref, OFFLINE, options=["--network", "none", "-e", "SCIDESKTOP_SLURM=no"])
    return (run.stdout + run.stderr).splitlines(), f"{run.stdout}{run.stderr}"


@pytest.mark.parametrize("line", [
    pytest.param("list_openpipelines=ok", id="list_openpipelines", marks=pytest.mark.ports(
        "viash-hub-smoke.sh", "viash-catalog lists openpipelines")),
    pytest.param("list_biobox=ok", id="list_biobox", marks=pytest.mark.ports(
        "viash-hub-smoke.sh", "viash-catalog filters genomics domain (biobox)")),
    pytest.param("info=ok", id="info", marks=pytest.mark.ports(
        "viash-hub-smoke.sh", "viash-catalog info shows openpipelines metadata")),
    pytest.param("run_cmd=ok", id="run_cmd", marks=pytest.mark.ports(
        "viash-hub-smoke.sh", "viash-catalog run-cmd emits Apptainer+Slurm Nextflow command")),
    pytest.param("arch_guard=ok", id="arch_guard", marks=pytest.mark.ports(
        "viash-hub-smoke.sh", "viash-catalog rejects unsupported arch by default and warns on override")),
    pytest.param("json=ok", id="json", marks=pytest.mark.ports(
        "viash-hub-smoke.sh", "viash-catalog json emits valid v1 catalog with architectures")),
    pytest.param("symlink_guard=ok", id="symlink_guard", marks=pytest.mark.ports(
        "viash-hub-smoke.sh", "viash-catalog init --force refuses symlink overwrite")),
    pytest.param("init_bridge=ok", id="init_bridge", marks=pytest.mark.ports(
        "viash-hub-smoke.sh", "viash-catalog init --image exports exact container directive in Nextflow main.nf")),
    pytest.param("viash_test=ok", id="viash_test", marks=pytest.mark.ports(
        "viash-hub-smoke.sh", "viash test runs scaffolded component offline")),
    pytest.param("viash_run=ok", id="viash_run", marks=pytest.mark.ports(
        "viash-hub-smoke.sh", "viash run executes scaffolded component offline")),
    pytest.param("viash_nextflow=ok", id="viash_nextflow", marks=pytest.mark.ports(
        "viash-hub-smoke.sh", "viash build -> nextflow run executes offline with scidesktop.config")),
])
def test_viash_catalog_offline(offline, line):
    lines, out = offline
    assert line in lines, out
