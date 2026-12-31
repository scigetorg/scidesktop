# Images: the base and domain images

This repository builds a family of images, as
[docker-stacks](https://github.com/jupyter/docker-stacks) does. `images/scidesktop`
is the base: the components assembled on the OS layer (see
[components.md](components.md)). Every other folder in `images/` is a domain image
that builds on it and adds what its community needs.

```
images/
  scidesktop/      the base; includes all sciget domains (sciget-all),
                   Slurm + jupyterlab-slurm, sciget-jobs, VS Code (code-server,
                   vscode-core, vscode-coding-agents), DataLad, workflow
                   engines (Nextflow, nf-test, Viash, Snakemake), Lightcone,
                   astra-viewer, VirtualGL, scigethelpers-cli, coding agents,
                   ACP adapters, Notebook Intelligence, T3 Code and T3 Connect
  microdesktop/    FROM scidesktop, plus sciget-microscopy,
                   jupyterlab-neuroglancer, jupyterlab-niivue, jupyterlab-h5web,
                   openmetadata-link, microscopy-env, microscopy-agents,
                   clowder and jupyterlab-clowder: microscopy
  datadesktop/     FROM scidesktop, plus sciget-datascience, openmetadata-link,
                   datascience-env, jupyterlab-tabular-viewer and ai-ready:
                   general data science and the AI Ready workshop
  dermdesktop/     FROM scidesktop, plus sciget-dermatology,
                   jupyterlab-neuroglancer, jupyterlab-niivue and
                   dermatology-env: dermatology
  ecodesktop/      FROM scidesktop, plus sciget-ecology,
                   jupyterlab-geojson, jupyterlab-h5web and ecology-env:
                   ecology
  preclinicaldesktop/
                   FROM scidesktop, plus sciget-preclinical, vscode-niivue,
                   jupyterlab-niivue and preclinical-env: preclinical imaging
  molecularimagingdesktop/
                   FROM scidesktop, plus sciget-molecular-imaging,
                   vscode-niivue, jupyterlab-niivue and
                   molecular-imaging-env: molecular imaging
  genomicsdesktop/ FROM scidesktop, plus sciget-genomics, viash-hub,
                   jupyterlab-h5web, genomics-env and genomics-agents: genomics
                   and single-cell
  omopdesktop/     FROM scidesktop, plus sciget-omop, omop-env,
                   jupyterlab-tabular-viewer, omop-runtime and
                   omop-agents: OMOP VRE
  neurodesktop/    FROM scidesktop, plus sciget-neuroimaging,
                   vscode-niivue, jupyterlab-niivue,
                   jupyterlab-freebrowse, neurodesk-agents, neuroimaging-env
                   and neurodesk-compat: neuroimaging
  mrseqdesktop/    FROM scidesktop, plus vscode-niivue, jupyterlab-niivue,
                   jupyterlab-seqeyes, jupyterlab-h5web, bart, julia and
                   mrseq-env: MR sequence development
  molecularmodelingdesktop/
                   FROM scidesktop, plus sciget-molecular-modeling and
                   molecular-modeling-env: molecular modeling
  engineeringdesktop/
                   FROM scidesktop, plus sciget-engineering and
                   engineering-env: engineering
  astronomydesktop/
                   FROM scidesktop, plus sciget-astronomy and
                   astronomy-env: astronomy
```

| Component | scidesktop | microdesktop | datadesktop | dermdesktop | ecodesktop | preclinicaldesktop | molecularimagingdesktop | genomicsdesktop | omopdesktop | neurodesktop | mrseqdesktop | molecularmodelingdesktop | engineeringdesktop | astronomydesktop |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| core base (`startup`, `lmod`, `apptainer`, `selkies`, `voxl`, `jupyter-env`, `sciget`, `slurm`, `jupyterlab-myst`, `jupyterlab-slurm`) | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes |
| `neurodesk-cvmfs`, `eessi-cvmfs`, `neurocontainer-icons` (`neurodesk.ardc.edu.au` and EESSI `software.eessi.io` CVMFS configs, Lmod hooks, `eessi-launch`, `eessi-catalog` syncing `<domain>/eessi.json`, curated shortcuts and NeuroContainers recipe icons in **Applications**) | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes |
| `virtualgl`, `datalad`, `sciget-jobs`, `workflow-engines`, `lightcone`, `astra-viewer`, `scigethelpers-cli`, `jupyterlab-scigethelpers` | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes |
| `rclone`, `gh`, `aria2`, `tcsh` (data transfer, GitHub CLI and C shell) | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes |
| `code-server`, `vscode-core`, `vscode-coding-agents` ([neurodesktop.md](neurodesktop.md#vs-code)) | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes |
| `sciget-all` ([tool catalogs](#tool-catalogs)) | yes | narrowed | narrowed | narrowed | narrowed | narrowed | narrowed | narrowed | narrowed | narrowed | yes | narrowed | narrowed | narrowed |
| `coding-agents`, `t3-code`, `antigravity-acp` ([coding-agents.md](coding-agents.md)), `t3-connect` ([t3-connect.md](t3-connect.md)), `notebook-intelligence` | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes |
| `acp-adapters` ([jupyter-ai.md](jupyter-ai.md#the-adapters-for-codex-and-claude-code)) | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes |
| `sciget-neuroimaging` ([tool catalogs](#tool-catalogs)) | no | no | no | no | no | no | no | no | no | yes | no | no | no | no |
| `sciget-microscopy`, `microscopy-env`, `microscopy-agents`, `clowder`, `jupyterlab-clowder` ([tool catalogs](#tool-catalogs)) | no | yes | no | no | no | no | no | no | no | no | no | no | no | no |
| `jupyterlab-neuroglancer` ([viewers.md](viewers.md)) | no | yes | no | yes | no | no | no | no | no | no | no | no | no | no |
| `sciget-datascience` ([tool catalogs](#tool-catalogs)) | no | no | yes | no | no | no | no | no | no | no | no | no | no | no |
| `datascience-env` | no | no | yes | no | no | no | no | no | no | no | no | no | no | no |
| `sciget-dermatology`, `dermatology-env` ([tool catalogs](#tool-catalogs)) | no | no | no | yes | no | no | no | no | no | no | no | no | no | no |
| `sciget-ecology`, `ecology-env` ([tool catalogs](#tool-catalogs)) | no | no | no | no | yes | no | no | no | no | no | no | no | no | no |
| `jupyterlab-geojson` ([viewers.md](viewers.md)) | no | no | no | no | yes | no | no | no | no | no | no | no | no | no |
| `jupyterlab-h5web` ([viewers.md](viewers.md)) | no | yes | no | no | yes | no | no | yes | no | no | yes | no | no | no |
| `openmetadata-link` ([operator-runbook.md](operator-runbook.md)) | no | yes | yes | no | no | no | no | no | no | no | no | no | no | no |
| `sciget-preclinical`, `preclinical-env` ([tool catalogs](#tool-catalogs)) | no | no | no | no | no | yes | no | no | no | no | no | no | no | no |
| `sciget-molecular-imaging`, `molecular-imaging-env` ([tool catalogs](#tool-catalogs)) | no | no | no | no | no | no | yes | no | no | no | no | no | no | no |
| `sciget-genomics`, `viash-hub`, `genomics-env`, `genomics-agents` ([tool catalogs](#tool-catalogs)) | no | no | no | no | no | no | no | yes | no | no | no | no | no | no |
| `sciget-omop`, `omop-env`, `omop-runtime`, `omop-agents` ([tool catalogs](#tool-catalogs)) | no | no | no | no | no | no | no | no | yes | no | no | no | no | no |
| `jupyterlab-niivue` ([viewers.md](viewers.md)) | no | yes | no | yes | no | yes | yes | no | no | yes | yes | no | no | no |
| `vscode-niivue` ([viewers.md](viewers.md)) | no | no | no | no | no | yes | yes | no | no | yes | yes | no | no | no |
| `jupyterlab-tabular-viewer` ([viewers.md](viewers.md)) | no | no | yes | no | no | no | no | no | yes | no | no | no | no | no |
| `ai-ready` ([ai-ready.md](ai-ready.md)) | no | no | yes | no | no | no | no | no | no | no | no | no | no | no |
| `jupyterlab-freebrowse`, `neuroimaging-env`, `neurodesk-compat` ([viewers.md](viewers.md), [neurodesktop.md](neurodesktop.md)) | no | no | no | no | no | no | no | no | no | yes | no | no | no | no |
| `neurodesk-agents` ([neurodesktop.md](neurodesktop.md)) | no | no | no | no | no | no | no | no | no | yes | no | no | no | no |
| `jupyterlab-seqeyes` ([viewers.md](viewers.md)), `bart`, `julia`, `mrseq-env` | no | no | no | no | no | no | no | no | no | no | yes | no | no | no |
| `sciget-molecular-modeling`, `molecular-modeling-env` ([tool catalogs](#tool-catalogs)) | no | no | no | no | no | no | no | no | no | no | no | yes | no | no |
| `sciget-engineering`, `engineering-env` ([tool catalogs](#tool-catalogs)) | no | no | no | no | no | no | no | no | no | no | no | no | yes | no |
| `sciget-astronomy`, `astronomy-env` ([tool catalogs](#tool-catalogs)) | no | no | no | no | no | no | no | no | no | no | no | no | no | yes |

## How a domain image gets the base

A domain image's Dockerfile starts from the base under a name only bake
defines:

```dockerfile
FROM scidesktop-base
```

and its bake target hands that name the base built in the same run:

```hcl
target "microdesktop" {
  inherits = ["_common"]
  context  = "images/microdesktop"
  contexts = {
    scidesktop-base = "target:scidesktop"
    ...
  }
  tags   = [MICRODESKTOP_IMAGE]
  output = ["type=docker"]
}
```

`docker buildx bake microdesktop` therefore builds scidesktop first (or takes
it from the cache), then microdesktop on top. Nothing is pulled from or pushed
to a registry, and a change to the base rebuilds and retests every image in the
same CI run. A plain `docker build` of the folder fails, because no image called
`scidesktop-base` exists outside bake; that is deliberate, so an image never
builds on a stale base by accident. (`FROM scidesktop` would not fail: bake
loads the base into the local image store as `scidesktop:latest`, and a plain
build would take whatever version is stored there.)

## Optional components

Some software is a component but does not belong in every image: the AI Ready
workshop adds 2.6 GB and background services, and `code-server` with its VS Code
extensions adds over 2 GB. Such a component lives in `components/`
like any other, with its own test, and stays out of the base's assembly. The
domain images that want it copy it the way the assembly does:

```dockerfile
FROM scidesktop-base

COPY --link --from=sciget-datascience / /
COPY --link --from=ai-ready / /
```

```hcl
contexts = {
  scidesktop-base    = "target:scidesktop"
  sciget-datascience = "target:sciget-datascience"
  ai-ready           = "target:ai-ready"
}
```

Those two places are all an image writes for a component. The component
brings the rest: its Jupyter tiles and services
([one mechanism for every component](components.md#jupyter-configuration-s8)),
its kernels, start hooks, home defaults, manifest entry and smoke test.

A component can be configuration only, with no software of its own:
`sciget-microscopy` is one catalog JSON file for `sciget`, and
`neurodesk-agents` supplies one community's defaults for `coding-agents`
through that component's
[extension points](coding-agents.md#extending-them-in-a-domain-image). A
community's defaults then stay out of the generic component, and the image
still only assembles.

Several images can copy the same component,
and nodes download its layer once. An image gets the components of the
image it is `FROM` and must not copy them again. Rule S6 checks the `COPY` line,
the bake context, and that nothing is copied twice. The layer rules (L1 to L5)
cover every component an image copies, so an optional component may not
overwrite a file of the base's components either (with one explicit exception:
domain `sciget-*` catalog components may override `sciget-all`'s
`/etc/sciget/catalogs.json`). Rule I1 checks the built
image: it holds its components and no file of any other, which is what keeps
optional components out of `scidesktop`.

An optional component keeps to its own prefix (`/opt/<component>`) and the
[shared places](components.md#shared-places).

## Tool catalogs

sciget offers the tools of its catalogs. The catalogs every user of an image
gets are sciget's system layer, one file: `/etc/sciget/catalogs.json`. The base
image copies `sciget-all` so plain `scidesktop` offers every published domain
catalog; a domain image narrows the list by copying its own catalog component
over `/etc/sciget/catalogs.json`:

| Component | Catalogs | Also |
| --- | --- | --- |
| `sciget-all` (in `scidesktop`) | `neuroimaging`, `microscopy`, `datascience`, `dermatology`, `preclinical`, `molecular-imaging`, `genomics`, `omop`, `ecology`, `engineering` | the module folders of containers on the Neurodesk CVMFS repository |
| `sciget-neuroimaging` | `neuroimaging` | |
| `sciget-microscopy` | `microscopy` | |
| `sciget-datascience` | `datascience` | |
| `sciget-dermatology` | `dermatology` | |
| `sciget-ecology` | `ecology` | |
| `sciget-preclinical` | `preclinical` | |
| `sciget-molecular-imaging` | `molecular-imaging` | |
| `sciget-genomics` | `genomics` | |
| `sciget-omop` | `omop` (priority 1) + `datascience` (priority 2) | |
| `sciget-molecular-modeling` | `molecular-modeling` (priority 1, EESSI tools only) + `datascience` (priority 2) | |
| `sciget-engineering` | `engineering` (priority 1) + `datascience` (priority 2) | |
| `sciget-astronomy` | `astronomy` (priority 1, EESSI tools only) + `datascience` (priority 2) | |

`scidesktop` therefore offers neuroimaging, microscopy, datascience, dermatology, preclinical, molecular-imaging, genomics, omop, ecology and engineering tools out
of the box (`components/sciget-all/tests/`). An image with `sciget-microscopy`
overrides `/etc/sciget/catalogs.json` so only the `microscopy` catalog is
configured and every offered tool comes from it; each `sciget-<domain>`
component likewise configures only its own catalog, and its tests
(`components/sciget-<domain>/tests/`, the checks in `test/harness/catalog.py`)
check that sciget offers that catalog's tools and nothing outside it. Copying two domain catalog components into
one image still fails rule L1.

These catalogs are published by the
[sciget catalog service](https://apps-catalog.scigetorg.workers.dev/domains.json).
A new domain there becomes an image here with a component like
`components/sciget-microscopy` (one JSON file) and its two-line test class.

## What a domain image may do

Choose components and add configuration, branding and hooks for its community,
within [design.md](design.md), which decides what software belongs here. What can
be a component is better as one: the images here only assemble, and their tool catalog is a component
([Tool catalogs](#tool-catalogs)). The base is built as the notebook
user, so switch to `USER root` for system changes and end with `USER ${NB_UID}`.

What it should not do is work around the base. A change every image would want
(a bug fix, a new extension point, a component) goes into `components/` as its
own change, so all images get it.

The contract test (`python3 test/contract.py static`, rule S6) checks that each
folder in `images/` has a bake target of the same name in the `default` group,
built from that folder, and that the stage a domain image builds starts from
`<image>-base` for another image in `images/`, handed in as a bake target.
A component it copies must be copied whole and be a bake context of the image.

## Adding an image

1. Copy `images/microdesktop` to `images/<name>` and change the names in its
   `Dockerfile` and `README.md`.
2. In `docker-bake.hcl`: a variable `<NAME>_IMAGE` for its tag (list it in
   `NOT_RENOVATED` in `test/contract.py`), a target like `microdesktop`'s, and
   the target in group `default`.
3. `python3 test/contract.py static`, `docker buildx bake <name>`,
   `./test/image-smoke.sh <name>`.
4. If the image has behaviour of its own to check, add an executable
   `images/<name>/smoke.sh` that takes the image as its argument. It is for
   what only this image does: the components' checks already run (see
   [Smoke tests](#smoke-tests)).
5. Add its name to the `smoke` job's `image` list in
   `.github/workflows/_image-build.yml`.
6. To publish it, add its name to `PUBLISH` in `.github/workflows/image.yml`.

## Smoke tests

`./test/image-smoke.sh <image> [ref]` runs every end-to-end check of one image:

1. `test/contract.py image`: the image holds its components and nothing of any
   other (rule I1).
2. Base-integrity, notebook/sciget, and foreign-UID checks, the pytest tests
   in `test/core/`:
   - `test_common.py` on every image: the notebook server, its extensions and
     settings, shared folders, and image hygiene (SUID/SGID, file
     capabilities, `NoNewPrivs`, security package floors).
   - `test_smoke.py` on the base image and any domain image whose added
     components touch startup hooks, shell profiles, home defaults, modulepath,
     CVMFS, or desktop menus (`python3 test/contract.py surfaces <image>`
     returns `full`): the desktop and its restarts, shells and prompts,
     Apptainer, CVMFS modes, JupyterHub spawn and application launches.
     `SMOKE_APPTAINER=0` skips the Apptainer run, which pulls `SMOKE_ALPINE`
     (default `alpine:3.22`); `SMOKE_BUILD=1` also builds a container in a
     privileged one.
   - `test_security_profiles.py` on `scidesktop` (or on any image when
     `SMOKE_SECURITY_PROFILES=1`): verifies `deploy/seccomp-apptainer.json`
     and `deploy/apparmor-scidesktop` at runtime.
   - `test_flavour.py` on domain images whose added components only add
     kernels, catalogs, Jupyter server config parts, or VS Code extensions
     (`surfaces` returns `flavour`): the desktop route, loopback-only
     listeners and the manifest. Set `SMOKE_FULL_BASE=1` to run
     `test_smoke.py` on any image.
   - `test_notebook_sciget.py` and `test_hpc.py` on every image.
3. The checks of each component the image adds to the image it is `FROM`
   (`test/contract.py added`): the pytest tests in
   `components/<component>/tests/`. Set `SMOKE_ALL_COMPONENTS=1` to run the
   checks of every component the image holds (read from
   `/opt/scidesktop/manifest.d`).
4. `images/<image>/smoke.sh`, when the image has checks of its own.

The pytest tests of steps 2 and 3 run in one `python3 -m pytest`, except
`components/ai-ready/tests/`: its two tests take about 6 minutes together,
so they run in a second `python3 -m pytest` beside the first, one per
pytest-xdist worker (`SMOKE_PARALLEL_AI_READY=0` runs them in the first).
`SMOKE_PART=ai-ready` runs only these, and `SMOKE_PART=common` every other
check: CI runs datadesktop's checks as these two parts, on a runner each. Both need
`pip install --require-hashes -r test/requirements.txt` in the environment
whose `python3` runs `test/image-smoke.sh`. The first runs over four
pytest-xdist workers, each test file in one worker (`SMOKE_WORKERS=<n>`
sets the number, `0` runs them in one process). When the AI Ready test runs
beside it, which takes the CPUs, it uses no workers unless `SMOKE_WORKERS`
is set. To run some of them alone:

```bash
python3 -m pytest test/core/test_common.py test/core/test_smoke.py --ref scidesktop
```

On Fusion, rootless Docker exposes the sidecar's cgroup to nested containers.
The smoke job sets `SMOKE_SPAWNER_LIMITS=1` so sessions also receive their
requested CPU count and memory in bytes through KubeSpawner's `CPU_LIMIT`
and `MEM_LIMIT`. These tell applications how to size the session. The kernel
enforces the sidecar's aggregate limits. The base image job separately checks
automatic detection against the live cgroup without those variables.
GitHub-hosted runners exercise Docker's per-container limits directly.

The tests in one worker share one running session (the `session` fixture in
`conftest.py`), and
a test that stops, restarts or starts the image differently gets a container
of its own (`new_session`). The domain environment tests
(`components/<domain>-env/tests/`) share a second session, `eessi_session`,
started with a stub EESSI module tree mounted so the domain's EESSI tools
appear in **Applications**. The JupyterLab viewer tests share `viewer_session` (a nested URL
with JupyterHub's Content-Security-Policy) and the VS Code extension tests
share `vscode_session` (a nested URL and no network). A check that starts
an agent, which writes its state to the home, runs in a container of its own
(`run_once`, `docker run --rm` after the start hooks), and so do the
workflow engine and Viash Hub checks, with no network. The AI Ready test
publishes its session on a free port of the host and reaches it from there
under a name that is not loopback. The CVMFS tests
(`components/{eessi,neurodesk}-cvmfs/tests/`) start one that mounts the
repository itself; they need `/dev/fuse` and the network to the mirrors, and
skip the mount (`NOT TESTED`) without `/dev/fuse` or with `SMOKE_CVMFS_MOUNT=0`.

The component shell suites (`test/<component>-smoke.sh`) are gone: every
component's end-to-end checks are pytest tests in
`components/<component>/tests/`, and contract rule S10 fails a new
`test/*-smoke.sh` other than `image-smoke.sh` and `browser-smoke.sh`, which
check a whole image.

An image therefore lists no smoke tests. Copying `ai-ready` into an image is
what makes `components/ai-ready/tests/` run on it.

## CI and publishing

`.github/workflows/image.yml` finds the images by their folders, so a new
image is built and cached on amd64 and arm64 without a change to the workflow.
The `smoke` job lists the images by name, and `test/contract.py static` keeps
that list equal to the folders.

- **BuildKit cache:** CI stores BuildKit caches in GHCR under
  `ghcr.io/<owner>/scidesktop-cache` (`.github/scripts/bake-args`). Each
  component has separate `<component>-<arch>` and `<component>-test-<arch>`
  tags so `bake test` and `bake scidesktop` never overwrite each other's cache
  index, and both targets read from both tags. `scidesktop` and each domain
  image cache their assembly with `mode=min` under `<image>-<arch>`; domain
  images are baked together in one pass. Only
  non-PR runs on `main` write cache tags; pull requests and
  `privileged-smoke.yml` read only. Make
  the `scidesktop-cache` GHCR package public after its first push so fork PRs
  can read it anonymously ([operator-runbook.md](operator-runbook.md#ghcr-build-cache-package)).
  Inside each `.github/workflows/_image-build.yml` job, built images are
  exported to an ephemeral loopback `registry:2` on an OS-assigned port
  (`LOCAL_REGISTRY`, with `BUILDX_NO_DEFAULT_ATTESTATIONS=1`). This avoids
  retransferring shared `scidesktop` layers in Docker export tarballs on load
  into `dockerd`, lets `main` builds copy candidate tags directly from
  `LOCAL_REGISTRY` to GHCR with `crane` without unpacking all images into
  `dockerd`, and lets Trivy scan via `--image-src remote` without full
  `docker save` tarballs. The build job splits that registry
  (`.github/scripts/split-registry`) into an `images-<arch>-common` artifact,
  holding the blobs two or more images share, and one `images-<arch>-<image>`
  artifact per image with the rest. One `smoke` job per image and architecture
  downloads common plus its own image and pulls it; one `scan` job per
  architecture downloads them all.
- **Pull requests:** `.github/workflows/image.yml` invokes
  `.github/workflows/_image-build.yml` with `packages: read` (one build runner
  per architecture, no emulation). The build job runs the static contract
  checks, builds every image (reading from the registry cache without writing)
  and uploads them. Then the smoke jobs run `test/image-smoke.sh` and browser
  smoke, and the scan jobs run Trivy and `pip-audit`. Beside all of these, a
  `components` job per architecture runs every component's test and
  `contract.py layers`; a component the PR changed is built in both jobs.
  Nothing is pushed and PR jobs never hold package write credentials.
- **Pushes to `main`:** the same jobs; `components` writes the
  `<component>-test-<arch>` cache tags and `build` the others. Each build job
  also pushes the images
  named in `PUBLISH` to `ghcr.io/<owner>/<image>` under a candidate tag,
  `run-<run id>-<arch>`, before the smoke jobs run. When both architectures
  have built and every smoke, scan and components job has passed, the `publish`
  job joins the candidates into one multi-arch image and tags it
  `<short sha>`, `<YYYY-MM-DD>` (the commit's date) and `latest`. If either
  architecture fails, nothing is tagged. Every image gets its `<short sha>`
  tag before any image's date and `latest` tags move, so a failure part way
  leaves those where they were. A run whose commit is no longer the head of
  `main` (a re-run of an older run, or `main` advancing while the run
  publishes) publishes its `<short sha>` and leaves them too: the head is read
  again before each image's tags move
  (`test/publish-manifests-test.sh`). The candidate tags stay in the registry: the multi-arch
  image points at them.

`PUBLISH` lists `scidesktop`, `microdesktop`, `datadesktop`, `dermdesktop`, `ecodesktop`, `preclinicaldesktop`, `molecularimagingdesktop`, `genomicsdesktop`, `omopdesktop`, `neurodesktop`, `mrseqdesktop`, `molecularmodelingdesktop`, `engineeringdesktop` and `astronomydesktop`. A published
domain image gets its own package, `ghcr.io/<owner>/<name>`.

### Renamed images

A renamed image keeps its old name for a while through `PUBLISH_ALIASES` in
`image.yml` (`<old name>=<image>`). Each publish then gives the old name's
package the same tags and digest as the new one, and mirrors it to Quay.io, so
people who still pull the old name keep getting updates. GitHub looks up
build attestations by digest, so `gh attestation verify` works for both names; the
copies kept in the registry (`--bundle-from-oci`) are only in the new name's package.

| Old name | Published as |
| --- | --- |
| `moleculardesktop` | `molecularimagingdesktop` |

Remove an alias once apps-catalog, sciget-app-v2 and sciget-deployments use the
new name and released apps no longer ship the old one: delete it from
`PUBLISH_ALIASES`, the `mirror-quay` matrix and this table. Tags already
published under the old name stay pullable and stop moving.

### Mirroring to Quay.io

After `publish` succeeds on `main`, an optional `mirror-quay` matrix job fans
out one runner per image in `PUBLISH` (kept in sync by `test/contract.py`) to
copy the published multi-arch images from GHCR to Quay.io in parallel using
`crane` (`.github/scripts/mirror-manifests`, tested by
`test/mirror-manifests-test.sh`). It runs in parallel with `attest` with
`fail-fast: false`, verifies every target architecture on `<short sha>` and
checks the branch head before moving `<YYYY-MM-DD>` and `latest`, retries
transient failures (including Quay's `DENIED: System is currently read-only`
maintenance response), and fails fast on authentication errors. Candidate tags
(`run-<run id>-<arch>`) stay on GHCR and are not mirrored.

For builds published after mirroring is enabled, any immutable short-SHA tag
(`<short sha>`) that has successfully mirrored can be pulled interchangeably
from **GHCR** (`ghcr.io/scigetorg/<image>:<short sha>`) or **Quay.io**
(`quay.io/scigetorg/<image>:<short sha>`). Older GHCR tags are not backfilled,
individual image mirrors can fail independently (`fail-fast: false`), and
rolling tags (`<YYYY-MM-DD>`, `latest`) can lag behind GHCR if a Quay mirror
fails or is skipped when `main` advances before tagging completes. GHCR remains
the primary registry carrying GitHub build provenance attestations.

Mirroring is enabled by the `QUAY_ORG` repository variable (matching
`neurodesktop`), so forks or repositories without it configured simply skip the
job. The `mirror-quay` job targets the `main`-only `quay-publish` GitHub
Environment so Quay.io push credentials stay scoped away from non-`main`
workflows:

| Registry | Repository variable | Target image | Required `quay-publish` environment secrets |
| --- | --- | --- | --- |
| Quay.io | `QUAY_ORG` | `quay.io/<QUAY_ORG>/<image>` | `QUAY_USERNAME`, `QUAY_ROBOT_TOKEN` |

On Quay.io's free tier, pre-create each repository as **Public** under
`QUAY_ORG` and grant `QUAY_USERNAME` **Write** permission on each before the
first push.

## Forks

A community that wants its own image without contributing it here forks the
repository and adds a folder to `images/`. Base improvements made in the fork
come back as pull requests against `components/`.
