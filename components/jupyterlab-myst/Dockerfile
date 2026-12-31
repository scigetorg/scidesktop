# syntax=docker/dockerfile:1
# MyST Markdown renderer for JupyterLab and standalone RISE
# (jupyter-book/jupyterlab-myst, BSD-3-Clause) at /opt/jupyterlab-myst,
# built from a pinned upstream release tag against jupyter-env's JupyterLab
# and RISE core metadata, with @jupyter/ydoc pinned to YDoc 4 and anchored
# heading-deduplication and JupyterLab 4.6 navigation patches applied before
# compiling TypeScript. Included in the scidesktop base image.

ARG NODE_VERSION
ARG UBUNTU_IMAGE

FROM mirror.gcr.io/library/node:${NODE_VERSION} AS build
ARG JUPYTERLAB_MYST_VERSION
ARG JUPYTERLAB_RISE_VERSION
ARG MYST_PNPM_VERSION
ARG MYST_YDOC_VERSION
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY --from=jupyterlab-myst-src . /src
COPY --from=jupyterlab-rise-src app /tmp/rise/app
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml /tmp/myst-lock/
COPY patch_jupyterlab_myst.py /tmp/patch_jupyterlab_myst.py
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=cache,target=/root/.npm \
    --mount=type=cache,target=/root/.local/share/pnpm/store \
    : "${JUPYTERLAB_MYST_VERSION:?}" "${JUPYTERLAB_RISE_VERSION:?}" \
      "${MYST_PNPM_VERSION:?}" "${MYST_YDOC_VERSION:?}" \
    && export PATH="${PATH}:/opt/conda/bin" \
    # Fail loudly if jupyter-env's jupyterlab_rise, JupyterLab's @jupyter/ydoc major,
    # or our committed lockfile drifts from docker-bake.hcl.
    && /opt/conda/bin/python -c 'import importlib.metadata as m, json, pathlib, re; rise = m.version("jupyterlab_rise"); assert rise == "'"${JUPYTERLAB_RISE_VERSION}"'", rise; jlab_ydoc = (json.loads(pathlib.Path("/opt/conda/share/jupyter/lab/static/package.json").read_text()).get("resolutions") or {}).get("@jupyter/ydoc", ""); mm = re.search(r"(\d+)\.", jlab_ydoc); assert mm and "'"${MYST_YDOC_VERSION}"'".split(".")[0] == mm.group(1), (jlab_ydoc, "'"${MYST_YDOC_VERSION}"'"); src_pkg = json.loads(pathlib.Path("/src/package.json").read_text()); lock_pkg = json.loads(pathlib.Path("/tmp/myst-lock/package.json").read_text()); assert src_pkg["version"] == "'"${JUPYTERLAB_MYST_VERSION}"'", src_pkg["version"]; assert lock_pkg["version"] == "'"${JUPYTERLAB_MYST_VERSION}"'", lock_pkg["version"]; assert (lock_pkg.get("dependencies") or {}).get("@jupyter/ydoc") == "'"${MYST_YDOC_VERSION}"'"' \
    # The committed workspace file is upstream's with overrides added and a
    # longer release-age hold; ./lock writes it.
    && /opt/conda/bin/python -c 'import sys, yaml; up, ours = (yaml.safe_load(open(p)) for p in sys.argv[1:]); assert {k: v for k, v in up.items() if k not in ("overrides", "minimumReleaseAge")} == {k: v for k, v in ours.items() if k not in ("overrides", "minimumReleaseAge")}, "run ./lock"; assert up["overrides"].items() <= ours["overrides"].items(), "run ./lock"' /src/pnpm-workspace.yaml /tmp/myst-lock/pnpm-workspace.yaml \
    && cp /tmp/myst-lock/package.json /tmp/myst-lock/pnpm-lock.yaml /tmp/myst-lock/pnpm-workspace.yaml /src/ \
    && /opt/conda/bin/python /tmp/patch_jupyterlab_myst.py /src \
    # npm and pnpm install exactly their pins and run no install script; the
    # build has no network.
    && npm install --ignore-scripts --no-audit --no-fund -g "pnpm@${MYST_PNPM_VERSION}" \
    && cd /src \
    && CI=true pnpm install --frozen-lockfile --ignore-scripts --store-dir /root/.local/share/pnpm/store \
    # Both packages import this file by the name it has in markdown-it 13.
    && sed -i "s#markdown-it/lib/common/utils\.js#markdown-it/lib/common/utils.mjs#" \
        node_modules/.pnpm/myst-to-html@*/node_modules/myst-to-html/dist/utils.js \
        node_modules/.pnpm/markdown-it-dollarmath@*/node_modules/markdown-it-dollarmath/dist/index.js
RUN --network=none --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    export PATH="${PATH}:/opt/conda/bin" \
    && cd /src \
    && installed_ydoc="$(/opt/conda/bin/python -c 'import json, pathlib; print(json.loads(pathlib.Path("/src/node_modules/@jupyter/ydoc/package.json").read_text())["version"])')" \
    && test "${installed_ydoc}" = "${MYST_YDOC_VERSION}" \
    && CI=true pnpm run build:css \
    && CI=true pnpm run build:lib \
    && jupyter-builder build --core-package-file=/tmp/rise/app/package.json . \
    && labextension=/out/opt/jupyterlab-myst/lib/share/jupyter/labextensions/jupyterlab-myst \
    && install -d -m 0755 /out/opt/jupyterlab-myst/lib/jupyterlab_myst "$(dirname "${labextension}")" \
    && cp /src/jupyterlab_myst/__init__.py /src/jupyterlab_myst/notary.py \
        /out/opt/jupyterlab-myst/lib/jupyterlab_myst/ \
    && /opt/conda/bin/python -c 'import json, pathlib; v = json.loads(pathlib.Path("/src/package.json").read_text())["version"]; pathlib.Path("/out/opt/jupyterlab-myst/lib/jupyterlab_myst/_version.py").write_text(f"__version__ = {v!r}\n")' \
    && cp -a /src/jupyterlab_myst/labextension "${labextension}" \
    && find /out/opt/jupyterlab-myst -name __pycache__ -prune -exec rm -rf {} + \
    && find /out/opt/jupyterlab-myst -type f \( -name "*.js.map" -o -name "*.css.map" \) -delete \
    && PYTHONDONTWRITEBYTECODE=1 /opt/conda/bin/python -c 'import pathlib, py_compile; root = pathlib.Path("/out/opt/jupyterlab-myst/lib"); [py_compile.compile(str(p), dfile=str(pathlib.Path("/opt/jupyterlab-myst/lib") / p.relative_to(root)), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH) for p in sorted((root / "jupyterlab_myst").rglob("*.py"))]' \
    && test -f "${labextension}/package.json" \
    && test -n "$(find "${labextension}/static" -type f -name 'remoteEntry*.js')" \
    && install -m 0644 /src/LICENSE /out/opt/jupyterlab-myst/LICENSE \
    && install -d -m 0755 /out/usr/local/share/jupyter/labextensions /out/opt/scidesktop/manifest.d \
    && ln -s /opt/jupyterlab-myst/lib/share/jupyter/labextensions/jupyterlab-myst \
        /out/usr/local/share/jupyter/labextensions/jupyterlab-myst \
    && /opt/conda/bin/python -c 'import json, pathlib; v = json.loads(pathlib.Path("/src/package.json").read_text())["version"]; yv = json.loads(pathlib.Path("/src/node_modules/@jupyter/ydoc/package.json").read_text())["version"]; pathlib.Path("/out/opt/scidesktop/manifest.d/jupyterlab-myst.json").write_text(json.dumps({"jupyterlab-myst": v, "myst-ydoc": yv}) + "\n")' \
    && chmod -R a+rX,go-w /out

# Integration files from rootfs/ at their image paths, readable and without
# group or other write permission whatever the checkout's umask.
FROM ${UBUNTU_IMAGE} AS rootfs
COPY rootfs/ /rootfs/
RUN chmod -R a+rX,go-w /rootfs

FROM scratch AS component
COPY --from=rootfs /rootfs/ /
COPY --from=build /out/ /

FROM os AS test
ARG JUPYTERLAB_MYST_VERSION
COPY --from=component / /
USER ${NB_UID}
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    --mount=type=bind,from=jupyter-env,source=/usr/local/etc/jupyter,target=/usr/local/etc/jupyter \
    : "${JUPYTERLAB_MYST_VERSION:?}" \
    && PATH="/opt/conda/bin:${PATH}" /opt/conda/bin/python -W error::UserWarning -c 'import pathlib, sys; sys.path.append("/opt/jupyterlab-myst/lib"); import jupyterlab_myst; from jupyterlab_myst.notary import MySTNotebookNotary; import nbformat; assert jupyterlab_myst.__version__ == "'"${JUPYTERLAB_MYST_VERSION}"'", jupyterlab_myst.__version__; n = MySTNotebookNotary(); nb = nbformat.v4.new_notebook(cells=[nbformat.v4.new_markdown_cell("# Hi", metadata={"user_expressions": [{"result": {"status": "ok"}}]})]); assert n.check_cells(nb) is False; bundle = "\n".join(p.read_text(errors="ignore") for p in pathlib.Path("/usr/local/share/jupyter/labextensions/jupyterlab-myst/static").glob("*.js")); assert "data-jupyter-id" in bundle; assert ".jp-NotebookPanel, .jp-MarkdownViewer, .reveal" in bundle' \
    && labs="$(PATH="/opt/conda/bin:${PATH}" jupyter labextension list 2>&1)" \
    && printf '%s\n' "${labs}" \
    && printf '%s\n' "${labs}" | grep -q "jupyterlab-myst .*enabled.*OK" \
    && ! printf '%s\n' "${labs}" | grep -q "jupyterlab-myst .*not compatible" \
    && test -r /opt/scidesktop/manifest.d/jupyterlab-myst.json
# The renderer's bundled libraries are at or above the releases that fix
# their published advisories.
RUN --mount=type=bind,from=jupyter-env,source=/opt/conda,target=/opt/conda \
    /opt/conda/bin/python -c 'import json, re; minimum = {"csv-parse": "7.0.2", "katex": "0.16.21", "linkify-it": "5.0.2", "markdown-it": "14.3.3", "nanoid": "5.1.16"}; v = lambda s: tuple(int(n) for n in re.findall(r"\d+", s)[:3]); bundled = json.load(open("/usr/local/share/jupyter/labextensions/jupyterlab-myst/static/third-party-licenses.json"))["packages"]; old = [(p["name"], p["versionInfo"]) for p in bundled if p["name"] in minimum and v(p["versionInfo"]) < v(minimum[p["name"]])]; assert not old, old; assert minimum.keys() <= {p["name"] for p in bundled}'
