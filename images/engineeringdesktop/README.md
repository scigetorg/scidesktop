# engineeringdesktop

`scidesktop` for engineering simulation and design. It adds a locked Python
3.13 Jupyter kernel (`/opt/engineering-env`) with `sympy`, `pint`, `control`,
`cantera`, `CoolProp`, `fluids`, `gmsh`, `meshio`, `pyvista`, `trimesh`,
`scikit-fem`, `openmdao`, `simpy`, `networkx` and `h5py`.

**Applications** gains Gmsh and VisIt beside the base's ParaView and Octave, all
from EESSI. OpenFOAM and FEniCS-DOLFINx are EESSI modules
(`module load EESSI/2025.06`).

| Component | What it adds |
| --- | --- |
| `sciget-engineering` | the `engineering` catalog (EESSI tools, no containers yet) and the `datascience` catalog |
| `engineering-env` | the locked Python 3.13 kernel and the EESSI entries |

```sh
docker buildx bake engineeringdesktop
./test/image-smoke.sh engineeringdesktop
```
