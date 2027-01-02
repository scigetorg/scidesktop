# Components: how the image is built

scidesktop is assembled from **components**. Each component is a folder under
`components/` that builds one part of the image on its own, with its own test.
The base image's `images/scidesktop/Dockerfile` only stacks the components' outputs onto the OS layer and sets
image metadata. `docker-bake.hcl` wires the components together and holds every
version. Domain images build on the base; see [images.md](images.md).

```
docker buildx bake                             # every image
docker buildx bake test                        # every component's test
docker buildx bake apptainer-test              # one component's test
python3 test/contract.py static                # the rules below, before building
python3 test/contract.py layers                # the rules below, after building
./test/image-smoke.sh scidesktop               # the assembled image end to end
```

CI runs all of these on every pull request, once on amd64 and once on arm64,
except a pull request that changes only docs/ or the top-level README.md.
A pull request that breaks a rule fails with the rule's code (S1-S11, L1-L5, I1)
and what to change.

## The rules

### Where things go

1. **Everything that belongs here and can be a component is a component.**
   [design.md](design.md) decides what belongs here. Software that installs into its
   own folder (a prefix such as `/opt/apptainer`) is a component, with the files
   that wire it in: startup hooks, command links, shell setup, its Jupyter
   config, its manifest entry.
2. **Distribution packages go in the OS component.** Anything installed with apt
   (spread across `/usr`, integrated with the system, updated by the weekly
   package snapshot) is listed in `components/os-ubuntu/packages/*.txt`.
3. **Python packages for Jupyter go in `jupyter-env`.** There is one Jupyter
   environment; extensions are packages in its `environment.yml`.
4. **The base Dockerfile only assembles (S1, S2).** It may contain `FROM os`,
   one `COPY --link --from=<component> / /` per component, and image metadata (`ENV`,
   `LABEL`, `EXPOSE`, `HEALTHCHECK`, `ENTRYPOINT`, `CMD`, `WORKDIR`, `USER`).
   No `RUN`, no other `COPY`. Environment variables stay here because they are
   image configuration, not files; comment which component each belongs to.

### What a component looks like

```
components/<component>/
  Dockerfile        stages: build (optional), rootfs, component, test
  rootfs/           integration files at their image paths (hooks, links, config)
  ...               anything the build needs (lock files, patches)
```

- **`component` stage, `FROM scratch` (S3):** only the files the component adds to the
  image, at their final paths. The assembly copies it whole.
- **`rootfs` stage:** copies `rootfs/` and removes group and other write
  permission, so the result does not depend on the checkout's umask.
- **`test` stage (S3):** `FROM os`, copies the component in, and checks it works on
  its own. Add a `<component>-test` target to the bake group `test`.
- **Configuration only:** a component that adds no software (settings for
  another component, as `neurodesk-cvmfs`, `neurodesk-agents` and the
  `sciget-*` catalogs do) has just
  the `rootfs`, `component` and `test` stages. Its manifest entry identifies
  what it ships (a key's fingerprint, a file's checksum) where there is no
  version to report.
- **`components/<component>/tests/` (optional, S10):** end-to-end pytest
  checks of the component in an assembled image. `test/image-smoke.sh` runs
  them on each image that adds the component to the image it is `FROM`
  (`SMOKE_ALL_COMPONENTS=1` runs them on every image that holds the
  component). `test/` holds no component's shell suite: its only `*-smoke.sh`
  are `image-smoke.sh` and `browser-smoke.sh`, which check a whole image.
- **Manifest entry (L4):** the component writes `/opt/scidesktop/manifest.d/<component>.json`
  with its versions, detected from what was built.
- **Build `FROM ${UBUNTU_IMAGE}`** (plain Ubuntu of the OS layer's release) and
  install build dependencies there, even when compiling against OS libraries:
  the same release has the same ABI, and OS package updates (snapshot bumps)
  then neither rebuild the component nor change its layer. The test stage runs
  it on the real OS layer and catches any missing library.

### Versions

- **One copy of each version (S4, S5).** Versions, digests and checksums live
  in the Versions section of `docker-bake.hcl`, one variable per line, with a
  `# renovate:` comment above it. Component Dockerfiles declare `ARG NAME` without a
  value; each bake target passes only the ones its component uses. A missing value
  fails the build (`${NAME:?}` in `RUN`).
- **Python pins** live in the component's `environment.yml` or `requirements.in`;
  run the component's `./lock` after changing one. They stay out of the bake
  file on purpose: the build installs only from the lock file (every package,
  exact URL and hash), which `./lock` solves from those files before the build.
  Passing versions from bake would mean solving during the build, so dependency
  versions would drift between builds; generating `environment.yml` from bake
  would add templating for the few top-level pins only, while the lock file
  stays the record of everything installed.
- **Checksums and downloads.** Checksums are not updated by Renovate: update
  the `*_SHA256` variable with its version. A file that differs per
  architecture has one variable per architecture, `NAME_SHA256_AMD64` and
  `NAME_SHA256_ARM64` (S5); update both. Components download and verify
  artefacts through the shared `components/fetch` helper (`fetch <url>
  <sha256> <dest>`), mounted from context `components`.
- **JavaScript packages (S11)** install from a lock committed with its
  `package.json` beside it, with install scripts off (`--ignore-scripts` for npm and pnpm,
  `YARN_ENABLE_SCRIPTS=0` for Yarn and jlpm), in a `RUN` of their own; the
  compile that follows runs as `RUN --network=none`. Renovate refreshes
  each lock monthly (lock file maintenance) and raises npm updates once a
  release is three days old.

### Architectures

Every image is built for amd64 and arm64. One bake run builds one platform:
the machine's own by default, or `PLATFORM=linux/arm64 docker buildx bake`.
CI builds each on a runner of that architecture and joins the two when it
publishes (see [images.md](images.md#ci-and-publishing)).

- **Ask `components/target-arch`, not the machine (S7).** buildx sets
  `TARGETARCH` (`amd64`, `arm64`). `target-arch <naming>` turns it into the
  name an upstream uses: `conda` (`linux-64`, `linux-aarch64`), `uname`
  (`x86_64`, `aarch64`), `node` (`x64`, `arm64`), `deb`, `go`. It fails with a clear message on an
  architecture scidesktop has no build for. A component declares
  `ARG TARGETARCH` and mounts the helper into the `RUN` that needs it:

  ```dockerfile
  ARG TARGETARCH
  RUN --mount=type=bind,from=components,source=target-arch,target=/usr/local/bin/target-arch \
      curl -fsSLO "https://example.org/tool-$(target-arch uname).tar.gz"
  ```

  Nothing calls `uname -m` or `dpkg --print-architecture`. A new naming is a
  line in `target-arch`; a new architecture is a line there, a CI runner, and
  whatever the build then reports missing.
- **A checksum per architecture**, picked by `TARGETARCH`; see
  `components/micromamba/Dockerfile`.
- **A conda lock per architecture (S7).** `./lock` solves `environment.yml`
  for every architecture in one run and writes `linux-64.lock` and
  `linux-aarch64.lock`; the build installs the one for its `TARGETARCH`, and
  fails if a pin is missing from either. The pip lock (`requirements.lock`) is
  one file for all architectures: each pin lists the hashes of every file of
  that version, so `--require-hashes` installs exactly the locked version
  whichever wheel fits.
- **Software without an arm64 build** cannot be in an image. Build it from
  source in the component, or leave it to sciget and Apptainer.

### Shared places

Components meet in a few shared folders. Each file in them has one owner.

| Place | Use | Naming |
| --- | --- | --- |
| `/usr/local/bin/before-notebook.d/` | startup hooks, run in name order by docker-stacks | `NN-<component>`: two-digit order, then the component name |
| `/usr/local/bin/` | command links into the component's prefix | the command's own name |
| `/etc/profile.d/` | login shell setup | `<component>.sh` or the upstream name |
| `/etc/bash.bashrc.d/` | interactive shell setup (all bash terminals) | `<component>.sh` |
| `/etc/csh/cshrc.d/`, `/etc/csh/login.d/` | csh and tcsh setup, sourced by `tcsh`'s `/etc/csh.cshrc` (every shell) and `/etc/csh.login` (login shells); inert in an image without `tcsh` | `<component>.csh` |
| `/etc/jupyter/` | Jupyter server settings, the lowest-priority config folder | `jupyter_server_config.py` is startup's (docker-stacks); `jupyter_server_config.json` is jupyter-env's |
| `/etc/scidesktop/jupyter_server_config.d/` | a component's part of the notebook server's configuration: launcher tiles, proxied services, handlers (S8) | `<component>.py`; it adds to shared settings (`c.ServerProxy.servers.update(...)`) and never assigns them |
| `/usr/local/etc/jupyter/` | the loader of those parts, and server extension switches | `jupyter_server_config.py` is jupyter-env's and only loads the parts; `jupyter_server_config.d/<component>.json` only enables server extensions (Jupyter ignores other settings there) |
| `/usr/local/share/jupyter/kernels/` | notebook kernels from components outside the Jupyter environment | `<component>/` |
| `/usr/local/share/jupyter/labextensions/` | JupyterLab extensions from optional components, which cannot install into the Jupyter environment every image shares; a link into the component's prefix. A kernel with Plotly links its `jupyterlab-plotly` here and carries `nbformat`; without both, Plotly does not draw in a notebook. A kernel's widget package brings its JupyterLab half in the kernel's own prefix (`ipympl` in `preclinical-env`); link that copy, so the two halves always match. A server extension that comes with one is imported from the prefix and switched on in the component's part of the server configuration | the extension's own name |
| `/usr/local/share/code-server/extensions/` | VS Code extensions for every user of an image with code-server: `code-server` links its release's own here and starts on this folder; other components add theirs with `components/code-server/install-extension` ([neurodesktop.md](neurodesktop.md#vs-code)) | `<publisher>.<name>-<version>/` |
| `/etc/sciget/` | sciget's system layer: `config.json` is `sciget`'s, on arm64 a link that its start hook sets ([operator-runbook.md](operator-runbook.md)); `catalogs.json` comes from `sciget-all` in `scidesktop` and may be narrowed by a domain `sciget-*` catalog component ([images.md](images.md#tool-catalogs)) | sciget's file names |
| `/opt/scidesktop/` | scidesktop's own helpers (`run-as-user`, `stop_supervisor.py`, `resource-limits`, owned by `startup`) and `manifest.d/<component>.json` | `<component>.json` |
| `/etc/scidesktop/launcher-links.d/` | JupyterLab launcher tiles | `*.json` for links, with `domain-webapps.json` reserved for the image's default Webapps `url` and `caption` |
| `/etc/scidesktop/modulepath.d/` | executables that print module folders to add to `MODULEPATH`, one per line; run as the user by every shell and at server start, so keep them fast | `NN-<component>`: order of the folders on the path |
| `/etc/scidesktop/home-defaults/` | files copied into each user's home at start, never overwriting the user's own (derived images' default settings) | the path the file should have in the home |
| `/etc/scidesktop/AGENTS.md`, `/etc/claude-code/`, `/etc/codex/`, `/etc/opencode/` | system-level base platform instructions for coding agents (owned by `coding-agents`; user, project and domain guidance takes precedence) | `/etc/scidesktop/AGENTS.md`, `/etc/claude-code/CLAUDE.md`, `/etc/codex/config.toml`, `/etc/opencode/opencode.json` |

The layer check enforces what it can:

The layer rules cover the base's components and those a domain image copies.

- **L1:** no file is written by two components of one image, except that a
  domain `sciget-*` catalog component may override `sciget-all`'s
  `/etc/sciget/catalogs.json` ([images.md](images.md#tool-catalogs)). Two
  domain catalog components still collide and fail L1.
- **L2:** no component file shadows a file in the OS layer.
- **L3:** a folder a component creates must have the same mode and owner as the
  existing one. A linked layer silently replaces the folder's permissions
  otherwise; this is how `/usr/local/share` once became unreadable.
- **L4:** each component has a valid manifest entry.
- **L5:** nothing root-owned is writable by group or others.

What no check can see (two components setting the same option in different
files, or hooks depending on an order) is covered by the naming above, one
owner per setting, and the smoke test.

### Jupyter configuration (S8)

Every component registers with the notebook server the same way, whether it is
in the base (the desktop) or optional (AI Ready, T3 Code): it ships
`/etc/scidesktop/jupyter_server_config.d/<component>.py`. jupyter-env's
`/usr/local/etc/jupyter/jupyter_server_config.py` loads those files in name
order. Jupyter reads that folder after `/etc/jupyter` and before the user's
`~/.jupyter`, so users keep the last word.

A part adds to shared settings and never assigns them:

```python
c.ServerProxy.servers.update({"mytool": {...}})   # not: c.ServerProxy.servers = {...}
```

so the parts do not depend on their order. Kernels go to
`/usr/local/share/jupyter/kernels/<component>`, where Jupyter looks without
being told.

An image that copies a component therefore sets nothing for it. Rule S8 checks
the three ways this used to go wrong: a part with another name, a part that
assigns `c.ServerProxy.servers`, and an image `ENV` with `JUPYTER_CONFIG_PATH`
or `JUPYTER_PATH`.

### What an image holds (I1)

`python3 test/contract.py image <image> [ref]` checks a built image against its
bake target: it has the manifest entry of every component the target (or the
image it is `FROM`) copies, and no manifest entry, prefix (`/opt/<component>`)
or `rootfs/` file of any other component. This is the check that keeps
optional components out of the base. `test/image-smoke.sh` runs it first.

### What a component needs (S9)

A component that only works with another in the same image lists it in
`components/<component>/needs`, one name per line (`a | b` when either will do;
`#` starts a comment):
`acp-adapters` runs on code-server's Node.js, `jupyterlab-slurm` shows the
`slurm` queue. `python3 test/contract.py static` fails any image that holds a
component without what it needs, so a component can move between images
safely. The core every image holds (`jupyter-env`, `lmod`, `sciget`) is listed
too where it is used, so the file says what the component relies on.

### Each component is tested once

`test/image-smoke.sh <image>` runs the tests of each component the image
adds to the image it is `FROM` (`python3 test/contract.py added <image>`):
the base tests its components, a domain image only its own, since it holds
the base's layers unchanged. `python3 test/contract.py surfaces <image>`
decides whether the image needs the full base session suite
(`test/core/test_smoke.py` when added components touch startup hooks, shell
profiles, home defaults, modulepath, CVMFS, or desktop menus) or the
lightweight base-integrity check (`test/core/test_flavour.py`). Every image
also runs the server and hygiene checks (`test/core/test_common.py`), its
notebook/sciget checks (`test/core/test_notebook_sciget.py`) and
foreign-UID/loopback checks (`test/core/test_hpc.py`).
`SMOKE_ALL_COMPONENTS=1` tests every component an image holds, and
`SMOKE_FULL_BASE=1` forces `test/core/test_smoke.py` on any image.

### Order and layers

The assembly copies components from least to most frequently changed. Each `COPY
--link` layer depends only on its own component, so updating one component leaves every
other component's layer identical; nodes download only what changed. Keep new components
in that order.

## Adding a component

1. `components/<component>/Dockerfile` with `rootfs`, `component` and `test` stages (copy
   an existing component, e.g. `components/lmod`), and `rootfs/` for its integration files.
2. Versions in `docker-bake.hcl` with `# renovate:` comments; targets `<component>`
   and `<component>-test`; add `<component>-test` to group `test`. CI finds
   the component by its folder: nothing to add to the workflows.
3. If it goes into the image: add it to the `scidesktop` target's contexts and
   one `COPY --link --from=<component> / /` line to `images/scidesktop/Dockerfile`.
   If only some images want it (an optional component, see
   [images.md](images.md#optional-components)): add the context and the `COPY`
   line to those images instead. Nothing else: its Jupyter part, kernels,
   hooks and tests come with it.
4. A Renovate group for `components/<component>/**` and its dependency names.
5. `python3 test/contract.py static`, build, `python3 test/contract.py layers`,
   `./test/image-smoke.sh <image>`.
