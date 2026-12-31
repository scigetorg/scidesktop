# syntax=docker/dockerfile:1
# Generic scientific workflow engines at /opt/workflow-engines, shared across
# all desktops (scidesktop, microdesktop, datadesktop, neurodesktop, genomicsdesktop, ...):
#   - Nextflow (Apache-2.0): offline fat distribution executable
#   - nf-test (MIT): test runner JAR for Nextflow pipelines
#   - Viash (GPL-3.0): standalone JVM executable for modular pipeline components
#   - Snakemake (MIT): isolated locked venv backed by jupyter-env's Python 3.13
#   - Java for Nextflow, nf-test and Viash: the Eclipse Temurin 21 runtime at
#     /opt/workflow-engines/jre; java, keytool and rmiregistry on PATH, and
#     Debian's default-jre paths /usr/lib/jvm/default-java and /usr/bin/java
#     (the image sets JAVA_HOME to /usr/lib/jvm/default-java)

ARG UBUNTU_IMAGE
FROM ${UBUNTU_IMAGE} AS build
ARG TARGETARCH
ARG APT_CACHE_ID
ARG NEXTFLOW_VERSION
ARG NEXTFLOW_SHA256
ARG NF_TEST_VERSION
ARG NF_TEST_SHA256
ARG JACKSON_VERSION
ARG JACKSON_CORE_SHA256
ARG JACKSON_DATABIND_SHA256
ARG JACKSON_YAML_SHA256
ARG JACKSON_ANNOTATIONS_VERSION
ARG JACKSON_ANNOTATIONS_SHA256
ARG BEANUTILS_VERSION
ARG BEANUTILS_SHA256
ARG VIASH_VERSION
ARG VIASH_SHA256
ARG TEMURIN_JRE_VERSION
ARG TEMURIN_JRE_SHA256_AMD64
ARG TEMURIN_JRE_SHA256_ARM64
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN --mount=type=cache,id=apt-cache-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/cache/apt,sharing=private \
    --mount=type=cache,id=apt-lists-${APT_CACHE_ID}-plain-${TARGETARCH},target=/var/lib/apt/lists,sharing=private \
    apt-get update && apt-get install --no-install-recommends -y binutils ca-certificates curl
RUN --mount=type=bind,from=components,source=check-lock,target=/usr/local/bin/check-lock \
    --mount=type=bind,source=.,target=/src \
    check-lock /src/requirements.in /src/requirements.lock \
    && check-lock /src/overrides.in /src/requirements.lock
COPY requirements.lock /tmp/
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=components,source=fetch,target=/usr/local/bin/fetch \
    --mount=type=bind,from=components,source=trim-python-env,target=/usr/local/bin/trim-python-env \
    --mount=type=bind,from=components,source=strip-debug,target=/usr/local/bin/strip-debug \
    --mount=type=bind,source=repack-nf-test,target=/usr/local/bin/repack-nf-test \
    install -d -m 0755 /opt/workflow-engines/bin /opt/workflow-engines/nf-test /opt/workflow-engines/viash \
        /out/usr/local/bin /out/usr/bin /out/usr/lib/jvm /out/opt/scidesktop/manifest.d \
    && fetch "https://github.com/nextflow-io/nextflow/releases/download/v${NEXTFLOW_VERSION:?}/nextflow-${NEXTFLOW_VERSION}-dist" \
        "${NEXTFLOW_SHA256:?}" /opt/workflow-engines/bin/nextflow \
    && chmod 0755 /opt/workflow-engines/bin/nextflow \
    && fetch "https://github.com/viash-io/viash/releases/download/${VIASH_VERSION:?}/viash" \
        "${VIASH_SHA256:?}" /opt/workflow-engines/viash/viash \
    && chmod 0755 /opt/workflow-engines/viash/viash \
    # Temurin names the architectures x64 and aarch64, and the files after the
    # release with _ for +.
    && case "${TARGETARCH}" in \
        amd64) jre_arch=x64 ;; \
        arm64) jre_arch=aarch64 ;; \
        *) echo "unsupported TARGETARCH: ${TARGETARCH}" >&2; exit 1 ;; \
    esac \
    && jre_sha256="TEMURIN_JRE_SHA256_${TARGETARCH^^}" \
    && jre_file="OpenJDK21U-jre_${jre_arch}_linux_hotspot_${TEMURIN_JRE_VERSION//+/_}.tar.gz" \
    && fetch "https://github.com/adoptium/temurin21-binaries/releases/download/jdk-${TEMURIN_JRE_VERSION//+/%2B}/${jre_file}" \
        "${!jre_sha256:?}" /tmp/jre.tar.gz \
    && install -d -m 0755 /opt/workflow-engines/jre \
    && tar -xzf /tmp/jre.tar.gz -C /opt/workflow-engines/jre --strip-components=1 \
    && rm -f /tmp/jre.tar.gz \
    && java_ver="$(/opt/workflow-engines/jre/bin/java -version 2>&1)" \
    && grep -q '"21\.' <<<"${java_ver}" \
    && for t in java keytool rmiregistry; do ln -s "/opt/workflow-engines/jre/bin/${t}" "/out/usr/local/bin/${t}"; done \
    && ln -s /opt/workflow-engines/jre /out/usr/lib/jvm/default-java \
    && ln -s /opt/workflow-engines/jre/bin/java /out/usr/bin/java \
    && fetch "https://github.com/askimed/nf-test/releases/download/v${NF_TEST_VERSION:?}/nf-test-${NF_TEST_VERSION}.tar.gz" \
        "${NF_TEST_SHA256:?}" /tmp/nf-test.tar.gz \
    && tar -xzf /tmp/nf-test.tar.gz -C /opt/workflow-engines/nf-test \
    && test -f /opt/workflow-engines/nf-test/nf-test.jar \
    && rm -f /tmp/nf-test.tar.gz \
    && maven=https://maven-central.storage-download.googleapis.com/maven2 && jackson="${maven}/com/fasterxml/jackson" && install -d /tmp/jars \
    && fetch "${jackson}/core/jackson-core/${JACKSON_VERSION:?}/jackson-core-${JACKSON_VERSION}.jar" \
        "${JACKSON_CORE_SHA256:?}" /tmp/jars/jackson-core.jar \
    && fetch "${jackson}/core/jackson-databind/${JACKSON_VERSION}/jackson-databind-${JACKSON_VERSION}.jar" \
        "${JACKSON_DATABIND_SHA256:?}" /tmp/jars/jackson-databind.jar \
    && fetch "${jackson}/dataformat/jackson-dataformat-yaml/${JACKSON_VERSION}/jackson-dataformat-yaml-${JACKSON_VERSION}.jar" \
        "${JACKSON_YAML_SHA256:?}" /tmp/jars/jackson-dataformat-yaml.jar \
    && fetch "${jackson}/core/jackson-annotations/${JACKSON_ANNOTATIONS_VERSION:?}/jackson-annotations-${JACKSON_ANNOTATIONS_VERSION}.jar" \
        "${JACKSON_ANNOTATIONS_SHA256:?}" /tmp/jars/jackson-annotations.jar \
    && fetch "${maven}/commons-beanutils/commons-beanutils/${BEANUTILS_VERSION:?}/commons-beanutils-${BEANUTILS_VERSION}.jar" \
        "${BEANUTILS_SHA256:?}" /tmp/jars/commons-beanutils.jar \
    && /opt/conda/bin/python /usr/local/bin/repack-nf-test /opt/workflow-engines/nf-test/nf-test.jar /tmp/jars/*.jar \
    && rm -rf /tmp/jars \
    && /opt/conda/bin/python -m venv --without-pip /opt/workflow-engines/snakemake \
    && /opt/conda/bin/python -m pip --python /opt/workflow-engines/snakemake/bin/python install \
        --no-cache-dir --no-deps --require-hashes --no-compile -r /tmp/requirements.lock \
    && trim-python-env /opt/workflow-engines/snakemake \
    # Prune wrong-architecture PuLP CBC solver binaries (~7.7 MB) before stripping.
    && cbc_dir="$(echo /opt/workflow-engines/snakemake/lib/python3.*/site-packages/pulp/solverdir/cbc/linux)" \
    && case "${TARGETARCH}" in \
        amd64) keep_cbc=i64 ;; \
        arm64) keep_cbc=arm64 ;; \
        *) echo "unsupported TARGETARCH: ${TARGETARCH}" >&2; exit 1 ;; \
    esac \
    && test -d "${cbc_dir}/${keep_cbc}" \
    && for entry in "${cbc_dir}"/*; do \
        [ "$(basename "${entry}")" = "${keep_cbc}" ] || rm -rf "${entry}"; \
    done \
    && strip-debug /opt/workflow-engines/snakemake/lib \
    && ln -s /opt/workflow-engines/bin/nextflow /out/usr/local/bin/nextflow \
    && ln -s /opt/workflow-engines/snakemake/bin/snakemake /out/usr/local/bin/snakemake \
    && smk="$(/opt/workflow-engines/snakemake/bin/python -c 'import importlib.metadata as m; print(m.version("snakemake"))')" \
    && smk_slurm="$(/opt/workflow-engines/snakemake/bin/python -c 'import importlib.metadata as m; print(m.version("snakemake-executor-plugin-slurm"))')" \
    && printf '{"nextflow": "%s", "nf-test": "%s", "viash": "%s", "temurin-jre": "%s", "snakemake": "%s", "snakemake-executor-plugin-slurm": "%s"}\n' \
        "${NEXTFLOW_VERSION}" "${NF_TEST_VERSION}" "${VIASH_VERSION}" "${TEMURIN_JRE_VERSION}" "${smk}" "${smk_slurm}" \
        > /out/opt/scidesktop/manifest.d/workflow-engines.json \
    && chmod -R a+rX,go-w /opt/workflow-engines /out

FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs \
    && chmod 0755 /rootfs/usr/local/bin/nf-test /rootfs/usr/local/bin/viash

# The JRE trust store starts as the OS layer's CAs.
FROM os AS cacerts
COPY --from=build /opt/workflow-engines/jre/lib/security/cacerts /opt/workflow-engines/jre/lib/security/cacerts
RUN --mount=type=bind,source=rootfs/etc/ca-certificates/update.d/workflow-engines-jre,target=/tmp/hook \
    bash /tmp/hook

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /opt/workflow-engines /opt/workflow-engines
COPY --from=cacerts /opt/workflow-engines/jre/lib/security/cacerts /opt/workflow-engines/jre/lib/security/cacerts
COPY --from=build /out/ /

FROM os AS test
COPY --from=component / /
RUN --mount=type=bind,source=test-ca.sh,target=/tmp/test-ca.sh bash /tmp/test-ca.sh
USER ${NB_UID}
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,source=test-nf-test-jar.py,target=/tmp/test-nf-test-jar.py \
    set -eu \
    && HOME="$(mktemp -d)" && export HOME && cd "${HOME}" \
    && [ "$(readlink -f "$(command -v java)")" = /opt/workflow-engines/jre/bin/java ] \
    && [ "$(readlink -f /usr/bin/java)" = /opt/workflow-engines/jre/bin/java ] \
    && /usr/lib/jvm/default-java/bin/java -version 2>&1 | grep -q '"21\.' \
    && nf_ver="$(nextflow -version)" && grep -q "version" <<<"${nf_ver}" \
    && nft_ver="$(nf-test version)" && grep -qi "nf-test" <<<"${nft_ver}" \
    && vsh_ver="$(viash --version)" && grep -qi "viash" <<<"${vsh_ver}" \
    && /opt/conda/bin/python /tmp/test-nf-test-jar.py \
    && mkdir -p "${HOME}/nft" && cd "${HOME}/nft" \
    && printf 'process HELLO {\n    input: val name\n    output: path "out.yml"\n    script: "echo greeting: hello-${name} > out.yml"\n}\n' > main.nf \
    && printf 'who: yaml\n' > params.yml \
    && printf 'nextflow_process {\n    name "YAML"\n    script "main.nf"\n    process "HELLO"\n    test("reads YAML") {\n        when {\n            params { load("$projectDir/params.yml") }\n            process { "input[0] = params.who" }\n        }\n        then {\n            assert process.success\n            assert path(process.out[0][0]).yaml.greeting == "hello-yaml"\n        }\n    }\n}\n' > main.nf.test \
    && { NXF_OFFLINE=true nf-test test main.nf.test > nft.log 2>&1 || { cat nft.log; exit 1; }; } \
    && grep -q "1 test" nft.log && cd "${HOME}" \
    && test -r /etc/scidesktop/nextflow/scidesktop.config \
    && mkdir -p "${HOME}/vsh" \
    && printf 'name: greet\narguments:\n  - name: --name\n    type: string\n    default: world\n  - name: --output\n    type: file\n    direction: output\n    required: true\nresources:\n  - type: bash_script\n    path: script.sh\nengines:\n  - type: native\nrunners:\n  - type: executable\n  - type: nextflow\n' > "${HOME}/vsh/config.vsh.yaml" \
    && printf '#!/bin/bash\nset -euo pipefail\necho "hello-${par_name}" > "${par_output}"\n' > "${HOME}/vsh/script.sh" \
    && viash run "${HOME}/vsh/config.vsh.yaml" -- --name test --output "${HOME}/vsh-run.txt" \
    && [ "$(cat "${HOME}/vsh-run.txt")" = "hello-test" ] \
    && viash build "${HOME}/vsh/config.vsh.yaml" --runner executable --output "${HOME}/vsh-exe" \
    && "${HOME}/vsh-exe/greet" --name exe --output "${HOME}/vsh-exe.txt" \
    && [ "$(cat "${HOME}/vsh-exe.txt")" = "hello-exe" ] \
    && viash build "${HOME}/vsh/config.vsh.yaml" --runner nextflow --output "${HOME}/vsh-nf" \
    && test -f "${HOME}/vsh-nf/main.nf" \
    && NXF_OFFLINE=true NXF_SYNTAX_PARSER=v1 nextflow run "${HOME}/vsh-nf/main.nf" \
        -c /etc/scidesktop/nextflow/scidesktop.config -profile apptainer \
        -work-dir "${HOME}/vsh-nf-work" \
        --id s1 --name nf --output out.txt --publish_dir "${HOME}/vsh-nf-out" \
    && [ "$(cat "${HOME}/vsh-nf-out/out.txt")" = "hello-nf" ] \
    && printf 'process PROV_OK {\n    output: path "p.txt"\n    script: "echo prov-ok > p.txt"\n}\nworkflow { PROV_OK() }\n' > "${HOME}/prov.nf" \
    && NXF_OFFLINE=true SCIDESKTOP_NEXTFLOW_PROVENANCE_DIR="${HOME}/prov-out" \
        nextflow run "${HOME}/prov.nf" \
        -c /etc/scidesktop/nextflow/scidesktop.config -profile provenance \
        -work-dir "${HOME}/prov-work-1" \
    && NXF_OFFLINE=true SCIDESKTOP_NEXTFLOW_PROVENANCE_DIR="${HOME}/prov-out" \
        nextflow run "${HOME}/prov.nf" \
        -c /etc/scidesktop/nextflow/scidesktop.config -profile provenance \
        -work-dir "${HOME}/prov-work-2" \
    && [ "$(find "${HOME}/prov-out" -mindepth 1 -maxdepth 1 -type d | wc -l)" -eq 2 ] \
    && for d in "${HOME}/prov-out"/*; do \
        test -d "${d}" || exit 1; \
        test -s "${d}/execution_report.html" || exit 1; \
        test -s "${d}/execution_trace.tsv" || exit 1; \
        test -s "${d}/execution_timeline.html" || exit 1; \
        test -s "${d}/pipeline_dag.mmd" || exit 1; \
    done \
    && snakemake --version \
    && snakemake --executor slurm --help >/dev/null \
    && printf 'rule all:\n    output: "done.txt"\n    shell: "echo smk-ok > {output}"\n' > "${HOME}/Snakefile" \
    && snakemake --snakefile "${HOME}/Snakefile" --directory "${HOME}" --cores 1 \
    && [ "$(cat "${HOME}/done.txt")" = "smk-ok" ] \
    # Snakemake renders report text with docutils (overrides.in).
    && /opt/workflow-engines/snakemake/bin/python -W ignore -c 'from docutils.core import publish_parts; from snakemake.utils import report; report("A **bold** caption.", "report.html"); assert "<strong>bold</strong>" in open("report.html").read(); assert "<strong>" in publish_parts("**x**", writer_name="html")["body"]'
