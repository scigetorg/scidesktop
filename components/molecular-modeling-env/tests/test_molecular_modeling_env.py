"""The molecular-modeling-env component, in a session with EESSI mounted.

An RDKit
conformer, an OpenMM minimization, MDAnalysis reading its
coordinates, a Vina docking score, a tblite energy and a Mol* widget.
The default python3 kernel stays on /opt/conda.
"""
from harness.envs import WIDGET_CHECK, run_kernels

KERNEL_CODE = WIDGET_CHECK + """
import pathlib, site, sys, tempfile
import numpy as np

assert sys.executable.startswith("/opt/molecular-modeling-env/"), sys.executable
assert site.ENABLE_USER_SITE is False, site.ENABLE_USER_SITE
work = pathlib.Path(tempfile.mkdtemp())

from rdkit import Chem
from rdkit.Chem import AllChem
mol = Chem.AddHs(Chem.MolFromSmiles("CCO"))
assert AllChem.EmbedMolecule(mol, randomSeed=7) == 0
assert AllChem.MMFFOptimizeMolecule(mol) == 0
pdb = work / "ethanol.pdb"
Chem.MolToPDBFile(mol, str(pdb))

import MDAnalysis as mda, parmed
from openbabel import pybel
# PDB stores coordinates to three decimal places in angstroms.
positions = mol.GetConformer().GetPositions()
assert positions.shape == (9, 3)
# Pybel atoms borrow their coordinate storage from the parent molecule.
pybel_mol = next(pybel.readfile("pdb", str(pdb)))
for reader, coordinates in (
    ("MDAnalysis", mda.Universe(str(pdb)).atoms.positions),
    ("ParmEd", parmed.load_file(str(pdb)).coordinates),
    ("Pybel", [atom.coords for atom in pybel_mol.atoms]),
):
    np.testing.assert_allclose(coordinates, positions, atol=0.00051, rtol=0, err_msg=reader)

import openmm as mm
from openmm import unit
system = mm.System()
for _ in range(2):
    system.addParticle(39.9)
bond = mm.HarmonicBondForce()
bond.addBond(0, 1, 0.3, 1000.0)
system.addForce(bond)
ctx = mm.Context(system, mm.VerletIntegrator(0.001), mm.Platform.getPlatformByName("CPU"))
ctx.setPositions([[0, 0, 0], [0.5, 0, 0]])
mm.LocalEnergyMinimizer.minimize(ctx)
pos = ctx.getState(getPositions=True).getPositions(asNumpy=True).value_in_unit(unit.nanometer)
assert abs(np.linalg.norm(pos[1] - pos[0]) - 0.3) < 1e-2, pos

from meeko import MoleculePreparation, PDBQTWriterLegacy
from vina import Vina
pdbqt, ok, err = PDBQTWriterLegacy.write_string(MoleculePreparation().prepare(mol)[0])
assert ok, err
receptor = work / "receptor.pdbqt"
receptor.write_text("ATOM      1  C   LIG A   1       5.000   0.000   0.000  1.00  0.00     0.000 C \\n")
v = Vina(sf_name="vina", cpu=1, verbosity=0)
v.set_receptor(str(receptor))
v.set_ligand_from_string(pdbqt)
v.compute_vina_maps(center=[0, 0, 0], box_size=[20, 20, 20])
assert np.isfinite(v.score()[0])

from ase.build import molecule
from tblite.ase import TBLite
water = molecule("H2O")
water.calc = TBLite(method="GFN2-xTB", verbosity=0)
assert -145 < water.get_potential_energy() < -130, water.get_potential_energy()

import prolif, ipymolstar, molviewspec
scene = molviewspec.create_builder()
scene.download(url="ethanol.pdb").parse(format="pdb").model_structure().component().representation()
state = scene.get_state().dumps()
viewer = ipymolstar.MolViewSpec(msvj_data=state)
assert viewer.msvj_data == state
check_widget(viewer)
print("MOLMOD_OK")
"""


def test_molecular_modeling_kernel(eessi_session):
    out, base = run_kernels(eessi_session, ("molecular-modeling", KERNEL_CODE), ("python3", "import sys; print(sys.executable)"))
    assert "MOLMOD_OK" in out, out
    assert base.startswith("/opt/conda/"), base


def test_eessi_notes_listed(eessi_session):
    listed = eessi_session.exec("bash", "-lc", "eessi-catalog list")
    assert "[molecular-modeling (EESSI/" in listed.stdout, (listed.stdout + listed.stderr)[-2000:]
