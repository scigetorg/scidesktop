# syntax=docker/dockerfile:1
# MR Sequence Development Python 3.12 analysis & simulation kernel at /opt/mrseq-env:
# PyPulseq, MRzeroCore, PyTorch (CPU), SigPy, FINUFFT, MRI-NUFFT, BART & ESPIRiT
# Python bindings, DIPY, SimpleITK, NiBabel, pydicom, ISMRMRD, VoxelMorph,
# Neurite, medutils-mri, MERLIN, PyTorch Lightning, Optuna, JAX, Hydra/OmegaConf,
# ED_MRI, TADRED, ipyniivue, ipympl, Jupytext, nbstripout, and git-lfs.
# Installed in its own prefix and registered as a Jupyter kernel under
# /usr/local/share/jupyter/kernels so jupyter-env stays lean for other desktops.

ARG UBUNTU_IMAGE
FROM ${UBUNTU_IMAGE} AS build
ARG TARGETARCH
ARG EDMRI_COMMIT
ARG TADRED_COMMIT
ARG ESPIRIT_COMMIT
ARG ESPIRIT_SHA256
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN apt-get update && apt-get install --no-install-recommends -y ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
RUN --mount=type=bind,from=components,source=check-lock,target=/usr/local/bin/check-lock \
    --mount=type=bind,source=.,target=/src \
    check-lock /src/environment.yml /src/linux-*.lock \
    && check-lock /src/requirements.in /src/requirements.lock \
    && check-lock /src/merlinpy-requirements.in /src/merlinpy-requirements.lock
COPY --from=micromamba /usr/local/bin/micromamba /usr/local/bin/micromamba
COPY linux-*.lock requirements.lock merlinpy-requirements.lock /tmp/
COPY --from=ed-mri-src / /tmp/src/ED_MRI/
COPY --from=tadred-src / /tmp/src/tadred/
RUN --mount=type=bind,from=components,source=target-arch,target=/usr/local/bin/target-arch \
    --mount=type=bind,from=components,source=trim-python-env,target=/usr/local/bin/trim-python-env \
    --mount=type=bind,from=components,source=fetch,target=/usr/local/bin/fetch \
    --mount=type=bind,source=patch-edmri.py,target=/tmp/patch-edmri.py \
    : "${EDMRI_COMMIT:?}" "${TADRED_COMMIT:?}" "${ESPIRIT_COMMIT:?}" "${ESPIRIT_SHA256:?}" \
    && micromamba create --yes --root-prefix /tmp/mamba-root --prefix /opt/mrseq-env \
        --file "/tmp/$(target-arch conda).lock" \
    # pystrum==0.4 publishes only a pure-Python sdist; --require-hashes + --no-build-isolation
    # keeps every wheel and sdist hash-verified and offline at build time.
    && /opt/mrseq-env/bin/python -m pip install --no-cache-dir --no-deps --require-hashes \
        --no-build-isolation --no-compile -r /tmp/requirements.lock \
    && /opt/mrseq-env/bin/python -m pip install --no-cache-dir --no-deps --require-hashes \
        --only-binary :all: --no-compile -r /tmp/merlinpy-requirements.lock \
    # Patch ED_MRI so default results go to user-writable ~/.cache/edmri/results
    # (or $EDMRI_RESULTS_PATH) instead of root-owned /opt/mrseq-env/src/ED_MRI/results.
    && mv /tmp/src /opt/mrseq-env/src \
    && /opt/mrseq-env/bin/python /tmp/patch-edmri.py /opt/mrseq-env/src/ED_MRI \
    && rm -rf /opt/mrseq-env/src/ED_MRI/.git /opt/mrseq-env/src/tadred/.git \
    && SETUPTOOLS_SCM_PRETEND_VERSION=1.0.0 \
       /opt/mrseq-env/bin/python -m pip install --no-cache-dir --no-deps --no-build-isolation \
        --no-compile -e /opt/mrseq-env/src/ED_MRI -e /opt/mrseq-env/src/tadred \
    # Expose BART's Python bindings (/opt/bart/python, from the bart component)
    # and fetch mikgroup/espirit-python at its pinned commit.
    && site="$(/opt/mrseq-env/bin/python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')" \
    && printf '/opt/bart/python\n' > "${site}/bart.pth" \
    && fetch "https://raw.githubusercontent.com/mikgroup/espirit-python/${ESPIRIT_COMMIT}/espirit.py" \
        "${ESPIRIT_SHA256}" "${site}/espirit.py" \
    && /opt/mrseq-env/bin/python -m ipykernel install --prefix /opt/mrseq-env \
        --name mrseq \
        --display-name "MR Sequence Development (Python $(/opt/mrseq-env/bin/python -c 'import sys; print("%d.%d" % sys.version_info[:2])'))" \
        --env PATH '/opt/mrseq-env/bin:${PATH}' \
        --env PYTHONNOUSERSITE 1 \
        --env BART_TOOLBOX_PATH /opt/bart \
        --env TOOLBOX_PATH /opt/bart \
        --env WORKSHOP_NO_VENV 1 \
        --env TENSORBOARD_PROXY_URL '${SCIDESKTOP_BASE_URL}proxy/%PORT%/' \
    && install -d -m 0755 /out/usr/local/share/jupyter/kernels /out/usr/local/bin /out/opt/scidesktop/manifest.d \
    && mv /opt/mrseq-env/share/jupyter/kernels/mrseq /out/usr/local/share/jupyter/kernels/mrseq \
    && rm -rf /opt/mrseq-env/share/jupyter/kernels/python3 \
    # `%matplotlib widget` needs ipympl's JupyterLab half where the shared
    # JupyterLab looks; a link to the kernel's own copy is always its version.
    && test -f /opt/mrseq-env/share/jupyter/labextensions/jupyter-matplotlib/package.json \
    && install -d -m 0755 /out/usr/local/share/jupyter/labextensions \
    && ln -s /opt/mrseq-env/share/jupyter/labextensions/jupyter-matplotlib \
        /out/usr/local/share/jupyter/labextensions/jupyter-matplotlib \
    # Expose key CLI entry points on /usr/local/bin so terminal workflows and
    # run_pipeline.sh find them directly without activating /opt/mrseq-env.
    && ln -s /opt/mrseq-env/bin/python /out/usr/local/bin/mrseq-python \
    && ln -s /opt/mrseq-env/bin/edmri-optimise /out/usr/local/bin/edmri-optimise \
    && ln -s /opt/mrseq-env/bin/edmri-apply /out/usr/local/bin/edmri-apply \
    && ln -s /opt/mrseq-env/bin/git-lfs /out/usr/local/bin/git-lfs \
    && ln -s /opt/mrseq-env/bin/nbstripout /out/usr/local/bin/nbstripout \
    && ln -s /opt/mrseq-env/bin/jupytext /out/usr/local/bin/jupytext \
    && /opt/mrseq-env/bin/python -c 'import importlib.metadata as m, json, os; pkgs = ("numpy", "scipy", "pypulseq", "MRzeroCore", "sigpy", "torch", "mri-nufft", "finufft", "ismrmrd", "nibabel", "pydicom", "dipy", "SimpleITK", "voxelmorph", "neurite", "medutils-mri", "merlinpy-mri", "merlinth-mri", "jax", "hydra-core", "omegaconf", "ipyniivue", "ipympl"); manifest = {p: m.version(p) for p in pkgs}; manifest["ED_MRI"] = os.environ["EDMRI_COMMIT"][:12]; manifest["TADRED"] = os.environ["TADRED_COMMIT"][:12]; manifest["espirit-python"] = os.environ["ESPIRIT_COMMIT"][:12]; json.dump(manifest, open("/out/opt/scidesktop/manifest.d/mrseq-env.json", "w"))' \
    && cat /out/opt/scidesktop/manifest.d/mrseq-env.json \
    && trim-python-env /opt/mrseq-env \
    && rm -rf /tmp/mamba-root /opt/mrseq-env/conda-meta/history \
    && chmod -R a+rX,go-w /opt/mrseq-env /out

FROM build AS examples
COPY --from=mritogetherthon-src / /examples/etc/scidesktop/home-defaults/mritogetherthon-pipeline/
RUN --mount=type=bind,source=prepare-examples.py,target=/tmp/prepare-examples.py \
    rm -rf /examples/etc/scidesktop/home-defaults/mritogetherthon-pipeline/.git \
           /examples/etc/scidesktop/home-defaults/mritogetherthon-pipeline/.github \
    && /opt/mrseq-env/bin/python /tmp/prepare-examples.py \
        /examples/etc/scidesktop/home-defaults/mritogetherthon-pipeline \
    && chmod -R a+rX,go-w /examples

FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=examples /examples/ /
COPY --from=build /opt/mrseq-env /opt/mrseq-env
COPY --from=build /out/ /

FROM os AS test
COPY --from=bart / /
COPY --from=component / /
COPY --chmod=0644 test.py /tmp/test.py
USER ${NB_UID}
# LLVM OpenMP aborts in CPU topology discovery on Fusion's ARM64 worker.
# Only the build-time checks use a flat topology and a single OpenMP thread.
ENV KMP_TOPOLOGY_METHOD=flat OMP_NUM_THREADS=1
RUN /opt/mrseq-env/bin/python /tmp/test.py \
    && git-lfs --version \
    && edmri-optimise --help >/dev/null \
    && edmri-apply --help >/dev/null \
    && test -r /opt/scidesktop/manifest.d/mrseq-env.json \
    && test -r /etc/scidesktop/home-defaults/mritogetherthon-pipeline/day1/placenta_b_optimisation.ipynb \
    && test -r /etc/scidesktop/home-defaults/mritogetherthon-pipeline/day2/simulation/day2_dwi_epi_simulation.ipynb
