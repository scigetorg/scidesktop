# ecodesktop

`scidesktop` for ecology research. It narrows sciget to the `ecology` catalog
(`sciget-ecology`) and ships a locked Python 3.13 **Ecology** Jupyter kernel
(`/opt/ecology-env`) with TERN's data clients and the usual geospatial and
statistics libraries.

| Component | What it adds |
| --- | --- |
| `sciget-ecology` | narrows sciget to the ecology catalog, which is disabled until apps-catalog publishes its apps |
| `ecology-env` | locked Python 3.13 ecology kernel (`/opt/ecology-env`) and launcher tiles for TERN's [EcoPlots](https://ecoplots.tern.org.au) portal and [data tutorials](https://github.com/ternaustralia/TERN-Data-Skills) |

```sh
docker buildx bake ecodesktop
./test/image-smoke.sh ecodesktop
```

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
