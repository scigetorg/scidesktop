# syntax=docker/dockerfile:1
# Engineering Python analysis kernel at /opt/engineering-env: numpy, scipy,
# pandas, matplotlib, seaborn, scikit-learn, sympy, pint, control, cantera,
# fluids, python-gmsh, meshio, pyvista, trimesh, scikit-fem, openmdao, simpy,
# networkx, h5py, CoolProp, watermark. Installed in its own prefix and
# registered as a Jupyter kernel under /usr/local/share/jupyter/kernels so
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
    micromamba create --yes --root-prefix /tmp/mamba-root --prefix /opt/engineering-env \
        --file "/tmp/$(target-arch conda).lock" \
    && /opt/engineering-env/bin/python -m pip install --no-cache-dir --no-deps --require-hashes \
        --only-binary :all: --no-compile -r /tmp/requirements.lock \
    && /opt/engineering-env/bin/python -m ipykernel install --prefix /opt/engineering-env \
        --name engineering \
        --display-name "Engineering (Python $(/opt/engineering-env/bin/python -c 'import sys; print("%d.%d" % sys.version_info[:2])'))" \
        --env PATH '/opt/engineering-env/bin:${PATH}' \
        --env PYTHONNOUSERSITE 1 \
    && install -d -m 0755 /out/usr/local/share/jupyter/kernels /out/opt/scidesktop/manifest.d \
    && mv /opt/engineering-env/share/jupyter/kernels/engineering /out/usr/local/share/jupyter/kernels/engineering \
    && rm -rf /opt/engineering-env/share/jupyter/kernels/python3 \
    && /opt/engineering-env/bin/python -c 'import importlib.metadata as m, json; pkgs = ("numpy", "scipy", "sympy", "Pint", "control", "Cantera", "CoolProp", "fluids", "gmsh", "meshio", "pyvista", "trimesh", "scikit-fem", "openmdao", "simpy"); json.dump({p: m.version(p) for p in pkgs}, open("/out/opt/scidesktop/manifest.d/engineering-env.json", "w"))' \
    && cat /out/opt/scidesktop/manifest.d/engineering-env.json \
    && trim-python-env /opt/engineering-env \
    && rm -rf /tmp/mamba-root /opt/engineering-env/conda-meta/history \
    && chmod -R a+rX,go-w /opt/engineering-env /out

FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /opt/engineering-env /opt/engineering-env
COPY --from=build /out/ /

FROM os AS test
COPY --from=component / /
USER ${NB_UID}
RUN /opt/engineering-env/bin/python -c 'import json, os, numpy, scipy, pandas, matplotlib, seaborn, sklearn, sympy, pint, control, cantera, CoolProp, fluids, gmsh, meshio, pyvista, trimesh, skfem, openmdao, simpy, networkx, h5py, watermark; spec = json.load(open("/usr/local/share/jupyter/kernels/engineering/kernel.json")); assert os.access(spec["argv"][0], os.X_OK), spec["argv"]; assert spec["env"].get("PYTHONNOUSERSITE") == "1", spec["env"]; print("engineering-env ok:", spec["display_name"])' \
    && /opt/engineering-env/bin/python -m pip check \
    && test -r /opt/scidesktop/manifest.d/engineering-env.json
