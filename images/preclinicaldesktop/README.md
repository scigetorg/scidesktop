# preclinicaldesktop

`scidesktop` for preclinical imaging research: narrows sciget to the
`preclinical` catalog (`sciget-preclinical` — BrkRaw, AIDAmri, RABIES, SAMRI,
AMIDE, ANTs, ITK-SNAP, 3D Slicer, STIR, Elastix, Fiji, Convert3D, dcm2niix,
and workflow tools), adds [NiiVue](../../docs/viewers.md) (`jupyterlab-niivue`
and `vscode-niivue`) for volumetric NIfTI viewing, and ships a locked
Python 3.13 **Preclinical** Jupyter kernel (`/opt/preclinical-env`) with
`nibabel`, `nilearn`, `SimpleITK`, `pydicom`, `brkraw`, `ipyniivue`,
`ipympl`, `scikit-image`, `scikit-learn`, `statsmodels`, `tifffile`, `zarr`, `dask`, and
`xarray`.

| Component | What it adds |
| --- | --- |
| `sciget-preclinical` | narrows sciget to the preclinical catalog |
| `vscode-niivue` | NiiVue VS Code extension for NIfTI and medical images |
| `jupyterlab-niivue` | NiiVue JupyterLab viewer (default for NIfTI, MGH, DICOM, surface and tractography files) |
| `preclinical-env` | locked Python 3.13 preclinical imaging kernel (`/opt/preclinical-env`) |

## Draw a region and get its mean

`%matplotlib widget` (`ipympl`) makes figures in the **Preclinical** kernel
interactive. Run this in a notebook, with your own NIfTI file:

```python
%matplotlib widget
import nibabel as nib, numpy as np, matplotlib.pyplot as plt
from matplotlib.path import Path
from matplotlib.widgets import PolygonSelector

volume = nib.load("mouse_t2.nii.gz").get_fdata()
slice_ = volume[:, :, volume.shape[2] // 2].T   # rows are y, columns are x

fig, ax = plt.subplots()
ax.imshow(slice_, cmap="gray", origin="lower")

def measure(corners):
    y, x = np.indices(slice_.shape)
    inside = Path(corners).contains_points(np.c_[x.ravel(), y.ravel()]).reshape(slice_.shape)
    ax.set_title(f"{inside.sum()} pixels, mean {slice_[inside].mean():.1f}")

selector = PolygonSelector(ax, measure)
```

Click the corners of the region on the slice, then click the first corner again
to close it. The title shows the number of pixels inside and their mean. Drag a
corner to change the region. Keep `selector` in a variable: without it, the
figure stops responding to clicks.

## Build and test

```sh
docker buildx bake preclinicaldesktop
./test/image-smoke.sh preclinicaldesktop
```
