"""The genomics-env component, in a session with EESSI mounted.

The genomics kernel: Biopython FASTA parsing, AnnData (.h5ad) and MuData
(.h5mu) roundtrips, Scanpy QC/PCA/Leiden clustering, Polars/PyArrow, and
YAML/JSON-schema Viash config inspection. The default python3 kernel stays on
/opt/conda; the domain's EESSI launcher tiles (app-eessi-r-bioconductor, and
the merged app-eessi-fastqc) register; eessi-catalog merges, hides and keeps
the domain notes as its fixtures expect.
"""
import pytest
from harness.envs import run_kernels, servers_info, terminal_launchers_without_disable_server

# Runs as the notebook user; every cache and apps folder is under one temporary
# folder, removed on exit.
CATALOG_FIXTURES = r"""
set -euo pipefail
trap 'echo "failed at line ${LINENO}: ${BASH_COMMAND}" >&2' ERR
fx="$(mktemp -d)"
trap 'rm -rf "${fx}"' EXIT
# Cold-cache fallback shows bundled FastQC launcher and domain genomics notes.
mkdir "${fx}/cold"
cold_out="$(EESSI_CACHE_DIR="${fx}/cold" eessi-catalog list)"
grep -q "FastQC (EESSI)" <<<"${cold_out}"
grep -q "SAMtools" <<<"${cold_out}"

# Synced fixture test: live entry wins collision, absent bundled FastQC is
# merged, explicitly hidden fastqc (show_in_menu=false) stays hidden, and
# domain genomics notes remain visible.
cat > "${fx}/live.eessi.json" <<'JSON'
{
  "schemaVersion": 1,
  "backend": "eessi",
  "explicitSelectionRequired": true,
  "cvmfsRepo": "software.eessi.io",
  "stacks": ["2025.06"],
  "tools": {
    "r-bundle-bioconductor": {
      "package": "R-bundle-Bioconductor",
      "categories": ["biology"],
      "apps": {
        "R + Bioconductor Live (EESSI/2025.06)": {
          "backend": "eessi",
          "stack": "2025.06",
          "module": "R-bundle-Bioconductor/3.22-foss-2025b-R-4.5.2",
          "exec": ["R"],
          "gui": false,
          "terminal": true,
          "show_in_menu": true
        }
      }
    }
  }
}
JSON
EESSI_CACHE_DIR="${fx}/cache" EESSI_CATALOG_FILES="${fx}/live.eessi.json" eessi-catalog sync
sync_out="$(EESSI_CACHE_DIR="${fx}/cache" EESSI_CATALOG_FILES="${fx}/live.eessi.json" eessi-catalog list)"
grep -q "R + Bioconductor Live (EESSI/2025\.06)" <<<"${sync_out}"
grep -q "FastQC (EESSI)" <<<"${sync_out}"
grep -q "SAMtools" <<<"${sync_out}"
sdir="$(EESSI_CACHE_DIR="${fx}/cache" EESSI_CATALOG_FILES="${fx}/live.eessi.json" EESSI_SESSION_APPS_ROOT="${fx}/sapps" eessi-catalog session-apps-dir)"
grep -q "^Name=R + Bioconductor Live (EESSI/2025\.06)$" "${sdir}/eessi-r-bioconductor.desktop"
test -f "${sdir}/eessi-fastqc.desktop"

cat > "${fx}/hide-fastqc.eessi.json" <<'JSON'
{
  "schemaVersion": 1,
  "backend": "eessi",
  "explicitSelectionRequired": true,
  "cvmfsRepo": "software.eessi.io",
  "stacks": ["2025.06"],
  "tools": {
    "fastqc": {
      "package": "FastQC",
      "categories": ["biology"],
      "apps": {
        "FastQC Hidden (EESSI/2025.06)": {
          "backend": "eessi",
          "stack": "2025.06",
          "module": "FastQC/0.12.1-Java-11",
          "exec": ["fastqc"],
          "gui": true,
          "show_in_menu": false
        }
      }
    },
    "r-bundle-bioconductor": {
      "package": "R-bundle-Bioconductor",
      "categories": ["biology"],
      "apps": {
        "R + Bioconductor Hidden (EESSI/2025.06)": {
          "backend": "eessi",
          "stack": "2025.06",
          "module": "R-bundle-Bioconductor/3.22-foss-2025b-R-4.5.2",
          "exec": ["R"],
          "gui": false,
          "terminal": true,
          "show_in_menu": false
        }
      }
    }
  }
}
JSON
EESSI_CACHE_DIR="${fx}/cache" EESSI_CATALOG_FILES="${fx}/hide-fastqc.eessi.json" eessi-catalog sync
hdir="$(EESSI_CACHE_DIR="${fx}/cache" EESSI_CATALOG_FILES="${fx}/hide-fastqc.eessi.json" EESSI_SESSION_APPS_ROOT="${fx}/happs" eessi-catalog session-apps-dir)"
[ ! -e "${hdir}/eessi-fastqc.desktop" ]
[ ! -e "${hdir}/eessi-r-bioconductor.desktop" ]
hlist="$(EESSI_CACHE_DIR="${fx}/cache" EESSI_CATALOG_FILES="${fx}/hide-fastqc.eessi.json" eessi-catalog list)"
if grep -q "FastQC (EESSI)" <<<"${hlist}"; then echo "hidden FastQC (EESSI) still listed" >&2; exit 1; fi
if grep -q "R + Bioconductor (EESSI)" <<<"${hlist}"; then echo "hidden R + Bioconductor (EESSI) still listed" >&2; exit 1; fi
"""

KERNEL_CODE = """
import io, os, pathlib, site, sys, tempfile
import numpy as np
import scipy, pandas, polars, pyarrow, h5py, zarr, dask, xarray, numba
import sklearn, statsmodels, matplotlib, seaborn, plotly
import Bio, anndata as ad, scanpy as sc, mudata as md, igraph, leidenalg, umap
import yaml, jsonschema, nf_core, watermark
from Bio import SeqIO

assert sys.executable.startswith("/opt/genomics-env/"), sys.executable
assert site.ENABLE_USER_SITE is False, f"expected user site disabled, got {site.ENABLE_USER_SITE}"
assert os.environ.get("SCIDESKTOP_NEXTFLOW_CONFIG") == "/etc/scidesktop/nextflow/scidesktop.config"
work = pathlib.Path(tempfile.mkdtemp())

# 1. Biopython FASTA parsing and reverse complement
fasta = io.StringIO(">gene1\\nATGGCCATTGTAATGGGCCGCTGAAAGGGTGCCCGATAG\\n")
rec = next(SeqIO.parse(fasta, "fasta"))
assert rec.id == "gene1" and len(rec.seq) == 39
assert str(rec.seq.translate(to_stop=True)) == "MAIVMGR"

# 2. Synthetic single-cell AnnData + MuData (.h5ad / .h5mu) roundtrip & Scanpy PCA/Leiden
rng = np.random.default_rng(42)
counts = rng.poisson(lam=4.0, size=(40, 20)).astype(np.float32)
adata = ad.AnnData(X=counts)
adata.obs_names = [f"cell_{i}" for i in range(40)]
adata.var_names = [f"gene_{j}" for j in range(20)]
sc.pp.normalize_total(adata, target_sum=1e4)
sc.pp.log1p(adata)
sc.pp.pca(adata, n_comps=5)
sc.pp.neighbors(adata, n_neighbors=8, n_pcs=5)
sc.tl.leiden(adata, flavor="igraph", n_iterations=2, directed=False)
h5ad_path = work / "cells.h5ad"
adata.write_h5ad(h5ad_path)
reloaded_ad = ad.read_h5ad(h5ad_path)
assert reloaded_ad.shape == (40, 20) and "leiden" in reloaded_ad.obs

mdata = md.MuData({"rna": reloaded_ad})
h5mu_path = work / "multi.h5mu"
mdata.write_h5mu(h5mu_path)
reloaded_md = md.read_h5mu(h5mu_path)
assert "rna" in reloaded_md.mod and reloaded_md.mod["rna"].shape == (40, 20)

# 3. YAML + JSON Schema validation (Viash config / nextflow_schema inspection)
cfg = yaml.safe_load("name: demo\\narguments:\\n  - name: --input\\n    type: file\\n")
jsonschema.validate(cfg, {"type": "object", "required": ["name", "arguments"]})

print("GENOMICS_OK", reloaded_ad.shape, sc.__version__, md.__version__, Bio.__version__)
"""


@pytest.mark.ports("genomics-env-smoke.sh", "genomics kernel, Biopython/AnnData/MuData/Scanpy/nf-core checks passed")
def test_genomics_kernel(eessi_session):
    out, base = run_kernels(eessi_session, ("genomics", KERNEL_CODE), ("python3", "import sys; print(sys.executable)"))
    assert "GENOMICS_OK" in out, out
    assert base.startswith("/opt/conda/"), base


@pytest.mark.ports("genomics-env-smoke.sh", "JupyterLab launcher registers app-eessi-r-bioconductor when EESSI is mounted")
def test_eessi_launcher_registers(eessi_session):
    assert '"app-eessi-r-bioconductor"' in servers_info(eessi_session)


@pytest.mark.ports("genomics-env-smoke.sh", "JupyterLab launcher keeps merged domain app-eessi-fastqc even after live EESSI sync")
def test_eessi_launcher_keeps_merged_fastqc(eessi_session):
    assert '"app-eessi-fastqc"' in servers_info(eessi_session)


@pytest.mark.ports("genomics-env-smoke.sh", "eessi-catalog fixture tests pass (live collision, FastQC merge, "
                   "show_in_menu=false hide, cold-cache & synced notes)")
def test_eessi_catalog_fixtures(eessi_session):
    """Cold-cache fallback, a live entry winning a collision, the bundled
    FastQC merged in, show_in_menu=false hiding, and the domain notes kept."""
    run = eessi_session.sh(CATALOG_FIXTURES)
    assert run.returncode == 0, (run.stdout + run.stderr)[-2000:]


@pytest.mark.ports("genomics-env-smoke.sh", "all xfce4-terminal EESSI desktop launchers pass --disable-server")
def test_eessi_terminal_launchers_disable_server(eessi_session):
    assert terminal_launchers_without_disable_server(eessi_session) == ""
