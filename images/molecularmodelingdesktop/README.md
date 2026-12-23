# molecularmodelingdesktop

`scidesktop` for molecular modeling and simulation. It adds a locked Python
3.13 Jupyter kernel (`/opt/molecular-modeling-env`) with `rdkit`, `openmm`,
`pdbfixer`, `mdanalysis`, `parmed`, `ase`, `biopython`, `openbabel`, `vina`,
`meeko`, `prolif`, `packmol`, `tblite` and `ipymolstar`.

GROMACS, LAMMPS, AmberTools, ESPResSo, PLUMED, QuantumESPRESSO, Siesta and xtb
come from EESSI (`module load EESSI/2025.06`). Not to be confused with
[molecularimagingdesktop](../molecularimagingdesktop), which is for molecular **imaging**.

In notebooks, `ipymolstar`'s `MolViewSpec` widget works offline; its
`PDBeMolstar` widget loads a plugin from `cdn.jsdelivr.net`. OpenMM uses an
NVIDIA GPU when the container has one, and the CPU otherwise.

| Component | What it adds |
| --- | --- |
| `sciget-molecular-modeling` | the `molecular-modeling` catalog (EESSI tools, no containers yet) and the `datascience` catalog |
| `molecular-modeling-env` | the locked Python 3.13 kernel and the EESSI entries |

```sh
docker buildx bake molecularmodelingdesktop
./test/image-smoke.sh molecularmodelingdesktop
```
