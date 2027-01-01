"""The astronomy-env component, in a session with EESSI mounted.

A FITS image with a
WCS, source detection and photometry, reprojection, a spectrum, a HEALPix map,
a casacore table, SunPy coordinates and an Aladin widget, all offline.
The default python3 kernel stays on /opt/conda.
"""
from harness.envs import WIDGET_CHECK, run_kernels

KERNEL_CODE = WIDGET_CHECK + """
import pathlib, site, sys, tempfile
import numpy as np

assert sys.executable.startswith("/opt/astronomy-env/"), sys.executable
assert site.ENABLE_USER_SITE is False, site.ENABLE_USER_SITE
work = pathlib.Path(tempfile.mkdtemp())

from astropy.utils import iers
iers.conf.auto_download = False
import astropy.units as u
from astropy.coordinates import SkyCoord
from astropy.io import fits
from astropy.wcs import WCS

wcs = WCS(naxis=2)
wcs.wcs.crpix = [32, 32]
wcs.wcs.cdelt = [-0.001, 0.001]
wcs.wcs.crval = [10, 20]
wcs.wcs.ctype = ["RA---TAN", "DEC--TAN"]
yy, xx = np.mgrid[:64, :64]
data = 100 * np.exp(-((xx - 40) ** 2 + (yy - 25) ** 2) / 8) + np.random.default_rng(1).normal(0, 0.1, (64, 64))
fits.writeto(work / "star.fits", data, wcs.to_header())
hdu = fits.open(work / "star.fits")[0]

from photutils.aperture import CircularAperture, aperture_photometry
from photutils.detection import find_peaks
peaks = find_peaks(hdu.data, threshold=50)
assert len(peaks) == 1 and (peaks["x_peak"][0], peaks["y_peak"][0]) == (40, 25), peaks
flux = aperture_photometry(hdu.data, CircularAperture((40, 25), r=10))["aperture_sum"][0]
assert abs(flux - 800 * np.pi) < 20, flux
sky = WCS(hdu.header).pixel_to_world(31, 31)
assert sky.separation(SkyCoord(10 * u.deg, 20 * u.deg)) < 0.01 * u.arcsec

from reproject import reproject_interp
out, _ = reproject_interp(hdu, hdu.header)
assert np.allclose(out, hdu.data, atol=1e-3, equal_nan=True)

from specutils import Spectrum
spec = Spectrum(flux=np.ones(10) * u.Jy, spectral_axis=np.linspace(5000, 5100, 10) * u.AA)
np.testing.assert_allclose(spec.with_flux_unit(u.mJy).flux.value, np.full(10, 1000.0))

import healpy as hp
assert hp.nside2npix(16) == 3072 and abs(hp.anafast(np.ones(3072), lmax=4)[0] - 4 * np.pi) < 1e-3

from casacore.tables import makescacoldesc, maketabdesc, table
t = table(str(work / "t.ms"), maketabdesc([makescacoldesc("TIME", 0.0)]), nrow=3, ack=False)
t.putcol("TIME", np.array([0.0, 1.5, 4.0]))
t.close()
with table(str(work / "t.ms"), ack=False) as saved:
    np.testing.assert_array_equal(saved.getcol("TIME"), [0.0, 1.5, 4.0])

from sunpy.coordinates import frames
frame = frames.Helioprojective(observer="earth", obstime="2025-01-01")
point = SkyCoord(120 * u.arcsec, -80 * u.arcsec, frame=frame)
projected = point.transform_to(frames.HeliographicStonyhurst).transform_to(frame)
assert projected.separation(point) < 0.01 * u.arcsec

import astroplan, astroquery, pyvo, regions, ccdproc, emcee, corner
from ipyaladin import Aladin
check_widget(Aladin(target=sky))
print("ASTRONOMY_OK")
"""


def test_astronomy_kernel(eessi_session):
    out, base = run_kernels(eessi_session, ("astronomy", KERNEL_CODE), ("python3", "import sys; print(sys.executable)"))
    assert "ASTRONOMY_OK" in out, out
    assert base.startswith("/opt/conda/"), base


def test_eessi_notes_listed(eessi_session):
    listed = eessi_session.exec("bash", "-lc", "eessi-catalog list")
    assert "[astronomy (EESSI/" in listed.stdout, (listed.stdout + listed.stderr)[-2000:]
