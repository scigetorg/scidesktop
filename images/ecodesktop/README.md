# ecodesktop

`scidesktop` for ecology research. It narrows sciget to the `ecology` catalog
(`sciget-ecology`) and ships a locked Python 3.13 **Ecology** Jupyter kernel
(`/opt/ecology-env`) with TERN's data clients and the usual geospatial and
statistics libraries.

| Component | What it adds |
| --- | --- |
| `sciget-ecology` | narrows sciget to the ecology catalog |
| `jupyterlab-geojson` | GeoJSON viewer for JupyterLab: a map on double-click |
| `jupyterlab-h5web` | HDF5 and NetCDF-4 viewer for JupyterLab |
| `ecology-env` | locked Python 3.13 ecology kernel (`/opt/ecology-env`) and launcher tiles for TERN's [EcoPlots](https://ecoplots.tern.org.au) portal and [data tutorials](https://github.com/ternaustralia/TERN-Data-Skills) |

```sh
docker buildx bake ecodesktop
./test/image-smoke.sh ecodesktop
```

## Opening files

Double-click a **`.geojson`** file in JupyterLab's file browser to see it on a
map. The background map is downloaded from OpenStreetMap, which therefore sees
which area you look at.

Double-click a **`.nc`**, **`.h5`** or other HDF5 file to list its variables in
H5Web and plot the one you pick. TERN flux tower files first show one coloured
square, because each variable also has a latitude and a longitude: for the time
series, choose **Line** and set **x** to **D0**. NetCDF-3 (classic) files do not
open.

Open other files in the Ecology kernel or in a tool from **Applications**:

| Files | In the Ecology kernel | Other tools |
| --- | --- | --- |
| NetCDF (`.nc`), such as TERN flux towers | `xarray`, `netcdf4` | `ncks` in a terminal: `eessi-launch NCO ncks -m <file>` lists the variables |
| GeoTIFF | `rasterio`, `rioxarray` | QGIS |
| Shapefile, GeoPackage | `geopandas` | QGIS |
| QGIS project (`.qgz`) | | QGIS |

```python
import xarray as xr

tower = xr.open_dataset("tower.nc")
tower["Ta"].squeeze().plot()  # one variable against time
```

More about the viewers: [docs/viewers.md](../../docs/viewers.md).

## Tips for the apps

- **QGIS and GRASS** are built for x86_64 (Intel and AMD) computers. On an arm64
  computer they need x86_64 emulation, and run from CVMFS only.
- **GRASS** comes with QGIS and has no row of its own in **Applications**.
  Search for `grass`, or open the **•••** menu on the `qgis` row, then choose
  **Open grass**. GRASS creates `~/grassdata` for its projects. To change
  project, right-click a mapset in the **Data** panel and choose
  **Switch mapset**.
- **NodeODM** keeps running when you close its browser window: a running job
  continues, and starting NodeODM again shows it. If a terminal named
  **nodeodm** opened with it, leave that terminal open: closing it stops
  NodeODM and the running job without asking. To stop NodeODM yourself, run
  `module load nodeodm`, then `nodeodm --stop` in a terminal. On an arm64
  computer the module is `nodeodm_arm64`. Finished results are kept. If you
  stopped a job, start it again as a new task.
- **CloudCompare** compresses lidar only if the file name ends in lowercase
  `.laz`. A file that ends in `.LAZ` is not compressed.
- **An app that no longer reacts:** hold **Shift** and click the **X** of its
  window, then **OK**. This closes it and loses unsaved changes.

## The Ecology kernel

- **TERN data:** `terndata.ecoplots` (plot observations and samples) and
  `terndata.flux` (flux towers).
- **Maps and rasters:** `geopandas`, `shapely`, `pyproj`, `rasterio`,
  `rioxarray`, `cartopy`, `folium`, `ipyleaflet`.
- **Gridded and tabular data:** `xarray`, `netcdf4`, `pandas`, `pyarrow`.
- **Statistics and plots:** `scikit-learn`, `statsmodels`, `matplotlib`,
  `seaborn`.

```python
from terndata.ecoplots import EcoPlots
import terndata.flux as flux

ec = EcoPlots()
ec.select(site_id="TCFTNS0002")
plots = ec.get_data()  # GeoDataFrame
version = flux.get_versions("AdelaideRiver")[-1]
tower = flux.get_dataset("AdelaideRiver", version, "L3")  # xarray Dataset
```

Both clients query TERN's servers, so they need internet access.
`flux.get_sites()` opens a dataset for every tower, which is slow and heavy on
TERN's server; ask for the towers you need. The map and
image widgets of `terndata.ecoplots` (`select_spatial`, `view_sample_images`)
work in JupyterLab.

`terndata.ecoplots` downloads its list of labels once, when it is imported. If
a query fails with `No cached labels found for facet`, that download failed:
restart the kernel.

The image installs `terndata.ecoplots` with `orjson` and `diskcache` replaced
by standard library code, because neither has a release that fixes its security
advisories; see
[`patch_ecoplots.py`](../../components/ecology-env/patch_ecoplots.py).
