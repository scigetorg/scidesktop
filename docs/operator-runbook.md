# scidesktop operator runbook

How to run scidesktop as a JupyterHub single-user image, what the platform
must provide, and how to check and triage a deployment. Deploy an image digest
or an immutable short-SHA tag, not `latest`:

- **GHCR** (primary, with GitHub SLSA build provenance and SPDX SBOM attestations): `ghcr.io/scigetorg/<image>`
- **Quay.io** (optional mirror, populated for builds published after mirroring is enabled): `quay.io/scigetorg/<image>`

For any immutable short-SHA tag (`<short-sha>`) that has successfully mirrored
to Quay.io, `quay.io/scigetorg/<image>:<short-sha>` can be used interchangeably
with `ghcr.io/scigetorg/<image>:<short-sha>` in the `docker run` and
`c.KubeSpawner.image` examples below (older GHCR tags are not backfilled, and
rolling tags such as `latest` or `<YYYY-MM-DD>` can lag behind GHCR if a
per-image mirror fails or is skipped when `main` advances). OCI-attached
attestations live on GHCR: SLSA build provenance is attached to the
multi-architecture manifest list, while SPDX SBOMs are attached to each
per-architecture (`amd64` / `arm64`) manifest digest. Both GHCR and Quay.io
digests can be verified against GitHub's attestation store with
`gh attestation verify` (verify SBOMs against the per-architecture digest with
`--predicate-type https://spdx.dev/Document/v2.3`). Repository admins enabling
Quay.io mirroring keep `QUAY_ORG` as a repository variable (used by workflow
conditions and publish summaries) and store `QUAY_USERNAME` and
`QUAY_ROBOT_TOKEN` as secrets in the `quay-publish` GitHub Environment,
restricted via a custom deployment branch policy to the `main` branch only.
To migrate existing unscoped repository secrets without downtime, add
`QUAY_USERNAME` and `QUAY_ROBOT_TOKEN` to the `quay-publish` environment first
(environment secrets override repository secrets of the same name), confirm
both names appear under `quay-publish` (for example with
`gh secret list --env quay-publish`) and that a `main` mirror run succeeds,
and then remove the repository-level copies.

Every tag is one image for amd64 and arm64; each node pulls its own
architecture.

| Tag | Moves | Use |
| --- | --- | --- |
| `<short sha>` (seven characters of the commit on `main`) | never | deployments |
| `<YYYY-MM-DD>` (UTC) | to the last build of that day | finding a build by date |
| `latest` | with every build of `main` | trying it out |
| `run-<number>-<arch>` | never | none: single-architecture parts of the tags above |

### GHCR build cache package

CI writes BuildKit layer caches on `main` pushes to
`ghcr.io/scigetorg/scidesktop-cache`. New organisation packages on GHCR start
private by default: after the first `main` push creates `scidesktop-cache`,
an org admin should set its visibility to **Public** and grant the
`scigetorg/scidesktop` repository **Admin** access under Package Settings
-> Manage Actions access. **Public** visibility lets fork pull requests and
local developers read the cache anonymously; **Write** is enough for `main`
builds to push cache tags, while **Admin** is required for
`.github/workflows/prune-cache.yml` to delete stale untagged cache manifests
created more than 14 days ago.

## Platform requirements

scidesktop exists to launch containerised tools with Apptainer, inside the
single-user pod and without privileges. That needs:

| Requirement | Why | Without it |
| --- | --- | --- |
| **Unprivileged user namespaces**: allowed by the node kernel, and not blocked by the pod's seccomp or AppArmor profile | Apptainer runs containers through user namespaces (setuid is off) | JupyterLab and the desktop start, but no containerised tool runs. Users see a warning in every terminal; the log says `[apptainer] WARNING` |
| `/dev/fuse` in the pod (optional) | mounting SIF files and writable overlays | unpacked containers (CVMFS, sandboxes) still run; SIF files do not |
| `/cvmfs` mounted by the node (optional) | fast, shared, on-demand delivery of containers | sciget cannot find containers that live on CVMFS |
| 2 GiB of shared memory at `/dev/shm`, at least 2 CPUs | the X server and the desktop | rendering errors; slow starts |
| Node `fs.inotify.max_user_watches >= 524288` (recommended), container `RLIMIT_NOFILE >= 65536`, and adequate `/tmp` space | VS Code (`code-server`), file watchers, dev servers and coding agents exhaust low defaults (`fs.inotify.max_user_watches` is a node-level sysctl and cannot be raised inside the container) | `ENOSPC` watcher errors in VS Code/dev servers, open-file failures, or build/extract failures when a small `tmpfs` `/tmp` fills |

Platforms that cannot provide user namespaces (for example EKS Fargate, GKE
Autopilot, OpenShift's default security constraints) are not targets: use a
plain Jupyter image there.

**Reference configurations that work:**

- **neurocloud** (`neurodesk/neurocloud`): pods non-privileged, seccomp not set
  (unconfined), a `notebook` AppArmor profile from security-profiles-operator
  that allows Apptainer's mounts, CVMFS from the CVMFS CSI driver.
- **AIS** (`Australian-Imaging-Service/ais-jupyterhub`): the same, plus
  `/dev/fuse` from smarter-device-manager (`smarter-devices/fuse: 1` per pod).

On Ubuntu 24.04 and later nodes, check `sysctl
kernel.apparmor_restrict_unprivileged_userns`. When it is `1`, the pod's
AppArmor profile must allow user namespaces. Running unconfined is not always
enough: with the setting at `1`, a kernel 7.0 host (a GitHub runner) let the
user create a namespace but refused Apptainer's user mapping, while a kernel
6.8 host allowed both.

**Workstations (`docker run`):** Docker's default seccomp and AppArmor profiles
block user namespaces. Prefer the narrow profiles shipped under `deploy/`
([seccomp-apptainer.json](../deploy/seccomp-apptainer.json) for Docker/Moby
and [apparmor-scidesktop](../deploy/apparmor-scidesktop)), which permit
Apptainer's unprivileged user namespaces and FUSE/overlay mounts while
blocking high-risk syscalls (`io_uring_*`, `bpf`, `userfaultfd`, `kexec_*`,
`open_by_handle_at`, `name_to_handle_at`, `perf_event_open`, `modify_ldt`,
`ptrace`, `keyctl`, `adjtimex`, `clock_adjtime*`, `fanotify_*`,
`memfd_secret`, `pidfd_getfd`), raw/exotic sockets (`AF_PACKET`, `SOCK_RAW`,
`NETLINK_NETFILTER`, `AF_ALG`, `AF_VSOCK`), `TIOCSTI` ioctls, disallowed mount
filesystem types, and dangerous capabilities, with `/proc`/`/sys` write denies
as defense in depth (note: under Docker's default masked `/proc`, Apptainer
`--pid` / `--containall` requires `--no-mount proc` because Linux refuses to
mount a new `proc` superblock over masked subpaths):

```sh
# Install the AppArmor profile once (Ubuntu 24.04+):
sudo cp deploy/apparmor-scidesktop /etc/apparmor.d/scidesktop-apptainer
sudo apparmor_parser -r -W /etc/apparmor.d/scidesktop-apptainer

docker run --rm -p 8888:8888 --shm-size=2g \
    --cap-drop ALL --security-opt no-new-privileges:true \
    --security-opt seccomp=deploy/seccomp-apptainer.json \
    --security-opt apparmor=scidesktop-apptainer \
    --device /dev/fuse \
    ghcr.io/scigetorg/scidesktop:<short-sha>
```

On hosts where installing a custom AppArmor/seccomp profile is not possible,
`--security-opt seccomp=unconfined --security-opt apparmor=unconfined` works
with `--cap-drop ALL --security-opt no-new-privileges:true`; if Ubuntu 24.04+
still blocks user-namespace mapping under `unconfined`, prefer installing
`deploy/apparmor-scidesktop` over lifting
`kernel.apparmor_restrict_unprivileged_userns=0` host-wide.

## JupyterHub configuration

Every image has `jupyterhub-singleuser` 5.5.5, the version of the Hub in the
Zero to JupyterHub charts 4.4.5 and 4.5.0. A Hub of another major version logs
a version mismatch and is not tested. When a stable chart ships JupyterHub 6,
raise `components/jupyter-env/environment.yml`, `HUB_VERSION` in
`test/core/test_smoke.py` and the limit in `renovate.json` together.

```python
c.KubeSpawner.image = "ghcr.io/scigetorg/scidesktop:<short-sha>"
c.KubeSpawner.cpu_guarantee = 2
c.KubeSpawner.cpu_limit = 2
c.KubeSpawner.container_security_context = {
    "runAsNonRoot": True,
    "allowPrivilegeEscalation": False,
    "capabilities": {"drop": ["ALL"]},
}

c.KubeSpawner.volumes = [
    {"name": "shm", "emptyDir": {"medium": "Memory", "sizeLimit": "2Gi"}},
    # The cluster's CVMFS CSI claim, or another read-only /cvmfs volume.
    {"name": "cvmfs", "persistentVolumeClaim": {"claimName": "cvmfs"}},
]
c.KubeSpawner.volume_mounts = [
    {"name": "shm", "mountPath": "/dev/shm"},
    {"name": "cvmfs", "mountPath": "/cvmfs", "readOnly": True,
     "mountPropagation": "HostToContainer"},
]
# Plus the cluster's AppArmor/seccomp settings from "Platform requirements".
# scidesktop ships zero SUID/SGID binaries and locks NoNewPrivs=1 in start.sh;
# mounting SIF files via /dev/fuse requires Linux >= 5.18 (unprivileged FUSE
# inside user namespaces).
```

Do not set `c.KubeSpawner.cmd`, `command` or `args` just to start Jupyter. The
image keeps docker-stacks' `start.sh` (hardened to drop privileges via `setpriv`
with `NoNewPrivs` and zero bounding capabilities instead of `sudo`), which
accepts the spawner's command and sets up the user. Only port 8888 listens
outside the pod; the desktop starts when the user first opens **Desktop** from
the launcher.

## Environment

By default, the server contacts the domain's Webapps site to decide whether to show the tile. Set `SCIDESKTOP_WEBAPPS_URL=no` to stop this check and hide the tile.

| Variable | Default | Meaning |
| --- | --- | --- |
| `SCIDESKTOP_APPTAINER_SETUID` | unused | Removed for security hardening: Apptainer is built `--without-suid` and `starter-suid` is not shipped. Setting `yes` logs a warning and leaves setuid disabled. |
| `APPTAINER_HOME` | the notebook user's home | Set at start so Apptainer does not look the home up for the host uid, which fails under rootless Podman ("failed to add  as session directory"). An explicit value is kept. |
| `APPTAINER_NV` | `1` when the NVIDIA driver is loaded and the notebook user can open its devices | Binds the host's NVIDIA devices and libraries into tool containers. Set `0` if a tool fails with `GLIBC_* not found` from a host library. |
| `APPTAINER_UNDERLAY` | `1` on LinuxKit (Docker Desktop) kernels; unset otherwise | Uses Apptainer underlay (bind mounts) instead of stacking kernel overlayfs on top of a FUSE rootfs (CVMFS or `squashfuse`-mounted SIF), which fails `exec` on Docker Desktop's LinuxKit kernels. Accepts `0`/`1`/`true`/`false` (invalid values such as `yes` fail Apptainer parsing); set `APPTAINER_UNDERLAY=0` or `SINGULARITY_UNDERLAY=0` to keep overlay. Explicit `--writable-tmpfs`, `--overlay`, and SIFs with an overlay partition still request overlay, and non-interactive, non-login `docker exec` invocations outside the Jupyter server tree do not inherit the startup hook environment. |
| `VGL_DISPLAY` | auto-detected NVIDIA `/dev/dri/card*` the notebook user can open (or `egl`) | VirtualGL EGL device for GPU-accelerated 3D rendering (`vglrun`). Also propagated as `APPTAINERENV_VGL_DISPLAY` so `sciget`/Apptainer `--cleanenv` containers inherit it. |
| `SCIDESKTOP_CVMFS_MODE` | `external` (or `internal` when unset and legacy `CVMFS_DISABLE=false`) | `external`: use the `/cvmfs` the platform mounts (recommended for all multi-tenant deployments). `internal`: mount inside the container for single-user workstations (needs root, `/dev/fuse`, mount capability, an AppArmor profile that allows FUSE mounts, repository config and keys under `/etc/cvmfs`; with `docker run`: `--user root --cap-drop ALL --cap-add SYS_ADMIN --cap-add SETUID --cap-add SETGID --cap-add SETPCAP --cap-add DAC_OVERRIDE --device /dev/fuse --security-opt apparmor=unconfined`; avoid `internal` mode in untrusted multi-tenant environments). `disabled`: skip. When `SCIDESKTOP_CVMFS_MODE` is unset, legacy `CVMFS_DISABLE=false` maps to `internal` while `CVMFS_DISABLE=true` stays `external` so host/CSI mounts still work. |
| `SCIDESKTOP_CVMFS_REPOSITORIES` | `neurodesk.ardc.edu.au,software.eessi.io` | Repositories to mount in `internal` mode, comma-separated. Base `scidesktop` (and every domain image) includes both `neurodesk-cvmfs` and `eessi-cvmfs`. |
| `CVMFS_HTTP_PROXY`, `CVMFS_QUOTA_LIMIT`, `CVMFS_CACHE_BASE` | `DIRECT`, `5000`, `/var/lib/cvmfs` | CVMFS client settings in `internal` mode, written to `/etc/cvmfs/default.d/60-scidesktop.conf` so an operator-mounted `/etc/cvmfs/default.local` always takes precedence. |
| `CVMFS_PREFETCH_FILEBUNDLES`, `CVMFS_BUNDLE_POOL_SIZE` | `yes`, unset (client default `8`) | Enable CVMFS 2.14+ experimental startup file-bundle prefetching in `internal` mode (`yes` / `no`, optional pool size `1`–`64`). In `external` mode these settings belong on the host or CVMFS CSI client (requires CVMFS >= 2.14 and a fresh mount); setting them on the container logs a note. |
| `CVMFS_LOW_SPEED_LIMIT`, `CVMFS_TIMEOUT`, `CVMFS_TIMEOUT_DIRECT`, `CVMFS_MAX_RETRIES`, `CVMFS_HOST_RESET_AFTER` | `10240`, `5`, `10`, `2`, `1800` | Runtime mirror-failover thresholds in `internal` mode (10 KB/s low-speed cutoff, 5 s proxy / 10 s direct timeout, 2 retries, 30 min primary reset). |
| `CVMFS_NFILES` | `65536`, or the container's hard open-file limit when that is lower | The open-file limit the CVMFS client sets for itself in `internal` mode. The client refuses to mount when it may not raise the limit that far. |
| `SCIDESKTOP_APP_DIRS` | `/opt/sciget/applications` | Colon-separated folders of `.desktop` shortcuts. **Applications** reads them alongside the cached sciget catalog. When EESSI is mounted, the startup hook adds the session’s curated shortcuts. |
| `SCIDESKTOP_SCIGET_REFRESH` | `yes` | Download sciget's catalogs in the background at start. Narrowed domain images (such as `microdesktop`) derive their CVMFS Lmod module view from the cached catalog, so disabling refresh offline leaves CVMFS modules empty until `sciget refresh` has populated the cache. |
| `SCIDESKTOP_LMOD_CACHE_WARMUP`, `SCIDESKTOP_LMOD_CACHE_WARMUP_TIMEOUT`, `SCIDESKTOP_LMOD_CACHE_WARMUP_JOBS` | `yes`, `900`, `16` | Pre-read CVMFS modulefiles in parallel (`JOBS` workers) and build a CVMFS-only user Lmod spider cache in the background after the catalog view syncs within a single overall `TIMEOUT`-second budget (keeping local `sciget install` and EESSI directories live via `LMOD_SHORT_TIME=86400` whenever a CVMFS module view is active). Set `SCIDESKTOP_LMOD_CACHE_WARMUP=no` to skip (for example on metered links; Lmod then keeps its default cache threshold). |
| `SCIDESKTOP_AGENT_UPDATES` | `yes` | Install newer releases of the coding agents in the user's home, in the background after the start ([coding-agents.md](coding-agents.md#updating-your-agents)). An update downloads up to 320 MB per agent and needs access to `downloads.claude.ai`, `registry.npmjs.org`, `storage.googleapis.com` and Google's update service. The copies take up to 1.7 GB in the home. `no` stops the updates; copies already in a home stay in use while they are newer than the image. `image` also removes those copies at the start, for example to recall a bad release. |
| `SCIDESKTOP_SLURM` | `yes` | Start the session's Slurm queue, sized from `CPU_LIMIT` and `MEM_LIMIT`. It needs no privilege. `SCIDESKTOP_SLURM_PARTITION` and `SCIDESKTOP_SLURM_MEMORY_RESERVE_MB` are in [slurm.md](slurm.md). |
| `SELKIES_BASIC_AUTH_PASSWORD` | generated | The desktop's internal credential; generated per container when unset. |
| `SELKIES_MODE`, `SELKIES_ENABLE_DUAL_MODE` | `websockets`, `false` | The desktop's streaming transport, and whether its sidebar may switch it. WebRTC also needs a UDP path or a TURN server from the browser to the container, outside the Jupyter proxy. |
| `SELKIES_VIDEO_STREAMING_MODE` | `false` | Selkies' Turbo mode: encode every frame at the full frame rate, which keeps a CPU core busy while the desktop is still. Users can turn it on in the sidebar. |
| `SCIDESKTOP_DISABLE_DOWNLOADS`, `NEURODESKTOP_DISABLE_DOWNLOADS` | unset | When truthy (`1`, `true`, `yes`, `on`), enforces server-side download restrictions in Selkies: strips `download` from `SELKIES_FILE_TRANSFERS` (defaulting to `none` and locking `SELKIES_UI_SIDEBAR_SHOW_FILES=false\|locked`), locks `SELKIES_PRINTING_ENABLED=false\|locked`, and locks `SELKIES_ENABLE_BINARY_CLIPBOARD=false\|locked` to block `file://` binary clipboard transfers. Text clipboard policy stays controlled by `SELKIES_ENABLE_CLIPBOARD` (set `in` or `false` if outbound text copy must also be blocked). |
| `SCIDESKTOP_WEBAPPS_URL` | image default | Controls the **Webapps** tile under **Scidesktop** in JupyterLab's launcher (opened in a new browser tab). By default each image links to its domain catalogue (`https://omopapps.sciget.org/` in `omopdesktop`, `https://webapps.neurodesk.org/` in `neurodesktop`, `https://microscopyapps.sciget.org/` in `microdesktop`, `https://datascienceapps.sciget.org/` in `datadesktop`, `https://dermatologyapps.sciget.org/` in `dermdesktop`, `https://genomicsapps.sciget.org/` in `genomicsdesktop`, `https://preclinicalapps.sciget.org/` in `preclinicaldesktop`, and `https://webapps.sciget.org/` in `scidesktop`, `ecodesktop`, `molecularimagingdesktop`, `mrseqdesktop`, `molecularmodelingdesktop`, `engineeringdesktop`, `astronomydesktop`) and hides the tile automatically when the container has no internet connectivity. Set to `no`/`off`/`false`/`0`/`none` to disable explicitly, or to an `http`/`https` URL to override unconditionally. |
| `SCIDESKTOP_WEBKNOSSOS_URL` | unset | Optional URL for a **WEBKNOSSOS** tile on the `microdesktop` JupyterLab launcher (`components/microscopy-env` drop-in for `components/launcher-links`; ignored on other flavours), opened in a new browser tab (e.g. a cluster's JupyterHub OAuth2 bridge `https://webknossos.<domain>/jh-auth/login`). |
| `SCIDESKTOP_OPENMETADATA_URL` | unset | Optional URL for an **OpenMetadata** tile on the `datadesktop` and `microdesktop` JupyterLab launchers (`components/openmetadata-link` drop-in for `components/launcher-links`; ignored on other flavours), opened in a new browser tab pointing at a shared OpenMetadata deployment (e.g. `https://openmetadata.<domain>`). |
| `SCIDESKTOP_ATLAS_URL`, `SCIDESKTOP_ARES_URL`, `SCIDESKTOP_DATA2EVIDENCE_URL`, `SCIDESKTOP_HECATE_URL`, `SCIDESKTOP_SHINY_URL` | unset | Optional external OHDSI web service tiles (**ATLAS 3**, **Ares**, **Data2Evidence**, **Hecate**, **OHDSI Shiny**) on the `omopdesktop` JupyterLab launcher (`components/omop-runtime` drop-in; ignored on other flavours; credential-bearing URLs rejected). |
| `OMOP_VOCAB_DIR`, `USAGI_INDEX_DIR`, `OMOP_ETL_DATA_DIR`, `WHITERABBIT_EXTRA_JDBC_DIR`, `OMOP_AGENT_ASSETS_DIR`, `OA_CONFIG_PATH` | `/omop/{vocabularies,usagi-index,etl-data,jdbc-drivers,agent-assets}` when mounted | `omopdesktop` shared read-only OMOP mounts. Mount these volumes `:ro` at the container boundary; `39-omop-runtime.sh` verifies read-only status fail-closed (`OMOP_REQUIRE_RO_MOUNTS=1` default; `WHITERABBIT_EXTRA_JDBC_DIR` and `OMOP_AGENT_ASSETS_DIR` are always refused if user-owned, writable, or inside `$HOME`/`/tmp`; `OMOP_AGENT_ASSETS_DIR` skips recursive tree walking on `ST_RDONLY` mounts) and binds each directory `:ro` into Apptainer. `OA_CONFIG_PATH` (`.toml`, auto-discovered at `${OMOP_AGENT_ASSETS_DIR}/omop-config.toml` when unset) is always checked for symlink containment inside `OMOP_AGENT_ASSETS_DIR` (in-dir Kubernetes ConfigMap symlinks allowed; exported as the logical path). |
| `USAGI_WORK_DIR`, `DBT_PROFILES_DIR`, `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGSSLMODE`, `PGPASSFILE`, `WEBAPI_URL`, `OMOP_CDM_VERSION` | per-session cache dir / `5.5` | `omopdesktop` session-scoped Usagi work directory (so read-only `USAGI_INDEX_DIR` symlinks safely without cross-session collisions) and client env vars propagated to `APPTAINERENV_*`. Invalid PostgreSQL vars disable managed PG config as a unit (`OMOP_PG_CONFIG_ERROR`); use `~/.pgpass` (`0600`) or `PGPASSFILE` rather than `PGPASSWORD`. World-accessible or user-owned group-accessible `PGPASSFILE`s are rejected fail-closed; root-owned Kubernetes Secret mounts (`0440`/`0640` under `fsGroup`) are atomically snapshotted to a private `0600` content-hashed copy under `XDG_RUNTIME_DIR/omop-pg/` (or `/tmp/runtime-<uid>/omop-pg/` when `XDG_RUNTIME_DIR` is unset; restart session after Secret rotation) and bound `:ro` into Apptainer. |
| `OMOP_AGENTS_ENABLE`, `OMOP_GROUNDWORKERS_TRANSPORT`, `OMOP_GROUNDWORKERS_VERSION`, `OMOP_GROUNDWORKERS_MCP_URL`, `OMOP_STUDY_AGENT_MCP_URL`, `OMOP_GROUNDWORKERS_API_KEY`, `OMOP_STUDY_AGENT_API_KEY` | disabled (`OMOP_AGENTS_ENABLE` unset) | `omopdesktop` governance-gated, opt-in MCP overlay wiring for Groundworkers (either explicit `OMOP_GROUNDWORKERS_TRANSPORT=stdio` launching `/opt/omop-agents/bin/omop-groundworkers-mcp` over `sciget exec --catalog omop` with forced `--transport stdio --config-read-only --config-path "$OA_CONFIG_PATH"` — set `OMOP_GROUNDWORKERS_VERSION` in production/workshops to pin the container version across catalog refreshes — or authenticated remote HTTPS endpoints with `{env:...}` placeholders only) and OHDSI Study Agent. Controls automatic wiring only; enforce real LLM governance via network egress policies and endpoint auth. |
| `SCIDESKTOP_LAUNCHER_LINKS` | unset | Optional JSON array of `{"title","url","category"?,"caption"?,"icon"?}` entries rendered as external JupyterLab launcher tiles (`http`/`https` only). |
| `CPU_LIMIT`, `MEM_LIMIT` | from the pod's cgroup | Set by KubeSpawner, or derived at start from the cgroup when it does not. `OMP_NUM_THREADS`, `MKL_NUM_THREADS`, `OPENBLAS_NUM_THREADS` and `NUMEXPR_NUM_THREADS` follow `CPU_LIMIT` unless set, so numerical libraries use the pod's CPUs. |

sciget's settings and catalog for every user are its system layer in
`/etc/sciget/`, read on every run beneath each user's own files: a user's
settings win and their catalogs come first, and `sciget doctor` names a user
file that hides a system one. `scidesktop` ships all published catalogs
(`neuroimaging`, `microscopy`, `datascience`, `dermatology`, `preclinical`, `molecular-imaging`, `genomics`, `omop`, `ecology` and `engineering` via `sciget-all`); domain images
narrow that file to their community (`neuroimaging` in `neurodesktop`,
`microscopy` in `microdesktop`, `datascience` in `datadesktop`,
`genomics` in `genomicsdesktop`, `omop` + `datascience` in `omopdesktop`,
`dermatology` in `dermdesktop`, `ecology` in `ecodesktop`, `preclinical` in `preclinicaldesktop`,
`molecular-imaging` in `molecularimagingdesktop`, and each of `molecular-modeling`,
`engineering` and `astronomy` with `datascience` in its own image;
[images.md](images.md#tool-catalogs)).

On arm64, tools built only for x86_64 are listed, by sciget and as CVMFS
modules, only where they can run. That needs QEMU or Rosetta in the host's
kernel, as Docker Desktop sets up, and unpacked containers
(`<tool>_<version>_<date>/<tool>_<version>_<date>.simg/`) in the `dir` of every
catalog the user has in use, so `/cvmfs` mounted before the session starts:
Apptainer refuses a downloaded x86_64 `.simg` on arm64. One catalog without them
hides all x86_64 tools, because the setting covers every catalog, and so does
one with a `layout` of its own. Each session start checks both and logs
`[sciget] x86_64 tools run on this arm64 machine: true` (or `false`).

The checks hold up the start for about 20 seconds at most. On x86_64 there are none, and
`/etc/sciget/config.json` is an ordinary file of root.

The answer is a link from `/etc/sciget/config.json` to one of two files of the
image. A session that starts as the notebook user keeps that choice in
`/opt/scidesktop/sciget/`, which the user can change, so do not run `sciget` as
root in such a container. A session that starts as root links straight to the
file. Your own `/etc/sciget/config.json`, mounted or written by `sciget config set
--system`, is left alone: set `arch_arm64` there yourself. A user's own setting
wins over both. If the link cannot be changed (a read-only image, another user
ID), the log has a warning and the setting stays as it is.

## Deployment check

1. Start a single-user server. In its log, read the `[apptainer]` line (`user
   namespaces=yes` expected) and the `[cvmfs]` line, and check there is no
   `[apptainer] WARNING`.
2. Open **Applications** from the JupyterLab launcher. Check that a tool from
   the configured domain appears. If EESSI is mounted, search for ParaView in
   the same list. Launch a tool and check that the desktop opens.
3. In a terminal: no yellow "Containers are unavailable" message; `sciget find`
   lists the catalog; `apptainer exec` of a container from `/cvmfs` runs.
4. `cat /opt/scidesktop/manifest.d/*.json` shows the version of every part.

## Triage

| Symptom | Checks |
| --- | --- |
| "Containers are unavailable" in terminals, or tools do nothing | User namespaces are blocked for the pod: see "Platform requirements". If `unshare -U true` fails in a terminal, that confirms it; if it succeeds, the host may still refuse Apptainer's user mapping. |
| SIF files fail to mount; unpacked containers work | No `/dev/fuse` in the pod. |
| Browser stuck at "waiting for stream" | Request `/desktop/` again and read the Selkies log; check `/opt/selkies/bin/python -c 'import pixelflux, pcmflux'` succeeds. |
| Applications is missing tools | Check `sciget find` and `eessi-catalog`, then choose **Refresh**. The browser lists visible builds for this machine and shortcuts with an `Exec` command. Check `SCIDESKTOP_APP_DIRS` for custom shortcuts. |
| sciget lists nothing | `sciget catalog list`; `~/.cache/sciget/refresh.log` for the download at start; `sciget doctor`; whether the catalog's `dir` exists under `/cvmfs`. |
| `[cvmfs] /cvmfs is empty` | The pod's CVMFS volume and mount path; whether the node or CSI mount is populated before the pod starts. |
| Internal CVMFS does not mount | The pod starts as root, has `/dev/fuse` and mount capability, an AppArmor profile that allows the mount (Docker's default profile denies it: run with `--security-opt apparmor=unconfined`), names repositories in `SCIDESKTOP_CVMFS_REPOSITORIES`, and has their config and keys under `/etc/cvmfs`. The `[cvmfs] the client said:` line in the container log has the client's own reason. |
| `/desktop/` returns an error | jupyter-server-proxy and Selkies logs; that no deployment override replaced `start.sh`. |
| Slow starts at one CPU | Give each pod at least two CPUs; a CPU limit is a quota for the whole pod, so process priority does not help. |
| File-watcher errors (`ENOSPC`) or low limits in VS Code / agents | Run `scigethelpers check limits` to inspect `fs.inotify.max_user_watches` (node-level sysctl — raise on the host/node, not in the container), `RLIMIT_NOFILE`, and free space on `~` and `/tmp` (note whether `/tmp` is memory-backed `tmpfs`). |
| Sharing diagnostics in a public bug report | Run `scigethelpers info --share`, `scigethelpers check --share` or `scigethelpers agent preflight --share`. Each emits allowlisted JSON only (no username, home/workspace path, hostname, Stratum 1 URL or raw error text). |
