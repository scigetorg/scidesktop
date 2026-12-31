# scidesktop build graph. Each component under components/ builds independently and
# in parallel; the assembly copies their outputs onto the OS layer.
#
#   docker buildx bake                  # the image (default group)
#   docker buildx bake test             # every component's test stage
#   docker buildx bake os-ubuntu-test   # one component's test
#
# Components build only through bake: it supplies their versions.
#
# Components that compile native code build FROM the OS layer (context "os") so
# they link against the same libraries they run with.

# --- Versions ---------------------------------------------------------------
# Every version, digest and checksum the components build with, each in one place.
# Component Dockerfiles declare these as ARGs without values; each target below
# passes only the ones its component uses. Python package pins live in each component's
# environment.yml / requirements.in instead.
#
# Renovate updates every variable carrying a "# renovate:" comment. Keep each
# variable on one line: the comment, then `variable "NAME" { default = "..." }`.
# Checksums are not updated by Renovate; a version bump fails the build until
# its checksum is updated too. A file that differs per architecture has one
# checksum variable per architecture: NAME_SHA256_AMD64, NAME_SHA256_ARM64.

# renovate: datasource=docker depName=ubuntu
variable "UBUNTU" { default = "26.04@sha256:065aa8626841f16057b78b027b464cd59c4fac36c204c72dcbf48d66f5fa8a96" }
# BuildKit Dockerfile frontend, pinned to an immutable multi-arch digest.
# renovate: datasource=docker depName=docker/dockerfile
variable "BUILDKIT_DOCKERFILE_VERSION" { default = "1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183" }
# Ubuntu archive snapshot; moved weekly by .github/workflows/apt-snapshot.yml.
variable "APT_SNAPSHOT" { default = "20261228T000000Z" }
# renovate: datasource=github-releases depName=cvmfs/cvmfs extractVersion=^cvmfs-(?<version>.*)$
variable "CVMFS_VERSION" { default = "2.14.2" }
variable "CVMFS_SHA256_AMD64" { default = "d9b363f4e8c5461f905aeb8585a46373f6434d0804ba9c98b1c3701eb64a922a" }
variable "CVMFS_SHA256_ARM64" { default = "5a3554f93ee3575c25fdbf64b8dc0b138867a1469902dccecc6cecf379aca04c" }
variable "CVMFS_LIBS_SHA256_AMD64" { default = "f8e88277d5bd96a05c2e960ae8d8520985706d01c879cb1b30e052bc520b71d6" }
variable "CVMFS_LIBS_SHA256_ARM64" { default = "0c2fb776e546af515e0e9c5d610600a11028352aa38c57fc781c9bcf54637f67" }
variable "CVMFS_FUSE3_SHA256_AMD64" { default = "b0b56febf655305652dba84d788cbc3f367adefffbd189f8d43164980fba1375" }
variable "CVMFS_FUSE3_SHA256_ARM64" { default = "738fce34f87e40a789dcd87a3afe95352076a799cbf684cd4779afb5631d08d2" }
variable "CVMFS_CONFIG_VERSION" { default = "1.1-0" }
variable "CVMFS_CONFIG_NONE_SHA256" { default = "b475d2ef4300040ebce400135c5dde1a2f58702d90c62544a22743cf2f720c7f" }
# renovate: datasource=github-releases depName=EESSI/filesystem-layer extractVersion=^v(?<version>.+)$
variable "EESSI_CVMFS_CONFIG_VERSION" { default = "0.6.0" }
variable "EESSI_CVMFS_CONFIG_SHA256" { default = "a226bc24d984e611e5118a65e35ff283c2838576d778336c84f7a86b9b70e681" }

# renovate: datasource=github-releases depName=mamba-org/micromamba-releases
variable "MICROMAMBA_VERSION" { default = "2.10.0-0" }
variable "MICROMAMBA_SHA256_AMD64" { default = "443d1d661dae658b6759b11202ab3f914678e4a0fff571d27c0d574182d1b520" }
variable "MICROMAMBA_SHA256_ARM64" { default = "5a4b89f59e08f077d2110b791b803ee0984478e2768fe3274d9300ee6bff603d" }

# renovate: datasource=github-releases depName=apptainer/apptainer extractVersion=^v(?<version>.*)$
variable "APPTAINER_VERSION" { default = "1.5.5" }
variable "APPTAINER_SHA256" { default = "d61347c9e554954ae662f40077a163d2af6422e65bbd254797606a8a36cf31c6" }
# renovate: datasource=docker depName=apptainer-go packageName=golang
variable "APPTAINER_GO_VERSION" { default = "1.27.5-bookworm@sha256:d545147393d9f53226bb60624f0f53a6173493c9d3eb456ec800e15b9152036e" }
# renovate: datasource=go depName=google.golang.org/grpc
variable "APPTAINER_GRPC_VERSION" { default = "1.85.0" }
# renovate: datasource=go depName=golang.org/x/crypto
variable "APPTAINER_CRYPTO_VERSION" { default = "0.60.0" }
# renovate: datasource=go depName=github.com/go-jose/go-jose/v4
variable "APPTAINER_JOSE_VERSION" { default = "4.1.6" }
# renovate: datasource=go depName=github.com/klauspost/compress
variable "APPTAINER_COMPRESS_VERSION" { default = "1.20.2" }
# renovate: datasource=go depName=github.com/moby/go-archive
variable "APPTAINER_GO_ARCHIVE_VERSION" { default = "0.3.0" }
# renovate: datasource=go depName=golang.org/x/net
variable "APPTAINER_NET_VERSION" { default = "0.64.0" }

# renovate: datasource=github-releases depName=TACC/Lmod
variable "LMOD_VERSION" { default = "9.4.5" }
variable "LMOD_SHA256" { default = "05292b7a1d9285a869129726f1429f86393fe274bf12d311828e16df27cdaaf3" }

# Slurm release tag; tracked by its own Renovate rule (renovate.json).
variable "SLURM_TAG" { default = "slurm-25-11-9-1" }
variable "SLURM_SHA256" { default = "c1aa51d19899cd874b0d40c30bd9a1a380ed1643ed1d351d6d3c8b4b33afed06" }

# renovate: datasource=docker depName=sciget-go packageName=golang
variable "SCIGET_GO_VERSION" { default = "1.27.5-bookworm@sha256:d545147393d9f53226bb60624f0f53a6173493c9d3eb456ec800e15b9152036e" }

# The command-line coding agents (components/coding-agents). Each is its
# upstream's release binary; docs/coding-agents.md has their licences.
variable "CODEX_VERSION" { default = "0.180.0" }
variable "CODEX_SHA256_AMD64" { default = "5e71d014a798f154f0bf569f7b3b580b6506ddc3981fadbe8c7947c9bb8ea008" }
variable "CODEX_SHA256_ARM64" { default = "4ed8e88d543f90fb5d695303f739f3ec50a515cf1d8cf04f6c24e3d5c9b7409c" }
variable "CODEX_CODE_MODE_HOST_SHA256_AMD64" { default = "2de8c46ca180946201e04e0ccbdadc595c859b95a4530310ae07b9e6a9636c98" }
variable "CODEX_CODE_MODE_HOST_SHA256_ARM64" { default = "e8bf862489d767f387807ddfd3b1c2c5fd51ecfba38d9fc432a35c83b92590e8" }
# Set to the exact CODEX_VERSION only for a deliberate out-of-range codex-acp
# pairing; verify with CODEX_ACP_RANGE_EXCEPTION=<version> docker buildx bake acp-adapters-test.
variable "CODEX_ACP_RANGE_EXCEPTION" { default = "" }
variable "CLAUDE_CODE_VERSION" { default = "2.1.352" }
variable "CLAUDE_CODE_SHA256_AMD64" { default = "8bc94a846d365351c589c3e249b3c15de0f4fa7b17e32b903ad137d9cfdfa2fa" }
variable "CLAUDE_CODE_SHA256_ARM64" { default = "c8cb45c2b0d99c8ff8c8d5c82bee3164a367da500de74635afb656278edf8588" }
variable "OPENCODE_VERSION" { default = "2.7.0" }
variable "OPENCODE_SHA256_AMD64" { default = "f639c89ca8bf2f48f38f24aef00120238594540cacf89f32272e16dcc2e996e1" }
variable "OPENCODE_SHA256_ARM64" { default = "c6ce12e19eb0f8fd62f2f6e9c711c468ffded55ab4c1e76dc1b44c034f8446e6" }

# Node.js for build stages (acp-adapters, astra-viewer, jupyterlab-freebrowse,
# jupyterlab-myst, jupyterlab-neuroglancer, jupyterlab-scigethelpers,
# jupyterlab-clowder). At runtime acp-adapters shares code-server's Node binary
# (/opt/code-server/lib/node).
# renovate: datasource=docker depName=node
variable "NODE_VERSION" { default = "24.22.3-bookworm-slim@sha256:873f586f3794f52281bd039bf02c048a0be08fde619338f9941bad1eb6b34530" }

# T3 Code (components/t3-code). Its base-path adapter is written against the
# web client of this release; the component's test says when a bump moves it.
# renovate: datasource=github-releases depName=pingdotgg/t3code extractVersion=^v(?<version>.*)$
variable "T3_CODE_VERSION" { default = "0.1.17" }
variable "T3_CODE_SHA256_AMD64" { default = "bf4f5fb427ccc44d980f67884252febc8f34f5902ac07734c1cac2b2b33f332e" }
variable "T3_CODE_SHA256_ARM64" { default = "16e3f22dcad0a3263d8c8908961ab085a7ccdfcbc69abd9400f262a7def0f931" }

# Google Antigravity ACP server for Gemini models in T3 Code (components/antigravity-acp).
# Google publishes the native CLI under a version and build ID.
variable "ANTIGRAVITY_ACP_VERSION" { default = "1.6.7-6098544143237120" }
variable "ANTIGRAVITY_ACP_SHA256_AMD64" { default = "5b977614001ccb9463753b89073c78ad2a38cb1f28f411512f9f1764e8d7f597" }
variable "ANTIGRAVITY_ACP_SHA256_ARM64" { default = "64e6b4a11b351e6b9a7bdd17763671cc0ed1bb49a439c2d0395d6057981b1200" }

# The relay client T3 Connect uses (components/t3-connect): cloudflared's
# release executable. T3 Code checks the version it is given.
# renovate: datasource=github-releases depName=cloudflare/cloudflared
variable "T3_CLOUDFLARED_VERSION" { default = "2026.12.2" }
variable "T3_CLOUDFLARED_SHA256_AMD64" { default = "758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2" }
variable "T3_CLOUDFLARED_SHA256_ARM64" { default = "4dcab96c353485a9b7f3919c2762f2875560553469460c821a696b6f16e2d947" }

# code-server (components/code-server): the upstream release, unmodified.
# renovate: datasource=github-releases depName=coder/code-server extractVersion=^v(?<version>.*)$
variable "CODE_SERVER_VERSION" { default = "4.151.0" }
variable "CODE_SERVER_SHA256_AMD64" { default = "91df6a8166151ff511b353a9e6b55eb07ac510c72f22d1ec2b6283e97a3bdd1a" }
variable "CODE_SERVER_SHA256_ARM64" { default = "c63a93feaf4f902ca3af7a0ce784777d0a0abbcfcf29376a722406696b75b4ef" }
# Security patch for cross-spawn bundled inside code-server (CVE-2026-137199).
# renovate: datasource=npm depName=cross-spawn
variable "CROSS_SPAWN_VERSION" { default = "7.1.2" }
variable "CROSS_SPAWN_SHA256" { default = "0410553aef3843250cad63603c4d808217ac1ed9f16381879b8617696f64c101" }
# renovate: datasource=npm depName=tar
variable "NODE_TAR_VERSION" { default = "8.1.9" }
variable "NODE_TAR_SHA256" { default = "05ebae98f888f03a43bb1e1a15725e5a7f2866152dc4daddc9978aacc1cb6e1e" }
# Security patch for ws bundled inside code-server and its VS Code copy
# (CVE-2026-162252, CVE-2026-162253; GHSA-rx28-c24h-x234, GHSA-w7p6-25gg-jppr,
# GHSA-25qv-j4h4-x525, GHSA-8862-65x6-997w). Drop once a coder/code-server
# release ships ws >= 8.23.4 in both locations.
# renovate: datasource=npm depName=ws
variable "NODE_WS_VERSION" { default = "8.23.4" }
variable "NODE_WS_SHA256" { default = "59990f8b4b3109a7ad3ce00796bf5bfc59a87e2897e9d104b799e0517339ac76" }

# voxl desktop streaming server (components/voxl), fetched from crates.io with
# pinned VOXL_SHA256, patched locally (voxl-mac-clipboard.patch), and built with --locked.
# renovate: datasource=crate depName=voxl-server
variable "VOXL_VERSION" { default = "0.3.4" }
variable "VOXL_SHA256" { default = "03609cf33ddac066a399ff9b5bfc24530578c6f2f8d5c22426e99dd9261aa20e" }

# The GeoJSON viewer for JupyterLab (components/jupyterlab-geojson): the wheel
# from PyPI. Update both together: the SHA-256 is on the wheel's PyPI page.
# renovate: datasource=pypi depName=jupyterlab-geojson
variable "JUPYTERLAB_GEOJSON_VERSION" { default = "3.4.0" }
variable "JUPYTERLAB_GEOJSON_SHA256" { default = "56d9bed9253d0a3b4c6e5ae8ac0685039bfb43775cd356e4979bdf147e89dfc5" }

# The NiiVue viewer for JupyterLab (components/jupyterlab-niivue): the wheel
# on PyPI, one file for every architecture.
# renovate: datasource=pypi depName=jupyterlab-niivue
variable "JUPYTERLAB_NIIVUE_VERSION" { default = "0.6.0" }
variable "JUPYTERLAB_NIIVUE_SHA256" { default = "6139069dfc41bd4c4b41be5d803450fc07e4f3c74a1839c21cfb60a062a870d6" }

# The SeqEyes viewer for Pulseq files (components/jupyterlab-seqeyes): the
# wheel on PyPI, one file for every architecture, and the commit of the same
# release's source, for the licence files the wheel leaves out.
# renovate: datasource=pypi depName=seqeyes-python
variable "SEQEYES_VERSION" { default = "0.4.4" }
variable "SEQEYES_SHA256" { default = "74d27eb23f43c2fc6390975ea551c8d8fe3a4ab65f151881a0c7919c088996d7" }
variable "SEQEYES_COMMIT" { default = "4d0bfca0ce4b61a4b78bfa8059dd0d93c4679cd7" }
variable "SEQEYES_SRC" { default = "https://github.com/bughht/seqeyes_plugin.git#${SEQEYES_COMMIT}" }

# Preinstalled VS Code extensions (components/vscode-core, vscode-niivue,
# vscode-coding-agents), from Open VSX. Three are published per
# platform and have a checksum per architecture; the others are one file.
# renovate: datasource=custom.open-vsx depName=anthropic.claude-code packageName=Anthropic/claude-code
variable "VSCODE_CLAUDE_CODE_VERSION" { default = "2.1.330" }
variable "VSCODE_CLAUDE_CODE_SHA256_AMD64" { default = "e021a291fa6863326ed955485e734c8b71ccd784afb2702a3537287007881957" }
variable "VSCODE_CLAUDE_CODE_SHA256_ARM64" { default = "2e29d36e93db8da8ce0d57ca4e633cac80e8d3c673279406cd6b92be098d8800" }
# renovate: datasource=custom.open-vsx depName=openai.chatgpt packageName=openai/chatgpt
variable "VSCODE_CHATGPT_VERSION" { default = "26.51117.41037" }
variable "VSCODE_CHATGPT_SHA256_AMD64" { default = "24bb529a21656afae3cecc69c7efc42a58e0fee55944c8a3d175a45274954497" }
variable "VSCODE_CHATGPT_SHA256_ARM64" { default = "0812b26dc04cfb6cf624f03222a9397a43e3bc9ef34d69996dc147df43d819ee" }
# renovate: datasource=custom.open-vsx depName=ms-python.python packageName=ms-python/python
variable "VSCODE_PYTHON_VERSION" { default = "2026.10.0" }
variable "VSCODE_PYTHON_SHA256_AMD64" { default = "4a05e50fee8d6c613a4a17f3ee1c9c0e318f0d9bcfa636dbe079d9c8e1506e05" }
variable "VSCODE_PYTHON_SHA256_ARM64" { default = "f16870f6eb1b4303d04189029cf402c81ea5a5595323127eb4e69fa4141e9a95" }
# renovate: datasource=custom.open-vsx depName=ms-toolsai.jupyter packageName=ms-toolsai/jupyter
variable "VSCODE_JUPYTER_VERSION" { default = "2025.9.1" }
variable "VSCODE_JUPYTER_SHA256" { default = "110660656944c4ab0ff687db488c2e8c59c67ec121dcf09bcaa54b6edd9ce71f" }
# renovate: datasource=custom.open-vsx depName=github.vscode-pull-request-github packageName=GitHub/vscode-pull-request-github
variable "VSCODE_GITHUB_PR_VERSION" { default = "0.174.0" }
variable "VSCODE_GITHUB_PR_SHA256" { default = "d777b9c7d59bc1e34a93366633ac254a4299110df3fa77eb4e5fa3ba2d49ed5f" }
# renovate: datasource=custom.open-vsx depName=repreng.csv packageName=ReprEng/csv
variable "VSCODE_CSV_VERSION" { default = "1.5.2" }
variable "VSCODE_CSV_SHA256" { default = "8e3dc016152ce46ec57bc5c0a93144e442b396a4bcff40681ef87f3b06dc8a10" }
# Security patch for papaparse bundled inside repreng.csv (CVE-2026-127056).
# renovate: datasource=npm depName=papaparse
variable "PAPAPARSE_VERSION" { default = "5.7.2" }
variable "PAPAPARSE_SHA256" { default = "06fa9b00eee7d9f606dcf1e2c1b3b3def321688f590191323b7fb96e7170241f" }
# renovate: datasource=custom.open-vsx depName=korbinianeckstein.niivue packageName=KorbinianEckstein/niivue
variable "VSCODE_NIIVUE_VERSION" { default = "2.11.168" }
variable "VSCODE_NIIVUE_SHA256" { default = "df0a0ed8a644ff07c59cb601dbd726be536facc7425886a397500c739ef8a228" }
# renovate: datasource=custom.open-vsx depName=xy-sss.slurm--extension packageName=xy-sss/slurm--extension
variable "VSCODE_SLURM_VERSION" { default = "0.17.0" }
variable "VSCODE_SLURM_SHA256" { default = "7b32d4bb9c4849eaf9a2b8c1807dd7aef32ca7bb5ddee7ae15278d5e788aad4b" }

# VirtualGL for opt-in GPU-accelerated OpenGL rendering via headless EGL
# (components/virtualgl).
# renovate: datasource=github-releases depName=VirtualGL/virtualgl
variable "VIRTUALGL_VERSION" { default = "3.1.5" }
variable "VIRTUALGL_SHA256_AMD64" { default = "df3f7788ce41b182a47c0d298e5cd6d2d63579522cb41825970b7726e825485e" }
variable "VIRTUALGL_SHA256_ARM64" { default = "9ac238e8a18c06d84ef65444a591a7a5bb4c4ce9e8cfdd92f8a2aea35edbb5d7" }

# Scientific workflow engines (components/workflow-engines): Nextflow
# (offline fat executable) and nf-test (JAR). Snakemake is locked via conda/pip.
# Java for Nextflow and nf-test, inside workflow-engines.
# renovate: datasource=github-releases depName=adoptium/temurin21-binaries extractVersion=^jdk-(?<version>.*)$
variable "TEMURIN_JRE_VERSION" { default = "21.0.13.1+2" }
variable "TEMURIN_JRE_SHA256_AMD64" { default = "18f44fab9065217f3ba61d0eef8a7b5f3c3713aa7293001b0d4ac10ede3850f0" }
variable "TEMURIN_JRE_SHA256_ARM64" { default = "52bc58323d9266538a6361a3cf8365fc1186dd9510d7f33f623681c4aabb7e72" }

# renovate: datasource=github-releases depName=nextflow-io/nextflow extractVersion=^v(?<version>.*)$
variable "NEXTFLOW_VERSION" { default = "26.10.9" }
variable "NEXTFLOW_SHA256" { default = "cc24eb05d78e9b52c5f786bc679e5d786c78fc2ef27b3cececf64032c5404a1d" }
# renovate: datasource=github-releases depName=askimed/nf-test extractVersion=^v(?<version>.*)$
variable "NF_TEST_VERSION" { default = "0.9.5" }
variable "NF_TEST_SHA256" { default = "b7679eb90cdc9642bfa89e9634db02ce6e699de53ad35ef0e2f4847634fc1641" }
# Java libraries that replace the copies bundled in nf-test.jar
# (components/workflow-engines/repack-nf-test).
# renovate: datasource=maven depName=com.fasterxml.jackson.core:jackson-databind
variable "JACKSON_VERSION" { default = "2.21.10" }
variable "JACKSON_CORE_SHA256" { default = "2b6b26c0191ec1f6c65229cbaadc14714066f1602b619420d9d619e42ffb68b7" }
variable "JACKSON_DATABIND_SHA256" { default = "5cbec414f9ca96c0426fb34ec1620bb5e22e7a1e8c4270105625aaa1da0fa635" }
variable "JACKSON_YAML_SHA256" { default = "b9aef10960e2186596a70d1cda183163d64b0727247a8a5089a65f34e366e832" }
# renovate: datasource=maven depName=com.fasterxml.jackson.core:jackson-annotations
variable "JACKSON_ANNOTATIONS_VERSION" { default = "2.21" }
variable "JACKSON_ANNOTATIONS_SHA256" { default = "53ca085f4a150f703f49e1aabd935bd03b43e1ea3d55d135438292af22cef56b" }
# renovate: datasource=maven depName=commons-beanutils:commons-beanutils
variable "BEANUTILS_VERSION" { default = "1.11.0" }
variable "BEANUTILS_SHA256" { default = "9e44ba68ec9a3f21286fa2a8bbb003b735c0f69101bb43144b79f4f8aaa74709" }
# renovate: datasource=github-releases depName=viash-io/viash
variable "VIASH_VERSION" { default = "0.9.7" }
variable "VIASH_SHA256" { default = "63f282fa1d49bc6a52fe2e25e265bce8b4223f0d8f521d38094942deb5a1ccc4" }

# Berkeley Advanced Reconstruction Toolbox (BART) for MR sequence development (components/bart).
# renovate: datasource=github-releases depName=mrirecon/bart extractVersion=^v(?<version>.*)$
variable "BART_VERSION" { default = "1.0.00" }
variable "BART_SHA256" { default = "cf8ae4ba5d8152d269b059342e57df4e4a303cae15a122095141d69fddeaf9df" }

# Julia 1.14 for KomaMRI simulation (components/julia). Minor/major bumps
# are gated in renovate.json because Manifest.toml is locked to Julia 1.14.
# renovate: datasource=github-releases depName=JuliaLang/julia extractVersion=^v(?<version>.*)$
variable "JULIA_VERSION" { default = "1.14.0-rc1" }
variable "JULIA_SHA256_AMD64" { default = "381c224e8aa3ae57eb19bd60cf47e1887aacf4d1b9f5ae927255916b1ba6425d" }
variable "JULIA_SHA256_ARM64" { default = "32b20b5cc13a5b7a6b19333e4f836955b93b3dc33624dc8c9776a58bb3530cff" }

# The notebook user, set in the OS layer and used by components that own files.
variable "NB_USER" { default = "jovyan" }
variable "NB_UID" { default = "1000" }
variable "NB_GID" { default = "100" }

# --- Build settings ---------------------------------------------------------

# The platform to build, for example linux/arm64. Empty builds for the machine
# the builder runs on, which is what loads into the local image store. One
# platform per run: CI builds each on its own runner and joins them when it
# publishes.
variable "PLATFORM" { default = "" }
# Image build date (YYYY-MM-DD), shown in the terminal prompt beside the flavour.
# Passed by .github/scripts/bake-args in CI; defaults to "dev" for local builds.
variable "SCIDESKTOP_VERSION" { default = "dev" }
variable "IMAGE" { default = "scidesktop:latest" }
variable "MICRODESKTOP_IMAGE" { default = "microdesktop:latest" }
variable "DATADESKTOP_IMAGE" { default = "datadesktop:latest" }
variable "DERMDESKTOP_IMAGE" { default = "dermdesktop:latest" }
variable "ECODESKTOP_IMAGE" { default = "ecodesktop:latest" }
variable "PRECLINICALDESKTOP_IMAGE" { default = "preclinicaldesktop:latest" }
variable "MOLECULARIMAGINGDESKTOP_IMAGE" { default = "molecularimagingdesktop:latest" }
variable "GENOMICSDESKTOP_IMAGE" { default = "genomicsdesktop:latest" }
variable "OMOPDESKTOP_IMAGE" { default = "omopdesktop:latest" }
variable "NEURODESKTOP_IMAGE" { default = "neurodesktop:latest" }
variable "MRSEQDESKTOP_IMAGE" { default = "mrseqdesktop:latest" }
variable "MOLECULARMODELINGDESKTOP_IMAGE" { default = "molecularmodelingdesktop:latest" }
variable "ENGINEERINGDESKTOP_IMAGE" { default = "engineeringdesktop:latest" }
variable "ASTRONOMYDESKTOP_IMAGE" { default = "astronomydesktop:latest" }
# sciget is built from source at this commit until it publishes an image
# (Renovate tracks its main branch). For local sciget development, build your
# working copy instead: SCIGET_SRC=../sciget docker buildx bake --allow=fs.read=..
variable "SCIGET_COMMIT" { default = "1a3c163b016a3e03894e8a76279c49b0abe6588b" }
variable "SCIGET_SRC" { default = "https://github.com/scigetorg/sciget.git#${SCIGET_COMMIT}" }
# NeuroDesk/neurocontainers recipe icons extracted at build time for the
# JupyterLab Applications tab (Renovate tracks its main branch). For local
# icon development: NEUROCONTAINERS_SRC=../neurocontainers docker buildx bake --allow=fs.read=..
variable "NEUROCONTAINERS_COMMIT" { default = "0c245e6aa2e957f2fe94036ce92bd32d2eb53ce8" }
variable "NEUROCONTAINERS_SRC" { default = "https://github.com/neurodesk/neurocontainers.git#${NEUROCONTAINERS_COMMIT}" }
# Intersect Australia's AI Ready workshop (Apache-2.0): its notebooks, DAGs and
# requirements are taken from this commit (Renovate tracks its main branch).
# After changing it, run components/ai-ready/lock.
variable "AI_READY_COMMIT" { default = "26250b89d323c9981fc1a88c9fe2c0f69993b58d" }
variable "AI_READY_SRC" { default = "https://github.com/IntersectAustralia/ai-ready-containers.git#${AI_READY_COMMIT}" }

# FreeBrowse is built from Neurodesk's fork (BSD-2-Clause), which has no
# release, at this commit (Renovate tracks its main branch).
variable "FREEBROWSE_COMMIT" { default = "5f64059c81b7b9eb01ca6a0d261aeb17d27053d2" }
variable "FREEBROWSE_SRC" { default = "https://github.com/neurodesk/freebrowse.git#${FREEBROWSE_COMMIT}" }

# Google Neuroglancer standalone web client (Apache-2.0, v2.41.2) for OME-Zarr,
# N5, Precomputed, NIfTI and mesh datasets on microdesktop (Renovate tracks master).
variable "NEUROGLANCER_COMMIT" { default = "7785746bf23bd05438b27b76a4efe7be4909235c" }
variable "NEUROGLANCER_SRC" { default = "https://github.com/google/neuroglancer.git#${NEUROGLANCER_COMMIT}" }

# Slurm Queue Manager extension for JupyterLab (NERSC/jupyterlab-slurm,
# BSD-3-Clause): the wheel on PyPI, one file for every architecture.
# renovate: datasource=pypi depName=jupyterlab-slurm
variable "JUPYTERLAB_SLURM_VERSION" { default = "4.1.0" }
variable "JUPYTERLAB_SLURM_SHA256" { default = "c7e36947cd4d1a1bff6739247fd3ddbe27016199efb5620e586c732440d45fce" }

# MyST Markdown extension for JupyterLab and standalone RISE
# (jupyter-book/jupyterlab-myst, BSD-3-Clause), rebuilt from source against
# RISE's core package metadata with YDoc 4 and anchored heading/navigation patches.
# Version + commit SHA are tracked together by Renovate (git-tags); regenerate
# components/jupyterlab-myst/{package.json,pnpm-lock.yaml} with ./lock after bumps.
variable "JUPYTERLAB_MYST_VERSION" { default = "2.7.0" }
variable "JUPYTERLAB_MYST_COMMIT" { default = "402964a9b28d9dd7b617a125a22372d37359a5a2" }
variable "JUPYTERLAB_MYST_SRC" { default = "https://github.com/jupyter-book/jupyterlab-myst.git#${JUPYTERLAB_MYST_COMMIT}" }
# Matches jupyterlab_rise in components/jupyter-env/environment.yml; contract.py
# and the build both verify equality (bump together with jupyter-env).
variable "JUPYTERLAB_RISE_VERSION" { default = "0.43.1" }
variable "JUPYTERLAB_RISE_COMMIT" { default = "4cd877b5d54fcaf1ac79ea62a8e93eaf5945b1f1" }
variable "JUPYTERLAB_RISE_SRC" { default = "https://github.com/jupyterlab-contrib/rise.git#${JUPYTERLAB_RISE_COMMIT}" }
# renovate: datasource=npm depName=pnpm
variable "MYST_PNPM_VERSION" { default = "11.28.10" }
# renovate: datasource=npm depName=@jupyter/ydoc
variable "MYST_YDOC_VERSION" { default = "4.2.0" }

# nf-neuro Nextflow modules for neuroimaging pipelines (neurodesk-compat),
# cloned at a pinned commit (Renovate tracks its main branch).
variable "NF_NEURO_MODULES_COMMIT" { default = "98234c97094e4632b5c910141ae34c779196b2fb" }
variable "NF_NEURO_MODULES_SRC" { default = "https://github.com/nf-neuro/modules.git#${NF_NEURO_MODULES_COMMIT}" }

# ED_MRI and TADRED for MRI protocol optimisation (mrseq-env), cloned at pinned
# commits (Renovate tracks their main branches), plus mikgroup/espirit-python.
variable "EDMRI_COMMIT" { default = "070c387d673618c66d76f02b42950afbb9acf565" }
variable "EDMRI_SRC" { default = "https://github.com/sbb-gh/ED_MRI.git#${EDMRI_COMMIT}" }
variable "TADRED_COMMIT" { default = "781ab5eb9301d2a01dd1065b9d9de7d3a8c9a003" }
variable "TADRED_SRC" { default = "https://github.com/PaddySlator/tadred.git#${TADRED_COMMIT}" }
variable "ESPIRIT_COMMIT" { default = "dedabac4e0ecc1b1b94830fa8bd4b32cec36ca9a" }
variable "ESPIRIT_SHA256" { default = "442bf2f4740d2acaee88375685b06634ed783cd1586a7aa851bdd76ea31333ed" }
# MRI TogetherThon end-to-end pipeline example notebooks (mrseq-env), seeded into
# ~/mritogetherthon-pipeline/ via startup's home-defaults hook (Renovate tracks main).
variable "MRTOGETHERTHON_COMMIT" { default = "97c09fc23edbb27314b18207fdde7366884af054" }
variable "MRTOGETHERTHON_SRC" { default = "https://github.com/MatrixWoo/mritogetherthon-pipeline.git#${MRTOGETHERTHON_COMMIT}" }

# Every image in images/; building one builds the images it is FROM.
group "default" {
  targets = ["scidesktop", "microdesktop", "datadesktop", "dermdesktop", "ecodesktop", "preclinicaldesktop", "molecularimagingdesktop", "genomicsdesktop", "omopdesktop", "neurodesktop", "mrseqdesktop", "molecularmodelingdesktop", "engineeringdesktop", "astronomydesktop"]
}

group "test" {
  targets = [
    "os-ubuntu-test",
    "startup-test",
    "jupyter-env-test",
    "selkies-test",
    "voxl-test",
    "apptainer-test",
    "lmod-test",
    "sciget-test",
    "neurocontainer-icons-test",
    "slurm-test",
    "sciget-all-test",
    "sciget-neuroimaging-test",
    "sciget-microscopy-test",
    "sciget-datascience-test",
    "sciget-dermatology-test",
    "sciget-ecology-test",
    "sciget-preclinical-test",
    "sciget-molecular-imaging-test",
    "sciget-genomics-test",
    "sciget-omop-test",
    "sciget-molecular-modeling-test",
    "sciget-engineering-test",
    "sciget-astronomy-test",
    "eessi-cvmfs-test",
    "jupyterlab-geojson-test",
    "jupyterlab-h5web-test",
    "jupyterlab-niivue-test",
    "jupyterlab-seqeyes-test",
    "jupyterlab-freebrowse-test",
    "jupyterlab-neuroglancer-test",
    "jupyterlab-tabular-viewer-test",
    "micromamba-test",
    "ai-ready-test",
    "coding-agents-test",
    "acp-adapters-test",
    "antigravity-acp-test",
    "t3-code-test",
    "t3-connect-test",
    "code-server-test",
    "datalad-test",
    "sciget-jobs-test",
    "lightcone-test",
    "astra-viewer-test",
    "neurodesk-cvmfs-test",
    "neurodesk-agents-test",
    "scigethelpers-cli-test",
    "jupyterlab-scigethelpers-test",
    "vscode-core-test",
    "vscode-niivue-test",
    "vscode-coding-agents-test",
    "notebook-intelligence-test",
    "virtualgl-test",
    "jupyterlab-myst-test",
    "jupyterlab-slurm-test",
    "launcher-links-test",
    "openmetadata-link-test",
    "workflow-engines-test",
    "viash-hub-test",
    "microscopy-env-test",
    "microscopy-agents-test",
    "clowder-test",
    "jupyterlab-clowder-test",
    "datascience-env-test",
    "dermatology-env-test",
    "ecology-env-test",
    "preclinical-env-test",
    "molecular-imaging-env-test",
    "genomics-env-test",
    "genomics-agents-test",
    "omop-env-test",
    "omop-runtime-test",
    "omop-agents-test",
    "neuroimaging-env-test",
    "neurodesk-compat-test",
    "bart-test",
    "julia-test",
    "mrseq-env-test",
    "molecular-modeling-env-test",
    "engineering-env-test",
    "astronomy-env-test",
    "rclone-test",
    "gh-test",
    "aria2-test",
    "tcsh-test",
  ]
}

# Docker Hub limits anonymous pulls, which fails builds on the ARM runners. Its
# images come from Google's mirror instead, and so does the Dockerfile frontend:
# BUILDKIT_SYNTAX replaces the "# syntax" line of every Dockerfile.
target "_common" {
  platforms = PLATFORM == "" ? [] : [PLATFORM]
  args = {
    BUILDKIT_SYNTAX = "mirror.gcr.io/docker/dockerfile:${BUILDKIT_DOCKERFILE_VERSION}"
  }
}

# --- OS layer ---------------------------------------------------------------

# The runtime OS layer the image is assembled on.
target "os-ubuntu" {
  inherits = ["_common"]
  context  = "components/os-ubuntu"
  target   = "os"
  contexts = {
    tests      = "test"
    components = "components"
  }
  args = {
    UBUNTU_IMAGE             = "mirror.gcr.io/library/ubuntu:${UBUNTU}"
    APT_CACHE_ID             = "ubuntu-${regex("^[^@]+", UBUNTU)}"
    APT_SNAPSHOT             = APT_SNAPSHOT
    CVMFS_VERSION            = CVMFS_VERSION
    CVMFS_SHA256_AMD64       = CVMFS_SHA256_AMD64
    CVMFS_SHA256_ARM64       = CVMFS_SHA256_ARM64
    CVMFS_LIBS_SHA256_AMD64  = CVMFS_LIBS_SHA256_AMD64
    CVMFS_LIBS_SHA256_ARM64  = CVMFS_LIBS_SHA256_ARM64
    CVMFS_FUSE3_SHA256_AMD64 = CVMFS_FUSE3_SHA256_AMD64
    CVMFS_FUSE3_SHA256_ARM64 = CVMFS_FUSE3_SHA256_ARM64
    CVMFS_CONFIG_VERSION     = CVMFS_CONFIG_VERSION
    CVMFS_CONFIG_NONE_SHA256 = CVMFS_CONFIG_NONE_SHA256
    NB_USER                  = NB_USER
    NB_UID                   = NB_UID
    NB_GID                   = NB_GID
  }
}

target "os-ubuntu-test" {
  inherits = ["os-ubuntu"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# --- Components ------------------------------------------------------------------

# Every component: "os" is the runtime OS its test runs on; UBUNTU_IMAGE is for
# the build stage and the stage that lays out its rootfs/.
target "_component" {
  inherits = ["_common"]
  args = {
    UBUNTU_IMAGE = "mirror.gcr.io/library/ubuntu:${UBUNTU}"
    APT_CACHE_ID = "ubuntu-${regex("^[^@]+", UBUNTU)}"
  }
  contexts = {
    os         = "target:os-ubuntu"
    micromamba = "target:micromamba"
    tests      = "test"
    components = "components"
  }
}

# A build tool for the conda-based components; not copied into the image.
target "micromamba" {
  inherits = ["_common"]
  contexts = {
    os         = "target:os-ubuntu"
    components = "components"
  }
  context = "components/micromamba"
  target  = "component"
  args = {
    UBUNTU_IMAGE            = "mirror.gcr.io/library/ubuntu:${UBUNTU}"
    APT_CACHE_ID            = "ubuntu-${regex("^[^@]+", UBUNTU)}"
    MICROMAMBA_VERSION      = MICROMAMBA_VERSION
    MICROMAMBA_SHA256_AMD64 = MICROMAMBA_SHA256_AMD64
    MICROMAMBA_SHA256_ARM64 = MICROMAMBA_SHA256_ARM64
  }
}

target "startup" {
  inherits = ["_component"]
  context  = "components/startup"
  target   = "component"
}

target "startup-test" {
  inherits = ["startup"]
  target   = "test"
  output   = ["type=cacheonly"]
}

target "jupyter-env" {
  inherits = ["_component"]
  context  = "components/jupyter-env"
  target   = "component"
  args = {
    NB_UID = NB_UID
    NB_GID = NB_GID
  }
}

target "jupyter-env-test" {
  inherits = ["jupyter-env"]
  target   = "test"
  output   = ["type=cacheonly"]
}

target "selkies" {
  inherits = ["_component"]
  context  = "components/selkies"
  target   = "component"
}

target "selkies-test" {
  inherits = ["selkies"]
  target   = "test"
  contexts = { startup = "target:startup" }
  output   = ["type=cacheonly"]
}

target "voxl" {
  inherits = ["_component"]
  context  = "components/voxl"
  target   = "component"
  args = {
    VOXL_VERSION = VOXL_VERSION
    VOXL_SHA256  = VOXL_SHA256
  }
}

target "voxl-test" {
  inherits = ["voxl"]
  target   = "test"
  contexts = {
    jupyter-env = "target:jupyter-env"
    startup     = "target:startup"
  }
  output   = ["type=cacheonly"]
}

target "apptainer" {
  inherits = ["_component"]
  context  = "components/apptainer"
  target   = "component"
  args = {
    APPTAINER_VERSION            = APPTAINER_VERSION
    APPTAINER_SHA256             = APPTAINER_SHA256
    APPTAINER_GO_VERSION         = APPTAINER_GO_VERSION
    APPTAINER_GRPC_VERSION       = APPTAINER_GRPC_VERSION
    APPTAINER_CRYPTO_VERSION     = APPTAINER_CRYPTO_VERSION
    APPTAINER_JOSE_VERSION       = APPTAINER_JOSE_VERSION
    APPTAINER_COMPRESS_VERSION   = APPTAINER_COMPRESS_VERSION
    APPTAINER_GO_ARCHIVE_VERSION = APPTAINER_GO_ARCHIVE_VERSION
    APPTAINER_NET_VERSION        = APPTAINER_NET_VERSION
  }
}

target "apptainer-test" {
  inherits = ["apptainer"]
  target   = "test"
  contexts = { startup = "target:startup" }
  output   = ["type=cacheonly"]
}

target "lmod" {
  inherits = ["_component"]
  context  = "components/lmod"
  target   = "component"
  args = {
    LMOD_VERSION = LMOD_VERSION
    LMOD_SHA256  = LMOD_SHA256
  }
}

target "lmod-test" {
  inherits = ["lmod"]
  target   = "test"
  contexts = { tcsh = "target:tcsh" }
  output   = ["type=cacheonly"]
}

target "sciget" {
  inherits = ["_component"]
  context  = "components/sciget"
  target   = "component"
  contexts = { sciget-src = SCIGET_SRC }
  args = {
    SCIGET_GO_VERSION = SCIGET_GO_VERSION
    NB_UID            = NB_UID
    NB_GID            = NB_GID
  }
}

target "sciget-test" {
  inherits = ["sciget"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# A Slurm queue for the session, run as the notebook user; Slurm built from
# source into /opt/slurm.
target "slurm" {
  inherits = ["_component"]
  context  = "components/slurm"
  target   = "component"
  args = {
    NB_UID       = NB_UID
    NB_GID       = NB_GID
    SLURM_TAG    = SLURM_TAG
    SLURM_SHA256 = SLURM_SHA256
  }
}

target "slurm-test" {
  inherits = ["slurm"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# The catalogs of tools sciget offers every user of an image. The base image
# copies sciget-all (every domain catalog); domain images narrow the offered
# tools by copying their own catalog component over /etc/sciget/catalogs.json.
# Their tests run sciget, so they borrow it.
target "sciget-all" {
  inherits = ["_component"]
  context  = "components/sciget-all"
  target   = "component"
  contexts = { sciget = "target:sciget" }
}

target "sciget-all-test" {
  inherits = ["sciget-all"]
  target   = "test"
  output   = ["type=cacheonly"]
}

target "sciget-neuroimaging" {
  inherits = ["_component"]
  context  = "components/sciget-neuroimaging"
  target   = "component"
  contexts = { sciget = "target:sciget" }
}

target "sciget-neuroimaging-test" {
  inherits = ["sciget-neuroimaging"]
  target   = "test"
  output   = ["type=cacheonly"]
}

target "sciget-microscopy" {
  inherits = ["_component"]
  context  = "components/sciget-microscopy"
  target   = "component"
  contexts = { sciget = "target:sciget" }
}

target "sciget-microscopy-test" {
  inherits = ["sciget-microscopy"]
  target   = "test"
  output   = ["type=cacheonly"]
}

target "sciget-datascience" {
  inherits = ["_component"]
  context  = "components/sciget-datascience"
  target   = "component"
  contexts = { sciget = "target:sciget" }
}

target "sciget-datascience-test" {
  inherits = ["sciget-datascience"]
  target   = "test"
  output   = ["type=cacheonly"]
}

target "sciget-dermatology" {
  inherits = ["_component"]
  context  = "components/sciget-dermatology"
  target   = "component"
  contexts = { sciget = "target:sciget" }
}

target "sciget-dermatology-test" {
  inherits = ["sciget-dermatology"]
  target   = "test"
  output   = ["type=cacheonly"]
}

target "sciget-ecology" {
  inherits = ["_component"]
  context  = "components/sciget-ecology"
  target   = "component"
  contexts = { sciget = "target:sciget" }
}

target "sciget-ecology-test" {
  inherits = ["sciget-ecology"]
  target   = "test"
  output   = ["type=cacheonly"]
}

target "sciget-preclinical" {
  inherits = ["_component"]
  context  = "components/sciget-preclinical"
  target   = "component"
  contexts = { sciget = "target:sciget" }
}

target "sciget-preclinical-test" {
  inherits = ["sciget-preclinical"]
  target   = "test"
  output   = ["type=cacheonly"]
}

target "sciget-molecular-imaging" {
  inherits = ["_component"]
  context  = "components/sciget-molecular-imaging"
  target   = "component"
  contexts = { sciget = "target:sciget" }
}

target "sciget-molecular-imaging-test" {
  inherits = ["sciget-molecular-imaging"]
  target   = "test"
  output   = ["type=cacheonly"]
}

target "sciget-genomics" {
  inherits = ["_component"]
  context  = "components/sciget-genomics"
  target   = "component"
  contexts = { sciget = "target:sciget" }
}

target "sciget-genomics-test" {
  inherits = ["sciget-genomics"]
  target   = "test"
  output   = ["type=cacheonly"]
}

target "sciget-molecular-modeling" {
  inherits = ["_component"]
  context  = "components/sciget-molecular-modeling"
  target   = "component"
  contexts = { sciget = "target:sciget" }
}

target "sciget-molecular-modeling-test" {
  inherits = ["sciget-molecular-modeling"]
  target   = "test"
  output   = ["type=cacheonly"]
}

target "sciget-engineering" {
  inherits = ["_component"]
  context  = "components/sciget-engineering"
  target   = "component"
  contexts = { sciget = "target:sciget" }
}

target "sciget-engineering-test" {
  inherits = ["sciget-engineering"]
  target   = "test"
  output   = ["type=cacheonly"]
}

target "sciget-astronomy" {
  inherits = ["_component"]
  context  = "components/sciget-astronomy"
  target   = "component"
  contexts = { sciget = "target:sciget" }
}

target "sciget-astronomy-test" {
  inherits = ["sciget-astronomy"]
  target   = "test"
  output   = ["type=cacheonly"]
}

target "sciget-omop" {
  inherits = ["_component"]
  context  = "components/sciget-omop"
  target   = "component"
  contexts = { sciget = "target:sciget" }
}

target "sciget-omop-test" {
  inherits = ["sciget-omop"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# The EESSI CVMFS repository (software.eessi.io), Lmod integration, and
# curated desktop app launcher hooks (included in scidesktop for all images).
target "eessi-cvmfs" {
  inherits = ["_component"]
  context  = "components/eessi-cvmfs"
  target   = "component"
  args = {
    EESSI_CVMFS_CONFIG_VERSION = EESSI_CVMFS_CONFIG_VERSION
    EESSI_CVMFS_CONFIG_SHA256  = EESSI_CVMFS_CONFIG_SHA256
  }
}

target "eessi-cvmfs-test" {
  inherits = ["eessi-cvmfs"]
  target   = "test"
  output   = ["type=cacheonly"]
}

target "neurocontainer-icons" {
  inherits = ["_component"]
  context  = "components/neurocontainer-icons"
  target   = "component"
  contexts = { neurocontainers-src = NEUROCONTAINERS_SRC }
  args = {
    NEUROCONTAINERS_COMMIT = NEUROCONTAINERS_COMMIT
  }
}

target "neurocontainer-icons-test" {
  inherits = ["neurocontainer-icons"]
  target   = "test"
  contexts = {
    neurocontainers-src = NEUROCONTAINERS_SRC
    selkies             = "target:selkies"
  }
  output   = ["type=cacheonly"]
}

# File viewers for JupyterLab (GeoJSON, H5Web, NiiVue and FreeBrowse). Each is a
# JupyterLab extension, most with a server extension, outside the Jupyter
# environment; their builds and tests borrow that environment.
target "jupyterlab-geojson" {
  inherits = ["_component"]
  context  = "components/jupyterlab-geojson"
  target   = "component"
  contexts = { jupyter-env = "target:jupyter-env" }
  args = {
    JUPYTERLAB_GEOJSON_VERSION = JUPYTERLAB_GEOJSON_VERSION
    JUPYTERLAB_GEOJSON_SHA256  = JUPYTERLAB_GEOJSON_SHA256
  }
}

target "jupyterlab-geojson-test" {
  inherits = ["jupyterlab-geojson"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Its versions are in components/jupyterlab-h5web/requirements.in.
target "jupyterlab-h5web" {
  inherits = ["_component"]
  context  = "components/jupyterlab-h5web"
  target   = "component"
  contexts = { jupyter-env = "target:jupyter-env" }
}

target "jupyterlab-h5web-test" {
  inherits = ["jupyterlab-h5web"]
  target   = "test"
  output   = ["type=cacheonly"]
}

target "jupyterlab-niivue" {
  inherits = ["_component"]
  context  = "components/jupyterlab-niivue"
  target   = "component"
  contexts = { jupyter-env = "target:jupyter-env" }
  args = {
    JUPYTERLAB_NIIVUE_VERSION = JUPYTERLAB_NIIVUE_VERSION
    JUPYTERLAB_NIIVUE_SHA256  = JUPYTERLAB_NIIVUE_SHA256
  }
}

target "jupyterlab-niivue-test" {
  inherits = ["jupyterlab-niivue"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Its versions are in components/jupyterlab-tabular-viewer/requirements.in.
target "jupyterlab-tabular-viewer" {
  inherits = ["_component"]
  context  = "components/jupyterlab-tabular-viewer"
  target   = "component"
  contexts = { jupyter-env = "target:jupyter-env" }
}

target "jupyterlab-tabular-viewer-test" {
  inherits = ["jupyterlab-tabular-viewer"]
  target   = "test"
  contexts = {
    jupyter-env     = "target:jupyter-env"
    datascience-env = "target:datascience-env"
    omop-env        = "target:omop-env"
  }
  output = ["type=cacheonly"]
}

target "jupyterlab-seqeyes" {
  inherits = ["_component"]
  context  = "components/jupyterlab-seqeyes"
  target   = "component"
  contexts = {
    jupyter-env = "target:jupyter-env"
    seqeyes-src = SEQEYES_SRC
  }
  args = {
    SEQEYES_VERSION = SEQEYES_VERSION
    SEQEYES_SHA256  = SEQEYES_SHA256
  }
}

target "jupyterlab-seqeyes-test" {
  inherits = ["jupyterlab-seqeyes"]
  target   = "test"
  output   = ["type=cacheonly"]
}

target "jupyterlab-freebrowse" {
  inherits = ["_component"]
  context  = "components/jupyterlab-freebrowse"
  target   = "component"
  contexts = {
    jupyter-env    = "target:jupyter-env"
    freebrowse-src = FREEBROWSE_SRC
  }
  args = {
    NODE_VERSION      = NODE_VERSION
    FREEBROWSE_COMMIT = FREEBROWSE_COMMIT
  }
}

target "jupyterlab-freebrowse-test" {
  inherits = ["jupyterlab-freebrowse"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: Neuroglancer viewer for TIFF, OME-Zarr, N5, Precomputed, NIfTI and
# mesh datasets. Copied by microdesktop and dermdesktop. The versions of its
# Python packages are in components/jupyterlab-neuroglancer/requirements.in.
target "jupyterlab-neuroglancer" {
  inherits = ["_component"]
  context  = "components/jupyterlab-neuroglancer"
  target   = "component"
  contexts = {
    jupyter-env      = "target:jupyter-env"
    neuroglancer-src = NEUROGLANCER_SRC
  }
  args = {
    NODE_VERSION        = NODE_VERSION
    NEUROGLANCER_COMMIT = NEUROGLANCER_COMMIT
  }
}

target "jupyterlab-neuroglancer-test" {
  inherits = ["jupyterlab-neuroglancer"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Operator-configured external launcher tiles (via /etc/scidesktop/launcher-links.d/
# drop-ins such as microdesktop's WEBKNOSSOS or datadesktop's OpenMetadata tile,
# or SCIDESKTOP_LAUNCHER_LINKS).
target "launcher-links" {
  inherits = ["_component"]
  context  = "components/launcher-links"
  target   = "component"
  contexts = {
    jupyter-env = "target:jupyter-env"
  }
  args = {
    NODE_VERSION = NODE_VERSION
  }
}

target "launcher-links-test" {
  inherits = ["launcher-links"]
  target   = "test"
  output   = ["type=cacheonly"]
}

target "micromamba-test" {
  inherits = ["micromamba"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: not in the base. The datadesktop image copies it.
target "ai-ready" {
  inherits = ["_component"]
  context  = "components/ai-ready"
  target   = "component"
  contexts = { ai-ready-src = AI_READY_SRC }
  args = {
    AI_READY_COMMIT = AI_READY_COMMIT
  }
}

target "ai-ready-test" {
  inherits = ["ai-ready"]
  target   = "test"
  contexts = { startup = "target:startup" }
  output   = ["type=cacheonly"]
}

# Codex, Claude Code and OpenCode for terminals (included in scidesktop).
target "coding-agents" {
  inherits = ["_component"]
  context  = "components/coding-agents"
  target   = "component"
  args = {
    CODEX_VERSION                     = CODEX_VERSION
    CODEX_SHA256_AMD64                = CODEX_SHA256_AMD64
    CODEX_SHA256_ARM64                = CODEX_SHA256_ARM64
    CODEX_CODE_MODE_HOST_SHA256_AMD64 = CODEX_CODE_MODE_HOST_SHA256_AMD64
    CODEX_CODE_MODE_HOST_SHA256_ARM64 = CODEX_CODE_MODE_HOST_SHA256_ARM64
    CLAUDE_CODE_VERSION               = CLAUDE_CODE_VERSION
    CLAUDE_CODE_SHA256_AMD64          = CLAUDE_CODE_SHA256_AMD64
    CLAUDE_CODE_SHA256_ARM64          = CLAUDE_CODE_SHA256_ARM64
    OPENCODE_VERSION                  = OPENCODE_VERSION
    OPENCODE_SHA256_AMD64             = OPENCODE_SHA256_AMD64
    OPENCODE_SHA256_ARM64             = OPENCODE_SHA256_ARM64
  }
}

target "coding-agents-test" {
  inherits = ["coding-agents"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# The adapters that give Jupyter AI's chat a Codex and a Claude Code persona
# (included in scidesktop). Their test starts them with those agents and the
# Jupyter environment.
target "acp-adapters" {
  inherits = ["_component"]
  context  = "components/acp-adapters"
  target   = "component"
  contexts = {
    code-server   = "target:code-server"
    coding-agents = "target:coding-agents"
    jupyter-env   = "target:jupyter-env"
  }
  args = {
    NODE_VERSION              = NODE_VERSION
    CODEX_VERSION             = CODEX_VERSION
    CODEX_ACP_RANGE_EXCEPTION = CODEX_ACP_RANGE_EXCEPTION
  }
}

target "acp-adapters-test" {
  inherits = ["acp-adapters"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Google Antigravity ACP server for Gemini models in T3 Code (included in
# scidesktop). Its test runs an ACP initialize handshake using jupyter-env's Python.
target "antigravity-acp" {
  inherits = ["_component"]
  context  = "components/antigravity-acp"
  target   = "component"
  contexts = { jupyter-env = "target:jupyter-env" }
  args = {
    ANTIGRAVITY_ACP_VERSION      = ANTIGRAVITY_ACP_VERSION
    ANTIGRAVITY_ACP_SHA256_AMD64 = ANTIGRAVITY_ACP_SHA256_AMD64
    ANTIGRAVITY_ACP_SHA256_ARM64 = ANTIGRAVITY_ACP_SHA256_ARM64
  }
}

target "antigravity-acp-test" {
  inherits = ["antigravity-acp"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# T3 Code behind the notebook server, as the scigent.ai tile (included in
# scidesktop). Its test runs it through a notebook server, so it borrows the
# Jupyter environment.
target "t3-code" {
  inherits = ["_component"]
  context  = "components/t3-code"
  target   = "component"
  contexts = { jupyter-env = "target:jupyter-env" }
  args = {
    T3_CODE_VERSION      = T3_CODE_VERSION
    T3_CODE_SHA256_AMD64 = T3_CODE_SHA256_AMD64
    T3_CODE_SHA256_ARM64 = T3_CODE_SHA256_ARM64
  }
}

target "t3-code-test" {
  inherits = ["t3-code"]
  contexts = {
    code-server     = "target:code-server"
    coding-agents   = "target:coding-agents"
    antigravity-acp = "target:antigravity-acp"
  }
  target   = "test"
  output   = ["type=cacheonly"]
}

# T3 Connect for T3 Code (included in scidesktop). Its test runs both through
# a notebook server, so it borrows T3 Code and the Jupyter environment.
target "t3-connect" {
  inherits = ["_component"]
  context  = "components/t3-connect"
  target   = "component"
  contexts = {
    t3-code     = "target:t3-code"
    jupyter-env = "target:jupyter-env"
  }
  args = {
    T3_CLOUDFLARED_VERSION      = T3_CLOUDFLARED_VERSION
    T3_CLOUDFLARED_SHA256_AMD64 = T3_CLOUDFLARED_SHA256_AMD64
    T3_CLOUDFLARED_SHA256_ARM64 = T3_CLOUDFLARED_SHA256_ARM64
  }
}

target "t3-connect-test" {
  inherits = ["t3-connect"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: code-server (VS Code in the browser) as the VS Code tile.
target "code-server" {
  inherits = ["_component"]
  context  = "components/code-server"
  target   = "component"
  args = {
    CODE_SERVER_VERSION      = CODE_SERVER_VERSION
    CODE_SERVER_SHA256_AMD64 = CODE_SERVER_SHA256_AMD64
    CODE_SERVER_SHA256_ARM64 = CODE_SERVER_SHA256_ARM64
    CROSS_SPAWN_VERSION      = CROSS_SPAWN_VERSION
    CROSS_SPAWN_SHA256       = CROSS_SPAWN_SHA256
    NODE_TAR_VERSION         = NODE_TAR_VERSION
    NODE_TAR_SHA256          = NODE_TAR_SHA256
    NODE_WS_VERSION          = NODE_WS_VERSION
    NODE_WS_SHA256           = NODE_WS_SHA256
  }
}

target "code-server-test" {
  inherits = ["code-server"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# DataLad and git-annex for terminals, in an isolated venv backed by jupyter-env.
target "datalad" {
  inherits = ["_component"]
  context  = "components/datalad"
  target   = "component"
  contexts = { jupyter-env = "target:jupyter-env" }
}

target "datalad-test" {
  inherits = ["datalad"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Reproducible containerized Slurm jobs over SSH (`sciget-jobs`), backed by
# jupyter-env's Python, DataLad/git-annex, and Apptainer.
target "sciget-jobs" {
  inherits = ["_component"]
  context  = "components/sciget-jobs"
  target   = "component"
  contexts = {
    jupyter-env = "target:jupyter-env"
    datalad     = "target:datalad"
    apptainer   = "target:apptainer"
    scripts     = "scripts"
  }
}

target "sciget-jobs-test" {
  inherits = ["sciget-jobs"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Lightcone's lc in an isolated venv backed by jupyter-env, with a compute
# catalog sized to the session's Slurm queue.
target "lightcone" {
  inherits = ["_component"]
  context  = "components/lightcone"
  target   = "component"
  contexts = { jupyter-env = "target:jupyter-env" }
}

target "lightcone-test" {
  inherits = ["lightcone"]
  target   = "test"
  contexts = {
    jupyter-env = "target:jupyter-env"
    datalad     = "target:datalad"
  }
  output   = ["type=cacheonly"]
}

# Read-only, universe-aware ASTRA provenance viewer (anywidget + Jupyter
# server extension + JupyterLab file-browser extension for astra.yaml).
target "astra-viewer" {
  inherits = ["_component"]
  context  = "components/astra-viewer"
  target   = "component"
  contexts = { jupyter-env = "target:jupyter-env" }
  args = {
    NODE_VERSION = NODE_VERSION
    NB_UID       = NB_UID
    NB_GID       = NB_GID
  }
}

target "astra-viewer-test" {
  inherits = ["astra-viewer"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Base: the Neurodesk CVMFS repository's configuration and public key.
target "neurodesk-cvmfs" {
  inherits = ["_component"]
  context  = "components/neurodesk-cvmfs"
  target   = "component"
}

target "neurodesk-cvmfs-test" {
  inherits = ["neurodesk-cvmfs"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: Neurodesk's defaults for the coding agents, through the
# coding-agents component's extension points. Its test gives a new home its
# defaults and runs OpenCode, so it borrows those two components.
target "neurodesk-agents" {
  inherits = ["_component"]
  context  = "components/neurodesk-agents"
  target   = "component"
  contexts = {
    coding-agents = "target:coding-agents"
    startup       = "target:startup"
  }
}

target "neurodesk-agents-test" {
  inherits = ["neurodesk-agents"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: core scientific VS Code extensions (Python, Jupyter, GitHub PRs,
# CSV, Slurm) in code-server's system extensions folder. Shared across domain
# images with code-server.
target "vscode-core" {
  inherits = ["_component"]
  context  = "components/vscode-core"
  target   = "component"
  contexts = {
    code-server = "target:code-server"
    jupyter-env = "target:jupyter-env"
  }
  args = {
    VSCODE_PYTHON_VERSION      = VSCODE_PYTHON_VERSION
    VSCODE_PYTHON_SHA256_AMD64 = VSCODE_PYTHON_SHA256_AMD64
    VSCODE_PYTHON_SHA256_ARM64 = VSCODE_PYTHON_SHA256_ARM64
    VSCODE_JUPYTER_VERSION     = VSCODE_JUPYTER_VERSION
    VSCODE_JUPYTER_SHA256      = VSCODE_JUPYTER_SHA256
    VSCODE_GITHUB_PR_VERSION   = VSCODE_GITHUB_PR_VERSION
    VSCODE_GITHUB_PR_SHA256    = VSCODE_GITHUB_PR_SHA256
    VSCODE_CSV_VERSION         = VSCODE_CSV_VERSION
    VSCODE_CSV_SHA256          = VSCODE_CSV_SHA256
    PAPAPARSE_VERSION          = PAPAPARSE_VERSION
    PAPAPARSE_SHA256           = PAPAPARSE_SHA256
    VSCODE_SLURM_VERSION       = VSCODE_SLURM_VERSION
    VSCODE_SLURM_SHA256        = VSCODE_SLURM_SHA256
  }
}

target "vscode-core-test" {
  inherits = ["vscode-core"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: the NiiVue VS Code extension for imaging desktops.
target "vscode-niivue" {
  inherits = ["_component"]
  context  = "components/vscode-niivue"
  target   = "component"
  contexts = {
    code-server = "target:code-server"
    jupyter-env = "target:jupyter-env"
  }
  args = {
    VSCODE_NIIVUE_VERSION = VSCODE_NIIVUE_VERSION
    VSCODE_NIIVUE_SHA256  = VSCODE_NIIVUE_SHA256
  }
}

target "vscode-niivue-test" {
  inherits = ["vscode-niivue"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# The Claude Code and Codex VS Code extensions (included in base scidesktop).
target "vscode-coding-agents" {
  inherits = ["_component"]
  context  = "components/vscode-coding-agents"
  target   = "component"
  contexts = {
    code-server   = "target:code-server"
    coding-agents = "target:coding-agents"
    jupyter-env   = "target:jupyter-env"
  }
  args = {
    VSCODE_CLAUDE_CODE_VERSION      = VSCODE_CLAUDE_CODE_VERSION
    VSCODE_CLAUDE_CODE_SHA256_AMD64 = VSCODE_CLAUDE_CODE_SHA256_AMD64
    VSCODE_CLAUDE_CODE_SHA256_ARM64 = VSCODE_CLAUDE_CODE_SHA256_ARM64
    VSCODE_CHATGPT_VERSION          = VSCODE_CHATGPT_VERSION
    VSCODE_CHATGPT_SHA256_AMD64     = VSCODE_CHATGPT_SHA256_AMD64
    VSCODE_CHATGPT_SHA256_ARM64     = VSCODE_CHATGPT_SHA256_ARM64
  }
}

target "vscode-coding-agents-test" {
  inherits = ["vscode-coding-agents"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Notebook Intelligence for JupyterLab (included in base scidesktop).
target "notebook-intelligence" {
  inherits = ["_component"]
  context  = "components/notebook-intelligence"
  target   = "component"
  contexts = {
    jupyter-env   = "target:jupyter-env"
    coding-agents = "target:coding-agents"
  }
}

target "notebook-intelligence-test" {
  inherits = ["notebook-intelligence"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# The `scigethelpers` command (cite, kernel, uv, check, info, agent preflight),
# included in scidesktop. Its test runs with Lmod, the session's Slurm queue
# and the Jupyter environment's Python, so it borrows those three components.
target "scigethelpers-cli" {
  inherits = ["_component"]
  context  = "components/scigethelpers-cli"
  target   = "component"
  contexts = {
    lmod        = "target:lmod"
    slurm       = "target:slurm"
    sciget-jobs = "target:sciget-jobs"
    jupyter-env = "target:jupyter-env"
  }
}

target "scigethelpers-cli-test" {
  inherits = ["scigethelpers-cli"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# The `clowder` CLI for pulling and pushing datasets with NCSA Clowder v1 and
# Clowder v2 servers, plus an optional SCIDESKTOP_CLOWDER_URL launcher tile.
# Pure Python running on jupyter-env's /opt/conda interpreter (which locks httpx).
target "clowder" {
  inherits = ["_component"]
  context  = "components/clowder"
  target   = "component"
  contexts = {
    jupyter-env    = "target:jupyter-env"
    launcher-links = "target:launcher-links"
  }
}

target "clowder-test" {
  inherits = ["clowder"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Clowder Data Sync panel for JupyterLab (Launcher tile, Command Palette, and
# authenticated Tornado API wrapping `clowder`), optional component in microdesktop.
target "jupyterlab-clowder" {
  inherits = ["_component"]
  context  = "components/jupyterlab-clowder"
  target   = "component"
  contexts = {
    jupyter-env = "target:jupyter-env"
    clowder     = "target:clowder"
  }
  args = {
    NODE_VERSION = NODE_VERSION
  }
}

target "jupyterlab-clowder-test" {
  inherits = ["jupyterlab-clowder"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Sciget Helpers panel for JupyterLab (Launcher tile, Command Palette,
# background startup tab on fresh workspaces, and authenticated API for
# scigethelpers), included in scidesktop.
target "jupyterlab-scigethelpers" {
  inherits = ["_component"]
  context  = "components/jupyterlab-scigethelpers"
  target   = "component"
  contexts = {
    jupyter-env       = "target:jupyter-env"
    scigethelpers-cli = "target:scigethelpers-cli"
  }
  args = {
    NODE_VERSION = NODE_VERSION
  }
}

target "jupyterlab-scigethelpers-test" {
  inherits = ["jupyterlab-scigethelpers"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# VirtualGL for opt-in GPU-accelerated OpenGL rendering via headless EGL
# (included in scidesktop).
target "virtualgl" {
  inherits = ["_component"]
  context  = "components/virtualgl"
  target   = "component"
  args = {
    VIRTUALGL_VERSION      = VIRTUALGL_VERSION
    VIRTUALGL_SHA256_AMD64 = VIRTUALGL_SHA256_AMD64
    VIRTUALGL_SHA256_ARM64 = VIRTUALGL_SHA256_ARM64
  }
}

target "virtualgl-test" {
  inherits = ["virtualgl"]
  target   = "test"
  contexts = { startup = "target:startup" }
  output   = ["type=cacheonly"]
}

# MyST Markdown renderer for JupyterLab and RISE (included in scidesktop).
target "jupyterlab-myst" {
  inherits = ["_component"]
  context  = "components/jupyterlab-myst"
  target   = "component"
  contexts = {
    jupyter-env         = "target:jupyter-env"
    jupyterlab-myst-src = JUPYTERLAB_MYST_SRC
    jupyterlab-rise-src = JUPYTERLAB_RISE_SRC
  }
  args = {
    NODE_VERSION            = NODE_VERSION
    JUPYTERLAB_MYST_VERSION = JUPYTERLAB_MYST_VERSION
    JUPYTERLAB_RISE_VERSION = JUPYTERLAB_RISE_VERSION
    MYST_PNPM_VERSION       = MYST_PNPM_VERSION
    MYST_YDOC_VERSION       = MYST_YDOC_VERSION
  }
}

target "jupyterlab-myst-test" {
  inherits = ["jupyterlab-myst"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Slurm Queue Manager extension for JupyterLab (included in scidesktop).
target "jupyterlab-slurm" {
  inherits = ["_component"]
  context  = "components/jupyterlab-slurm"
  target   = "component"
  contexts = { jupyter-env = "target:jupyter-env" }
  args = {
    JUPYTERLAB_SLURM_VERSION = JUPYTERLAB_SLURM_VERSION
    JUPYTERLAB_SLURM_SHA256  = JUPYTERLAB_SLURM_SHA256
  }
}

target "jupyterlab-slurm-test" {
  inherits = ["jupyterlab-slurm"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Generic scientific workflow engines: Nextflow, nf-test and Snakemake
# (included in scidesktop).
target "workflow-engines" {
  inherits = ["_component"]
  context  = "components/workflow-engines"
  target   = "component"
  contexts = { jupyter-env = "target:jupyter-env" }
  args = {
    TEMURIN_JRE_VERSION      = TEMURIN_JRE_VERSION
    TEMURIN_JRE_SHA256_AMD64 = TEMURIN_JRE_SHA256_AMD64
    TEMURIN_JRE_SHA256_ARM64 = TEMURIN_JRE_SHA256_ARM64
    NEXTFLOW_VERSION = NEXTFLOW_VERSION
    NEXTFLOW_SHA256  = NEXTFLOW_SHA256
    NF_TEST_VERSION  = NF_TEST_VERSION
    NF_TEST_SHA256   = NF_TEST_SHA256
    JACKSON_VERSION             = JACKSON_VERSION
    JACKSON_CORE_SHA256         = JACKSON_CORE_SHA256
    JACKSON_DATABIND_SHA256     = JACKSON_DATABIND_SHA256
    JACKSON_YAML_SHA256         = JACKSON_YAML_SHA256
    JACKSON_ANNOTATIONS_VERSION = JACKSON_ANNOTATIONS_VERSION
    JACKSON_ANNOTATIONS_SHA256  = JACKSON_ANNOTATIONS_SHA256
    BEANUTILS_VERSION           = BEANUTILS_VERSION
    BEANUTILS_SHA256            = BEANUTILS_SHA256
    VIASH_VERSION    = VIASH_VERSION
    VIASH_SHA256     = VIASH_SHA256
  }
}

target "workflow-engines-test" {
  inherits = ["workflow-engines"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# rclone from conda-forge in /opt/rclone, on PATH. Part of the base image.
target "rclone" {
  inherits = ["_component"]
  context  = "components/rclone"
  target   = "component"
}

target "rclone-test" {
  inherits = ["rclone"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# gh from conda-forge in /opt/gh, on PATH. Part of the base image.
target "gh" {
  inherits = ["_component"]
  context  = "components/gh"
  target   = "component"
}

target "gh-test" {
  inherits = ["gh"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# aria2 from conda-forge in /opt/aria2, on PATH. Part of the base image.
target "aria2" {
  inherits = ["_component"]
  context  = "components/aria2"
  target   = "component"
}

target "aria2-test" {
  inherits = ["aria2"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# tcsh from conda-forge in /opt/tcsh, on PATH. Part of the base image.
target "tcsh" {
  inherits = ["_component"]
  context  = "components/tcsh"
  target   = "component"
}

target "tcsh-test" {
  inherits = ["tcsh"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: microscopy Python analysis kernel (numpy, scipy, scikit-image,
# tifffile, imagecodecs, zarr, ome-zarr, bioio, dask, xarray). Copied by microdesktop.
target "microscopy-env" {
  inherits = ["_component"]
  context  = "components/microscopy-env"
  target   = "component"
}

target "microscopy-env-test" {
  inherits = ["microscopy-env"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: general Data Science Python kernel (numpy, scipy, pandas, polars,
# pyarrow, duckdb, jupysql, scikit-learn, statsmodels, xgboost,
# optuna, shap, plotly, altair, sqlalchemy). Copied by datadesktop.
target "datascience-env" {
  inherits = ["_component"]
  context  = "components/datascience-env"
  target   = "component"
}

target "datascience-env-test" {
  inherits = ["datascience-env"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: dermatology Python analysis kernel (numpy, scipy, scikit-image,
# scikit-learn, statsmodels, tifffile, imagecodecs, zarr, ome-zarr, bioio,
# openslide, pydicom, colour-science, trimesh, dask, xarray). Copied by dermdesktop.
target "dermatology-env" {
  inherits = ["_component"]
  context  = "components/dermatology-env"
  target   = "component"
}

target "dermatology-env-test" {
  inherits = ["dermatology-env"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: ecology Python analysis kernel (terndata.ecoplots, terndata.flux,
# geopandas, rasterio, rioxarray, xarray, netcdf4, cartopy, folium, ipyleaflet,
# scikit-learn, statsmodels) and TERN launcher tiles. Copied by ecodesktop.
target "ecology-env" {
  inherits = ["_component"]
  context  = "components/ecology-env"
  target   = "component"
}

target "ecology-env-test" {
  inherits = ["ecology-env"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: preclinical imaging Python analysis kernel (numpy, scipy,
# scikit-image, scikit-learn, statsmodels, tifffile, zarr, pydicom, SimpleITK,
# nibabel, nilearn, ipyniivue, ipympl, brkraw, dask, xarray). Copied by preclinicaldesktop.
target "preclinical-env" {
  inherits = ["_component"]
  context  = "components/preclinical-env"
  target   = "component"
}

target "preclinical-env-test" {
  inherits = ["preclinical-env"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: molecular imaging Python analysis kernel (numpy, scipy,
# scikit-image, scikit-learn, statsmodels, pydicom, highdicom, SimpleITK,
# nibabel, nilearn, ipyniivue). Copied by molecularimagingdesktop.
target "molecular-imaging-env" {
  inherits = ["_component"]
  context  = "components/molecular-imaging-env"
  target   = "component"
}

target "molecular-imaging-env-test" {
  inherits = ["molecular-imaging-env"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: molecular modeling Python kernel (RDKit, OpenMM, MDAnalysis,
# ParmEd, ASE, AutoDock Vina, ProLIF, tblite, ipymolstar).
# Copied by molecularmodelingdesktop.
target "molecular-modeling-env" {
  inherits = ["_component"]
  context  = "components/molecular-modeling-env"
  target   = "component"
}

target "molecular-modeling-env-test" {
  inherits = ["molecular-modeling-env"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: engineering Python kernel (SymPy, python-control, Cantera,
# CoolProp, Gmsh, PyVista, scikit-fem, OpenMDAO) + EESSI Gmsh and VisIt
# launchers.
# Copied by engineeringdesktop.
target "engineering-env" {
  inherits = ["_component"]
  context  = "components/engineering-env"
  target   = "component"
}

target "engineering-env-test" {
  inherits = ["engineering-env"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: astronomy Python kernel (Astropy, Photutils, Specutils,
# Astroquery, SunPy, healpy, python-casacore, ipyaladin).
# Copied by astronomydesktop.
target "astronomy-env" {
  inherits = ["_component"]
  context  = "components/astronomy-env"
  target   = "component"
}

target "astronomy-env-test" {
  inherits = ["astronomy-env"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: curated Viash Hub & OpenPipelines workflow catalog and `viash-catalog`
# CLI for workflow discovery, rootless Apptainer/Slurm Nextflow commands, and
# Viash component scaffolding. Copied by genomicsdesktop.
target "viash-hub" {
  inherits = ["_component"]
  context  = "components/viash-hub"
  target   = "component"
  contexts = {
    workflow-engines = "target:workflow-engines"
    jupyter-env      = "target:jupyter-env"
  }
}

target "viash-hub-test" {
  inherits = ["viash-hub"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: genomics and single-cell Python analysis kernel (anndata, scanpy,
# mudata, biopython, polars, pyarrow, h5py, zarr, dask, xarray, igraph,
# leidenalg, umap-learn, pyyaml, jsonschema, nf-core) + EESSI genomics metadata.
# Copied by genomicsdesktop.
target "genomics-env" {
  inherits = ["_component"]
  context  = "components/genomics-env"
  target   = "component"
}

target "genomics-env-test" {
  inherits = ["genomics-env"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: coding-agent instructions for microdesktop (microscopy Python
# kernel, viewers, sciget/EESSI tools, Linux alternatives, AI governance
# guidance, and workflow provenance). Copied by microdesktop.
target "microscopy-agents" {
  inherits = ["_component"]
  context  = "components/microscopy-agents"
  target   = "component"
  contexts = {
    coding-agents = "target:coding-agents"
    startup       = "target:startup"
  }
}

target "microscopy-agents-test" {
  inherits = ["microscopy-agents"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: coding-agent instructions for genomicsdesktop (Viash Hub,
# OpenPipelines, rootless Apptainer Nextflow profiles, EESSI genomics modules).
# Copied by genomicsdesktop.
target "genomics-agents" {
  inherits = ["_component"]
  context  = "components/genomics-agents"
  target   = "component"
  contexts = {
    coding-agents = "target:coding-agents"
    startup       = "target:startup"
  }
}

target "genomics-agents-test" {
  inherits = ["genomics-agents"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: OMOP / SQL Python analysis kernel (duckdb, duckdb-engine,
# sqlalchemy, jupysql, psycopg, pyomop, sqlglot, pandas, polars, pyarrow,
# statsmodels, scikit-learn, plotly, altair, httpx, requests) + EESSI metadata.
# Copied by omopdesktop.
target "omop-env" {
  inherits = ["_component"]
  context  = "components/omop-env"
  target   = "component"
}

target "omop-env-test" {
  inherits = ["omop-env"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: shared OMOP VRE runtime wiring (OHDSI external service launcher
# tiles, read-only mount validation & Apptainer binding, session-scoped
# USAGI_WORK_DIR, PostgreSQL/WebAPI client validation, omop-env-check).
# Copied by omopdesktop.
target "omop-runtime" {
  inherits = ["_component"]
  context  = "components/omop-runtime"
  target   = "component"
  contexts = {
    startup        = "target:startup"
    apptainer      = "target:apptainer"
    jupyter-env    = "target:jupyter-env"
    launcher-links = "target:launcher-links"
  }
}

target "omop-runtime-test" {
  inherits = ["omop-runtime"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: coding-agent instructions and governance-gated, opt-in MCP/ACP
# scaffolding for Groundworkers and OHDSI Study Agent. Copied by omopdesktop.
target "omop-agents" {
  inherits = ["_component"]
  context  = "components/omop-agents"
  target   = "component"
  contexts = {
    coding-agents = "target:coding-agents"
    startup       = "target:startup"
    jupyter-env   = "target:jupyter-env"
    sciget        = "target:sciget"
    omop-runtime  = "target:omop-runtime"
  }
}

target "omop-agents-test" {
  inherits = ["omop-agents"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: neuroimaging Python analysis kernel (nibabel, nipype, niwrap,
# pydra, nipoppy, ipyniivue, datalad, xnat, nf-core). Copied by neurodesktop.
target "neuroimaging-env" {
  inherits = ["_component"]
  context  = "components/neuroimaging-env"
  target   = "component"
  contexts = {
    jupyter-env = "target:jupyter-env"
  }
}

target "neuroimaging-env-test" {
  inherits = ["neuroimaging-env"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: Neurodesk neuroimaging compatibility layer (FreeSurfer env
# defaults, nf-neuro modules, local container module discovery). Copied by
# neurodesktop.
target "neurodesk-compat" {
  inherits = ["_component"]
  context  = "components/neurodesk-compat"
  target   = "component"
  contexts = {
    nf-neuro-src = NF_NEURO_MODULES_SRC
  }
  args = {
    NF_NEURO_MODULES_COMMIT = NF_NEURO_MODULES_COMMIT
  }
}

target "neurodesk-compat-test" {
  inherits = ["neurodesk-compat"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: Berkeley Advanced Reconstruction Toolbox (BART) CLI + bundled
# runtime shared libraries + Python bindings. Copied by mrseqdesktop.
target "bart" {
  inherits = ["_component"]
  context  = "components/bart"
  target   = "component"
  args = {
    BART_VERSION = BART_VERSION
    BART_SHA256  = BART_SHA256
  }
}

target "bart-test" {
  inherits = ["bart"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: Julia 1.14 + precompiled KomaMRI/IJulia kernel and KomaUI
# jupyter-server-proxy tile. Copied by mrseqdesktop.
target "julia" {
  inherits = ["_component"]
  context  = "components/julia"
  target   = "component"
  args = {
    JULIA_VERSION      = JULIA_VERSION
    JULIA_SHA256_AMD64 = JULIA_SHA256_AMD64
    JULIA_SHA256_ARM64 = JULIA_SHA256_ARM64
  }
}

target "julia-test" {
  inherits = ["julia"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: MR Sequence Development Python 3.12 kernel (PyPulseq, MRzeroCore,
# PyTorch CPU, SigPy, FINUFFT, MRI-NUFFT, BART/ESPIRiT Python bindings, DIPY,
# SimpleITK, NiBabel, pydicom, ISMRMRD, VoxelMorph, Neurite, MERLIN, ED_MRI,
# TADRED, JAX, ipyniivue, ipympl, git-lfs). Copied by mrseqdesktop.
target "mrseq-env" {
  inherits = ["_component"]
  context  = "components/mrseq-env"
  target   = "component"
  contexts = {
    ed-mri-src          = EDMRI_SRC
    tadred-src          = TADRED_SRC
    mritogetherthon-src = MRTOGETHERTHON_SRC
    bart                = "target:bart"
  }
  args = {
    EDMRI_COMMIT   = EDMRI_COMMIT
    TADRED_COMMIT  = TADRED_COMMIT
    ESPIRIT_COMMIT = ESPIRIT_COMMIT
    ESPIRIT_SHA256 = ESPIRIT_SHA256
  }
}

target "mrseq-env-test" {
  inherits = ["mrseq-env"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# Optional: shared OpenMetadata JupyterLab launcher tile drop-in
# (SCIDESKTOP_OPENMETADATA_URL). Copied by datadesktop and microdesktop.
target "openmetadata-link" {
  inherits = ["_component"]
  context  = "components/openmetadata-link"
  target   = "component"
  contexts = {
    jupyter-env    = "target:jupyter-env"
    launcher-links = "target:launcher-links"
  }
}

target "openmetadata-link-test" {
  inherits = ["openmetadata-link"]
  target   = "test"
  output   = ["type=cacheonly"]
}

# --- Images -----------------------------------------------------------------

# The base: the components assembled on the OS layer.
target "scidesktop" {
  inherits = ["_common"]
  context  = "images/scidesktop"
  contexts = {
    os                       = "target:os-ubuntu"
    startup                  = "target:startup"
    jupyter-env              = "target:jupyter-env"
    selkies                  = "target:selkies"
    voxl                     = "target:voxl"
    apptainer                = "target:apptainer"
    lmod                     = "target:lmod"
    sciget                   = "target:sciget"
    slurm                    = "target:slurm"
    virtualgl                = "target:virtualgl"
    datalad                  = "target:datalad"
    sciget-jobs              = "target:sciget-jobs"
    code-server              = "target:code-server"
    vscode-core              = "target:vscode-core"
    vscode-coding-agents     = "target:vscode-coding-agents"
    scigethelpers-cli        = "target:scigethelpers-cli"
    jupyterlab-scigethelpers = "target:jupyterlab-scigethelpers"
    jupyterlab-myst          = "target:jupyterlab-myst"
    jupyterlab-slurm         = "target:jupyterlab-slurm"
    launcher-links           = "target:launcher-links"
    workflow-engines         = "target:workflow-engines"
    lightcone                = "target:lightcone"
    astra-viewer             = "target:astra-viewer"
    sciget-all               = "target:sciget-all"
    neurodesk-cvmfs          = "target:neurodesk-cvmfs"
    eessi-cvmfs              = "target:eessi-cvmfs"
    neurocontainer-icons     = "target:neurocontainer-icons"
    coding-agents            = "target:coding-agents"
    acp-adapters             = "target:acp-adapters"
    antigravity-acp          = "target:antigravity-acp"
    notebook-intelligence    = "target:notebook-intelligence"
    t3-code                  = "target:t3-code"
    t3-connect               = "target:t3-connect"
    rclone                   = "target:rclone"
    gh                       = "target:gh"
    aria2                    = "target:aria2"
    tcsh                     = "target:tcsh"
  }
  args = {
    SCIDESKTOP_VERSION = SCIDESKTOP_VERSION
  }
  tags   = [IMAGE]
  output = ["type=docker"]
}

# Domain images build FROM the base by name. The named context hands them the
# scidesktop target built here, so no registry is involved (docs/images.md).
# They may also copy components the base leaves out (docs/images.md).
target "microdesktop" {
  inherits = ["_common"]
  context  = "images/microdesktop"
  contexts = {
    scidesktop-base         = "target:scidesktop"
    sciget-microscopy       = "target:sciget-microscopy"
    jupyterlab-neuroglancer = "target:jupyterlab-neuroglancer"
    jupyterlab-niivue       = "target:jupyterlab-niivue"
    jupyterlab-h5web        = "target:jupyterlab-h5web"
    openmetadata-link       = "target:openmetadata-link"
    microscopy-env          = "target:microscopy-env"
    microscopy-agents       = "target:microscopy-agents"
    clowder                 = "target:clowder"
    jupyterlab-clowder      = "target:jupyterlab-clowder"
  }
  tags   = [MICRODESKTOP_IMAGE]
  output = ["type=docker"]
}

target "datadesktop" {
  inherits = ["_common"]
  context  = "images/datadesktop"
  contexts = {
    scidesktop-base           = "target:scidesktop"
    sciget-datascience        = "target:sciget-datascience"
    openmetadata-link         = "target:openmetadata-link"
    datascience-env           = "target:datascience-env"
    jupyterlab-tabular-viewer = "target:jupyterlab-tabular-viewer"
    ai-ready                  = "target:ai-ready"
  }
  tags   = [DATADESKTOP_IMAGE]
  output = ["type=docker"]
}

target "dermdesktop" {
  inherits = ["_common"]
  context  = "images/dermdesktop"
  contexts = {
    scidesktop-base         = "target:scidesktop"
    sciget-dermatology      = "target:sciget-dermatology"
    jupyterlab-neuroglancer = "target:jupyterlab-neuroglancer"
    jupyterlab-niivue       = "target:jupyterlab-niivue"
    dermatology-env         = "target:dermatology-env"
  }
  tags   = [DERMDESKTOP_IMAGE]
  output = ["type=docker"]
}

target "ecodesktop" {
  inherits = ["_common"]
  context  = "images/ecodesktop"
  contexts = {
    scidesktop-base    = "target:scidesktop"
    sciget-ecology     = "target:sciget-ecology"
    jupyterlab-geojson = "target:jupyterlab-geojson"
    jupyterlab-h5web   = "target:jupyterlab-h5web"
    ecology-env        = "target:ecology-env"
  }
  tags   = [ECODESKTOP_IMAGE]
  output = ["type=docker"]
}

target "preclinicaldesktop" {
  inherits = ["_common"]
  context  = "images/preclinicaldesktop"
  contexts = {
    scidesktop-base    = "target:scidesktop"
    sciget-preclinical = "target:sciget-preclinical"
    vscode-niivue      = "target:vscode-niivue"
    jupyterlab-niivue  = "target:jupyterlab-niivue"
    preclinical-env    = "target:preclinical-env"
  }
  tags   = [PRECLINICALDESKTOP_IMAGE]
  output = ["type=docker"]
}

target "molecularimagingdesktop" {
  inherits = ["_common"]
  context  = "images/molecularimagingdesktop"
  contexts = {
    scidesktop-base          = "target:scidesktop"
    sciget-molecular-imaging = "target:sciget-molecular-imaging"
    vscode-niivue            = "target:vscode-niivue"
    jupyterlab-niivue        = "target:jupyterlab-niivue"
    molecular-imaging-env    = "target:molecular-imaging-env"
  }
  tags   = [MOLECULARIMAGINGDESKTOP_IMAGE]
  output = ["type=docker"]
}

target "genomicsdesktop" {
  inherits = ["_common"]
  context  = "images/genomicsdesktop"
  contexts = {
    scidesktop-base = "target:scidesktop"
    sciget-genomics = "target:sciget-genomics"
    viash-hub       = "target:viash-hub"
    jupyterlab-h5web = "target:jupyterlab-h5web"
    genomics-env    = "target:genomics-env"
    genomics-agents = "target:genomics-agents"
  }
  tags   = [GENOMICSDESKTOP_IMAGE]
  output = ["type=docker"]
}

target "omopdesktop" {
  inherits = ["_common"]
  context  = "images/omopdesktop"
  contexts = {
    scidesktop-base           = "target:scidesktop"
    sciget-omop               = "target:sciget-omop"
    omop-env                  = "target:omop-env"
    jupyterlab-tabular-viewer = "target:jupyterlab-tabular-viewer"
    omop-runtime              = "target:omop-runtime"
    omop-agents               = "target:omop-agents"
  }
  tags   = [OMOPDESKTOP_IMAGE]
  output = ["type=docker"]
}

# scidesktop for neuroimaging: what neurodesk/neurodesktop gives its users,
# from components (docs/neurodesktop.md).
target "neurodesktop" {
  inherits = ["_common"]
  context  = "images/neurodesktop"
  contexts = {
    scidesktop-base       = "target:scidesktop"
    sciget-neuroimaging   = "target:sciget-neuroimaging"
    vscode-niivue         = "target:vscode-niivue"
    jupyterlab-niivue     = "target:jupyterlab-niivue"
    jupyterlab-freebrowse = "target:jupyterlab-freebrowse"
    neurodesk-agents      = "target:neurodesk-agents"
    neuroimaging-env      = "target:neuroimaging-env"
    neurodesk-compat      = "target:neurodesk-compat"
  }
  tags   = [NEURODESKTOP_IMAGE]
  output = ["type=docker"]
}

# scidesktop for MR sequence development: Pulseq, MRzero, KomaMRI (Julia),
# BART, SigPy, FINUFFT, DIPY, ED_MRI/TADRED and the NiiVue and SeqEyes viewers.
target "mrseqdesktop" {
  inherits = ["_common"]
  context  = "images/mrseqdesktop"
  contexts = {
    scidesktop-base    = "target:scidesktop"
    vscode-niivue      = "target:vscode-niivue"
    jupyterlab-niivue  = "target:jupyterlab-niivue"
    jupyterlab-seqeyes = "target:jupyterlab-seqeyes"
    jupyterlab-h5web   = "target:jupyterlab-h5web"
    bart               = "target:bart"
    julia              = "target:julia"
    mrseq-env          = "target:mrseq-env"
  }
  tags   = [MRSEQDESKTOP_IMAGE]
  output = ["type=docker"]
}

target "molecularmodelingdesktop" {
  inherits = ["_common"]
  context  = "images/molecularmodelingdesktop"
  contexts = {
    scidesktop-base           = "target:scidesktop"
    sciget-molecular-modeling = "target:sciget-molecular-modeling"
    molecular-modeling-env    = "target:molecular-modeling-env"
  }
  tags   = [MOLECULARMODELINGDESKTOP_IMAGE]
  output = ["type=docker"]
}

target "engineeringdesktop" {
  inherits = ["_common"]
  context  = "images/engineeringdesktop"
  contexts = {
    scidesktop-base    = "target:scidesktop"
    sciget-engineering = "target:sciget-engineering"
    engineering-env    = "target:engineering-env"
  }
  tags   = [ENGINEERINGDESKTOP_IMAGE]
  output = ["type=docker"]
}

target "astronomydesktop" {
  inherits = ["_common"]
  context  = "images/astronomydesktop"
  contexts = {
    scidesktop-base  = "target:scidesktop"
    sciget-astronomy = "target:sciget-astronomy"
    astronomy-env    = "target:astronomy-env"
  }
  tags   = [ASTRONOMYDESKTOP_IMAGE]
  output = ["type=docker"]
}
