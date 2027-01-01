"""The ecology-env component, in a session with EESSI mounted.

The ecology kernel: a vector and raster roundtrip, zonal statistics, a NetCDF
time series, a regression, a cartopy map, web maps, and TERN's two clients
loaded without a query (the label download that importing ecoplots starts goes
to a closed port, so their servers are not contacted). The map widget's
JupyterLab extension is offered by the server, the default python3 kernel stays
on /opt/conda, and the launcher has TERN's links.
"""
import json

from harness.envs import WIDGET_CHECK, eessi_applications, run_kernels
from harness.probes import http

KERNEL_CODE = WIDGET_CHECK + """
import os, pathlib, site, sys, tempfile
os.environ["TERNDATA_ECOPLOTS_API_BASE_URL"] = "http://127.0.0.1:9"
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import cartopy.crs as ccrs, folium, geopandas as gpd, ipyleaflet, numpy as np, pandas as pd
import rasterio, rioxarray, statsmodels.api as sm, xarray as xr
from rasterio.transform import from_origin
from shapely.geometry import Point, box
from sklearn.ensemble import RandomForestRegressor
import terndata.flux
from terndata.ecoplots import EcoPlots

assert sys.executable.startswith("/opt/ecology-env/"), sys.executable
assert site.ENABLE_USER_SITE is False, f"expected user site disabled, got {site.ENABLE_USER_SITE}"
work = pathlib.Path(tempfile.mkdtemp())

# 1. Plots in a GeoPackage, reprojected from GDA2020 to Australian Albers
plots = gpd.GeoDataFrame({"site": ["A", "B"]}, geometry=[Point(150.5, -30.5), Point(151.5, -31.5)], crs="EPSG:7844")
plots.to_file(work / "plots.gpkg")
albers = gpd.read_file(work / "plots.gpkg").to_crs("EPSG:9473")
km = albers.geometry.iloc[0].distance(albers.geometry.iloc[1]) / 1000
assert 140 < km < 152, km

# 2. A GeoTIFF of canopy height, clipped to a region and sampled at the plots
grid = np.arange(16, dtype="float32").reshape(4, 4)
with rasterio.open(work / "height.tif", "w", driver="GTiff", height=4, width=4, count=1, dtype="float32",
                   crs="EPSG:7844", transform=from_origin(150, -30, 0.5, 0.5)) as dst:
    dst.write(grid, 1)
height = rioxarray.open_rasterio(work / "height.tif").squeeze()
clipped = height.rio.clip([box(150, -31, 151, -30)])
np.testing.assert_array_equal(clipped.values, [[0, 1], [4, 5]])
with rasterio.open(work / "height.tif") as src:
    sampled = [float(v[0]) for v in src.sample([(150.25, -30.25), (151.75, -31.75)])]
assert sampled == [0.0, 15.0], sampled

# 3. A flux-like NetCDF time series, resampled to days
time = pd.date_range("2024-01-01", periods=96, freq="30min")
xr.Dataset({"Fco2": ("time", np.arange(96.0))}, {"time": time}).to_netcdf(work / "flux.nc", engine="netcdf4")
with xr.open_dataset(work / "flux.nc") as ds:
    daily = ds.Fco2.resample(time="1D").sum()
    np.testing.assert_array_equal(daily.time.values, time[[0, 48]].values)
    np.testing.assert_array_equal(daily.values, [sum(range(48)), sum(range(48, 96))])

# 4. Statistics
x = np.arange(20.0)
np.testing.assert_allclose(sm.OLS(2 * x + 1, sm.add_constant(x)).fit().params, [1, 2])
forest = RandomForestRegressor(n_estimators=5, random_state=0).fit(x[:, None], x)
assert forest.score(x[:, None], x) > 0.9

# 5. Static and web maps
ax = plt.figure().add_subplot(projection=ccrs.PlateCarree())
plots.plot(ax=ax, color="red")
ax.gridlines()
plt.savefig(work / "map.png")
pixels = plt.imread(work / "map.png")[..., :3]
assert (pixels == [1, 0, 0]).all(axis=-1).sum() > 20, "no plots on the map"
assert "leaflet" in plots.explore().get_root().render()
leaflet = ipyleaflet.Map(center=(-30, 150))
layer = ipyleaflet.GeoData(geo_dataframe=plots)
leaflet.add(layer)
assert layer in leaflet.layers
features = layer.data["features"]
assert [(f["properties"]["site"], list(f["geometry"]["coordinates"])) for f in features] == [
    ("A", [150.5, -30.5]), ("B", [151.5, -31.5]),
]
check_widget(leaflet)

assert EcoPlots("samples") and callable(terndata.flux.get_dataset)
print("ECOLOGY_OK", round(km), sampled)
"""


def test_ecology_kernel(eessi_session):
    out, base = run_kernels(eessi_session, ("ecology", KERNEL_CODE), ("python3", "import sys; print(sys.executable)"))
    assert "ECOLOGY_OK" in out, out
    assert base.startswith("/opt/conda/"), base


def test_map_widget_extension_is_served(eessi_session):
    """Without it JupyterLab shows ipyleaflet and EcoPlots maps as text."""
    path = "/usr/local/share/jupyter/labextensions/jupyter-leaflet/package.json"
    entry = json.loads(eessi_session.out(f"cat {path}"))["jupyterlab"]["_build"]["load"]
    code, body = http(eessi_session, f"/lab/extensions/jupyter-leaflet/{entry}")
    assert code == "200" and "jupyter-leaflet" in body, (code, body[:200])


def test_tern_launcher_links(eessi_session):
    code, body = http(eessi_session, "/scidesktop-launcher-links/links")
    assert code == "200", body[:400]
    links = {link["id"]: link["url"] for link in json.loads(body)["links"]}
    assert links.get("ecoplots") == "https://ecoplots.tern.org.au", links
    assert links.get("tern-data-skills") == "https://github.com/ternaustralia/TERN-Data-Skills", links


def test_eessi_launcher_registers(eessi_session):
    assert "R + CRAN" in eessi_applications(eessi_session)
