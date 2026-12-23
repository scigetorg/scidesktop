# astronomydesktop

`scidesktop` for astronomy and astrophysics. It adds a locked Python 3.13
Jupyter kernel (`/opt/astronomy-env`) with `astropy`, `photutils`, `specutils`,
`ccdproc`, `reproject`, `regions`, `astroquery`, `pyvo`, `astroplan`, `sunpy`,
`healpy`, `python-casacore`, `emcee`, `corner` and `ipyaladin`.

WSClean, DP3, AOFlagger, EveryBeam, IDG and casacore come from EESSI's 2026.06
stack, not the default one: run `module load EESSI/2026.06` first. The
`ipyaladin` sky viewer loads Aladin Lite and its surveys from the internet.

| Component | What it adds |
| --- | --- |
| `sciget-astronomy` | the `astronomy` catalog (EESSI tools, no containers yet) and the `datascience` catalog |
| `astronomy-env` | the locked Python 3.13 kernel and the EESSI entries |

```sh
docker buildx bake astronomydesktop
./test/image-smoke.sh astronomydesktop
```
