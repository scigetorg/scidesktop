"""The engineering-env component, in a session with EESSI mounted.

A Gmsh mesh solved
with scikit-fem and rendered off-screen by PyVista, a control step response,
Cantera and CoolProp properties, and an OpenMDAO optimization.
The default python3 kernel stays on /opt/conda.
"""
from harness.envs import eessi_applications, run_kernels

KERNEL_CODE = """
import pathlib, site, sys, tempfile
import numpy as np

assert sys.executable.startswith("/opt/engineering-env/"), sys.executable
assert site.ENABLE_USER_SITE is False, site.ENABLE_USER_SITE
work = pathlib.Path(tempfile.mkdtemp())

import gmsh, meshio, skfem
from skfem.models.poisson import laplace, unit_load
gmsh.initialize(interruptible=False)
gmsh.option.setNumber("General.Terminal", 0)
gmsh.model.occ.addRectangle(0, 0, 0, 1, 1)
gmsh.model.occ.synchronize()
gmsh.option.setNumber("Mesh.MeshSizeMax", 0.05)
gmsh.model.mesh.generate(2)
gmsh.write(str(work / "square.msh"))
gmsh.finalize()
tri = meshio.read(work / "square.msh")
mesh = skfem.MeshTri(tri.points[:, :2].T, tri.cells_dict["triangle"].T)
basis = skfem.Basis(mesh, skfem.ElementTriP1())
u = skfem.solve(*skfem.condense(laplace.assemble(basis), unit_load.assemble(basis), D=mesh.boundary_nodes()))
assert abs(u.max() - 0.0737) < 2e-3, u.max()

import pyvista as pv
plot = pv.Plotter(off_screen=True, window_size=(200, 200))
grid = pv.from_meshio(tri)
plot.add_mesh(grid, color="red")
img = plot.screenshot(return_img=True)
red, green, blue = img[..., :3].astype(float).transpose(2, 0, 1)
assert ((red > green + 30) & (red > blue + 30)).sum() > 100, "red mesh missing from render"

import control
t = np.linspace(0, 10, 200)
_, y = control.step_response(control.tf([1], [1, 1]), T=t)
np.testing.assert_allclose(y, 1 - np.exp(-t), atol=1e-10)

import cantera as ct, CoolProp.CoolProp as CP
gas = ct.Solution("gri30.yaml")
gas.TPX = 300, ct.one_atm, "CH4:1, O2:2, N2:7.52"
gas.equilibrate("HP")
assert 2200 < gas.T < 2250, gas.T
assert abs(CP.PropsSI("T", "P", 101325, "Q", 0, "Water") - 373.12) < 0.1

import openmdao.api as om
prob = om.Problem(reports=False)
prob.model.add_subsystem("f", om.ExecComp("y = (x - 3)**2"), promotes=["*"])
prob.driver = om.ScipyOptimizeDriver(optimizer="SLSQP", disp=False)
prob.model.add_design_var("x")
prob.model.add_objective("y")
prob.setup()
prob.run_driver()
assert abs(prob.get_val("x")[0] - 3) < 1e-3

import sympy, pint, trimesh, simpy, fluids
assert pint.UnitRegistry()("1 bar").to("Pa").magnitude == 100000
print("ENGINEERING_OK")
"""


def test_engineering_kernel(eessi_session):
    out, base = run_kernels(eessi_session, ("engineering", KERNEL_CODE), ("python3", "import sys; print(sys.executable)"))
    assert "ENGINEERING_OK" in out, out
    assert base.startswith("/opt/conda/"), base


def test_eessi_notes_listed(eessi_session):
    listed = eessi_session.exec("bash", "-lc", "eessi-catalog list")
    assert "[engineering (EESSI/" in listed.stdout, (listed.stdout + listed.stderr)[-2000:]


def test_eessi_launchers_register(eessi_session):
    names = eessi_applications(eessi_session)
    assert {"Gmsh", "VisIt"} <= names, names
