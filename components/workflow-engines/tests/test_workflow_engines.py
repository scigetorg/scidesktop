"""The workflow engines (components/workflow-engines) as a terminal runs them:
a login shell of the notebook user, after the image's start hooks. Nextflow
(its offline fat executable), nf-test, Viash and Snakemake each run a real
workflow with no network, with the shared Nextflow configuration, and on the
session's Slurm queue, and leave the session's default Python alone.

Each group runs in a container of its own (`docker run --rm`), not the
shared session: the offline one has no network, and the engines write their
state to the home and submit jobs to the session's queue.
"""
import pytest
from harness.session import run_once

OFFLINE = r'''
    set -euo pipefail
    work="$(mktemp -d)"
    cd "${work}"
    echo "python=$(command -v python)"

    nf_ver="$(nextflow -version 2>&1)"
    printf "%s\n" "${nf_ver}" | grep -q "version" && echo "nextflow_ver=ok"

    cat > "${work}/main.nf" <<'NF'
process HELLO {
    output:
    path "nf-out.txt"
    script:
    """
    echo nextflow-offline-ok > nf-out.txt
    """
}
workflow {
    HELLO()
}
NF
    NXF_OFFLINE=true nextflow run "${work}/main.nf" -work-dir "${work}/nf-work" >/dev/null 2>&1
    grep -rq "nextflow-offline-ok" "${work}/nf-work" && echo "nextflow_run=ok"

    NXF_OFFLINE=true SCIDESKTOP_NEXTFLOW_PROVENANCE_DIR="${work}/prov" \
        nextflow run "${work}/main.nf" \
        -c "${SCIDESKTOP_NEXTFLOW_CONFIG}" -profile provenance \
        -work-dir "${work}/nf-prov-work-1" >/dev/null 2>&1
    NXF_OFFLINE=true SCIDESKTOP_NEXTFLOW_PROVENANCE_DIR="${work}/prov" \
        nextflow run "${work}/main.nf" \
        -c "${SCIDESKTOP_NEXTFLOW_CONFIG}" -profile provenance \
        -work-dir "${work}/nf-prov-work-2" >/dev/null 2>&1
    prov_runs=0
    for d in "${work}/prov"/*; do
        [ -d "${d}" ] || continue
        test -s "${d}/execution_report.html" || exit 1
        test -s "${d}/execution_trace.tsv" || exit 1
        test -s "${d}/execution_timeline.html" || exit 1
        test -s "${d}/pipeline_dag.mmd" || exit 1
        grep -q "HELLO" "${d}/execution_trace.tsv" || exit 1
        prov_runs=$((prov_runs + 1))
    done
    [ "${prov_runs}" -eq 2 ] && echo "nextflow_provenance=ok"

    nft_ver="$(nf-test version 2>&1)"
    printf "%s\n" "${nft_ver}" | grep -qi "nf-test" && echo "nf_test_ver=ok"
    cat > "${work}/main.nf.test" <<'NFT'
nextflow_pipeline {
    name "Offline pipeline test"
    script "main.nf"
    test("Should run offline") {
        when {
            params {}
        }
        then {
            assert workflow.success
        }
    }
}
NFT
    NXF_OFFLINE=true nf-test test "${work}/main.nf.test" >/dev/null 2>&1 && echo "nf_test_run=ok"

    java_home_ver="$("${JAVA_HOME:-/nonexistent}/bin/java" -version 2>&1 || true)"
    [ "${JAVA_HOME:-}" = /usr/lib/jvm/default-java ] && printf "%s\n" "${java_home_ver}" | grep -q "\"21\." \
        && [ "$(readlink -f /usr/bin/java)" = "$(readlink -f "${JAVA_HOME}/bin/java")" ] && echo "java_home=ok"

    vsh_ver="$(viash --version 2>&1)"
    printf "%s\n" "${vsh_ver}" | grep -qi "viash" && echo "viash_ver=ok"
    [ "${SCIDESKTOP_NEXTFLOW_CONFIG:-}" = "/etc/scidesktop/nextflow/scidesktop.config" ] && echo "nf_config_env=ok"
    [ -n "${NXF_APPTAINER_CACHEDIR:-}" ] && echo "nxf_apptainer_cache=ok"
    mkdir -p "${work}/vsh"
    cat > "${work}/vsh/config.vsh.yaml" <<'VSH'
name: greet
arguments:
  - name: --name
    type: string
    default: world
  - name: --output
    type: file
    direction: output
    required: true
resources:
  - type: bash_script
    path: script.sh
engines:
  - type: native
runners:
  - type: executable
  - type: nextflow
VSH
    cat > "${work}/vsh/script.sh" <<'SH'
#!/bin/bash
set -euo pipefail
echo "viash-${par_name}" > "${par_output}"
SH
    viash run "${work}/vsh/config.vsh.yaml" -- --name native --output "${work}/vsh-native.txt" >/dev/null 2>&1
    [ "$(cat "${work}/vsh-native.txt")" = "viash-native" ] && echo "viash_run=ok"
    viash build "${work}/vsh/config.vsh.yaml" --runner nextflow --output "${work}/vsh-nf" >/dev/null 2>&1
    NXF_OFFLINE=true NXF_SYNTAX_PARSER=v1 nextflow run "${work}/vsh-nf/main.nf" \
        -c "${SCIDESKTOP_NEXTFLOW_CONFIG}" -profile apptainer \
        -work-dir "${work}/vsh-nf-work" \
        --id s1 --name nextflow --output out.txt --publish_dir "${work}/vsh-nf-out" >/dev/null 2>&1
    [ "$(cat "${work}/vsh-nf-out/out.txt")" = "viash-nextflow" ] && echo "viash_nf_run=ok"

    snakemake --version >/dev/null && echo "snakemake_ver=ok"
    snakemake --executor slurm --help >/dev/null 2>&1 && echo "snakemake_slurm=ok"
    cat > "${work}/Snakefile" <<'SMK'
rule all:
    output: "result.txt"
    shell: "echo workflow-smk-ok > {output}"
SMK
    snakemake --snakefile "${work}/Snakefile" --directory "${work}" --cores 1 >/dev/null 2>&1
    [ "$(cat "${work}/result.txt")" = "workflow-smk-ok" ] && echo "snakemake_run=ok"
'''

# A real Snakemake rule and a Nextflow process on the session's Slurm queue,
# Snakemake polling with squeue (the queue keeps no accounting).
ON_SLURM = r'''
    set -euo pipefail
    work="$(mktemp -d)"
    /opt/slurm/bin/slurm-session wait >/dev/null 2>&1
    cat > "${work}/Snakefile.slurm" <<'SMK'
rule all:
    output: "slurm-result.txt"
    shell: "echo slurm-smk-ok > {output}"
SMK
    snakemake --snakefile "${work}/Snakefile.slurm" --directory "${work}" \
        --executor slurm --slurm-status-command squeue \
        --slurm-init-seconds-before-status-checks 2 \
        --default-resources slurm_partition=scidesktop runtime=5 mem_mb=256 \
        --jobs 1 >/dev/null 2>&1
    [ "$(cat "${work}/slurm-result.txt")" = "slurm-smk-ok" ] && echo "snakemake_slurm_run=ok"

    cat > "${work}/slurm.nf" <<'NF'
process SLURM_HELLO {
    output:
    path "nf-slurm.txt"
    script:
    """
    echo "nextflow-slurm-ok job=\${SLURM_JOB_ID:?SLURM_JOB_ID missing}" > nf-slurm.txt
    """
}
workflow {
    SLURM_HELLO()
}
NF
    cd "${work}"
    nf_slurm_log="$(NXF_OFFLINE=true nextflow run "${work}/slurm.nf" \
        -c "${SCIDESKTOP_NEXTFLOW_CONFIG}" -profile slurm \
        -work-dir "${work}/nf-slurm-work" 2>&1)" || {
        printf "%s\n" "${nf_slurm_log}"
        exit 1
    }
    nf_slurm_out="$(find "${work}/nf-slurm-work" -type f -name nf-slurm.txt -exec cat {} + 2>/dev/null || true)"
    if grep -qE "^nextflow-slurm-ok job=[0-9]+$" <<<"${nf_slurm_out}"; then
        echo "nextflow_slurm_run=ok"
    else
        printf "nf_slurm_out=%s\n%s\n" "${nf_slurm_out}" "${nf_slurm_log}"
    fi
'''


@pytest.fixture(scope="module")
def offline(ref):
    """With no network and no Slurm queue."""
    run = run_once(ref, OFFLINE, options=["--network", "none", "-e", "SCIDESKTOP_SLURM=no"])
    return run.stdout.splitlines(), f"{run.stdout}{run.stderr}"


@pytest.fixture(scope="module")
def on_slurm(ref):
    run = run_once(ref, ON_SLURM)
    return (run.stdout + run.stderr).splitlines(), f"{run.stdout}{run.stderr}"


@pytest.mark.parametrize("line", [
    pytest.param("python=/opt/conda/bin/python", id="python"),
    pytest.param("nextflow_ver=ok", id="nextflow_ver"),
    pytest.param("nextflow_run=ok", id="nextflow_run"),
    pytest.param("nextflow_provenance=ok", id="nextflow_provenance"),
    pytest.param("nf_test_ver=ok", id="nf_test_ver"),
    pytest.param("nf_test_run=ok", id="nf_test_run"),
    pytest.param("java_home=ok", id="java_home"),
    pytest.param("viash_ver=ok", id="viash_ver"),
    pytest.param("nf_config_env=ok", id="nf_config_env"),
    pytest.param("nxf_apptainer_cache=ok", id="nxf_apptainer_cache"),
    pytest.param("viash_run=ok", id="viash_run"),
    pytest.param("viash_nf_run=ok", id="viash_nf_run"),
    pytest.param("snakemake_ver=ok", id="snakemake_ver"),
    pytest.param("snakemake_slurm=ok", id="snakemake_slurm"),
    pytest.param("snakemake_run=ok", id="snakemake_run"),
])
def test_runs_offline(offline, line):
    lines, out = offline
    assert line in lines, out


@pytest.mark.parametrize("line", [
    pytest.param("snakemake_slurm_run=ok", id="snakemake_slurm_run"),
    pytest.param("nextflow_slurm_run=ok", id="nextflow_slurm_run"),
])
def test_runs_on_the_session_queue(on_slurm, line):
    lines, out = on_slurm
    assert line in lines, out
