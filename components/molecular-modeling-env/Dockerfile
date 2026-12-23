# syntax=docker/dockerfile:1
# Molecular Modeling Python analysis kernel at /opt/molecular-modeling-env:
# numpy, scipy, pandas, matplotlib, seaborn, scikit-learn, rdkit, openmm,
# pdbfixer, mdanalysis, parmed, ase, biopython, openbabel, vina, meeko, prolif,
# packmol, tblite-python, ipymolstar, watermark. Installed in its own prefix
# and registered as a Jupyter kernel under /usr/local/share/jupyter/kernels so
# jupyter-env stays lean for other desktops.

ARG UBUNTU_IMAGE
FROM ${UBUNTU_IMAGE} AS build
ARG TARGETARCH
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN apt-get update && apt-get install --no-install-recommends -y ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN --mount=type=bind,from=components,source=check-lock,target=/usr/local/bin/check-lock \
    --mount=type=bind,source=.,target=/src \
    check-lock /src/environment.yml /src/linux-*.lock \
    && check-lock /src/requirements.in /src/requirements.lock
COPY --from=micromamba /usr/local/bin/micromamba /usr/local/bin/micromamba
COPY linux-*.lock requirements.lock /tmp/
RUN --mount=type=bind,from=components,source=target-arch,target=/usr/local/bin/target-arch \
    --mount=type=bind,from=components,source=trim-python-env,target=/usr/local/bin/trim-python-env \
    micromamba create --yes --root-prefix /tmp/mamba-root --prefix /opt/molecular-modeling-env \
        --file "/tmp/$(target-arch conda).lock" \
    && /opt/molecular-modeling-env/bin/python -m pip install --no-cache-dir --no-deps --require-hashes \
        --only-binary :all: --no-compile -r /tmp/requirements.lock \
    && /opt/molecular-modeling-env/bin/python -m ipykernel install --prefix /opt/molecular-modeling-env \
        --name molecular-modeling \
        --display-name "Molecular Modeling (Python $(/opt/molecular-modeling-env/bin/python -c 'import sys; print("%d.%d" % sys.version_info[:2])'))" \
        --env PATH '/opt/molecular-modeling-env/bin:${PATH}' \
        --env PYTHONNOUSERSITE 1 \
    && install -d -m 0755 /out/usr/local/share/jupyter/kernels /out/opt/scidesktop/manifest.d \
    && mv /opt/molecular-modeling-env/share/jupyter/kernels/molecular-modeling /out/usr/local/share/jupyter/kernels/molecular-modeling \
    && rm -rf /opt/molecular-modeling-env/share/jupyter/kernels/python3 \
    && /opt/molecular-modeling-env/bin/python -c 'import importlib.metadata as m, json; pkgs = ("numpy", "scipy", "rdkit", "OpenMM", "MDAnalysis", "ParmEd", "ase", "biopython", "vina", "meeko", "prolif", "tblite", "ipymolstar"); json.dump({p: m.version(p) for p in pkgs}, open("/out/opt/scidesktop/manifest.d/molecular-modeling-env.json", "w"))' \
    && cat /out/opt/scidesktop/manifest.d/molecular-modeling-env.json \
    && trim-python-env /opt/molecular-modeling-env \
    && rm -rf /tmp/mamba-root /opt/molecular-modeling-env/conda-meta/history \
    && chmod -R a+rX,go-w /opt/molecular-modeling-env /out

FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /opt/molecular-modeling-env /opt/molecular-modeling-env
COPY --from=build /out/ /

FROM os AS test
COPY --from=component / /
USER ${NB_UID}
RUN /opt/molecular-modeling-env/bin/python -c 'import json, os, numpy, scipy, pandas, matplotlib, seaborn, sklearn, rdkit, openmm, pdbfixer, MDAnalysis, parmed, ase, Bio, openbabel, vina, meeko, prolif, tblite, ipymolstar, molviewspec, watermark; spec = json.load(open("/usr/local/share/jupyter/kernels/molecular-modeling/kernel.json")); assert os.access(spec["argv"][0], os.X_OK), spec["argv"]; assert spec["env"].get("PYTHONNOUSERSITE") == "1", spec["env"]; print("molecular-modeling-env ok:", spec["display_name"])' \
    && /opt/molecular-modeling-env/bin/python -m pip check \
    && test -r /opt/scidesktop/manifest.d/molecular-modeling-env.json
