"""
Even illumination of the iSCAT field of view.

Builds one image that:
  * scans a square grid over Fc +/- HALF_SPAN_MHZ on both AODs,
  * uses a point pitch fine enough (relative to the spot size) that the
    summed spots give a flat intensity,
  * plays at POINT_CLOCK_HZ and is complete within the camera exposure after
    the trigger (camera strobe), so every exposure gets whole passes,
  * traces the same serpentine path forward, backward, forward, ... with an
    even number of passes, so the image starts and ends on the same point.
    Consecutive points are never more than one grid pitch apart,
  * ends with a dark point (amplitude 0): after the image the synthesizer keeps
    the last point until the next trigger, which otherwise left the beam parked
    on the start corner (bright, saturated spot),
  * corrects the illumination with amplitude factors per X and per Y frequency
    (CORRECTION_FILE, measured on the setup): the AOD efficiency depends on the
    frequency (factor ~2 across the FOV on the Y AOD),
  * lowers the amplitude of the outermost points of the fast (X) axis
    (FAST_EDGE_FACTORS): at the turnarounds the beam is nearly stationary for a
    few points, which otherwise gives ~10 % brighter bands at two edges.

Every grid point is visited exactly once per pass, so all points get the same
total dwell time.

Usage: python generate_iscat_even_illumination.py [--exposure-ms 5] [--no-plot]

Playback: external trigger (camera strobe), internal clock at POINT_CLOCK_HZ,
repeats FOREVER -> every trigger plays the image once.

The .iip is saved next to this script (synthImages/), where SynthControlManager
picks it up.

Measured on the setup (2026-10-27, PhotonFocus full chip, 1 ms exposure):
  spot FWHM ~0.83 um (from the stripe contrast of a 23 x 23 grid),
  X AOD -> camera rows, Y AOD -> camera columns (both inverted),
  intensity vs RF amplitude is not a power law (flat near 100 %, ~52 % at 50 %),
  so the correction was derived from measured response curves, not a formula.
  Result: inner-region std 19.6 % -> ~2.5 % (incl. sample particles), no saturated
  spot. The correction is setup specific; re-measure after realigning the AODs.
"""
import math
import os
import sys

import numpy as np

import imslib
from imslib import FAP, kHz

#############################
# Parameters
#############################

FC_MHZ = 90.0            # centre frequency, both axes
HALF_SPAN_MHZ = 4.0      # FOV edge = Fc +/- HALF_SPAN_MHZ
FOV_UM = 16.0            # FOV size that corresponds to 2 * HALF_SPAN_MHZ

SPOT_FWHM_UM = 0.83      # spot size in the sample plane (measured)
MAX_PITCH_FRACTION = 0.65  # grid pitch <= this * spot size (0.65 -> ripple < 0.1 %)
# Grid points per axis; None: chosen from the spot size and the play window. Fixed to 32
# because the amplitude correction and FAST_EDGE_FACTORS were measured with this grid;
# longer exposures get more passes of the same grid.
GRID_N = 32

POINT_CLOCK_HZ = 4.2e6   # image point rate
EXPOSURE_S = 1.0e-3      # camera exposure (or --exposure-ms); the image is complete within it
TRIGGER_MARGIN_S = 20e-6 # margin for trigger latency/jitter

AMPLITUDE_PCT = 100.0
# Amplitude factors for the outermost points of the fast (X) axis, outermost first: at the
# turnarounds the beam is nearly stationary for a few points, which gives bright bands at the edges
FAST_EDGE_FACTORS = (0.75, 0.88, 0.96)
DARK_END = True          # last point with amplitude 0 (no parked beam between triggers)

# Amplitude factors per X and Y frequency (npz with x_mhz, x_factor, y_mhz, y_factor);
# not used if the file doesn't exist
CORRECTION_FILE = "iscat_even_illumination_correction.npz"
OUTPUT_FILE = "iscat_even_fov16um_{exposure_ms:g}ms.iip"


#############################
# Trajectory
#############################

def choose_grid(fov_um, spot_um, max_pitch_fraction, clock_hz, window_s, grid_n=None):
    """ Grid points per axis and (even) number of passes that use the play window best:
    pitch <= max_pitch_fraction * spot, at least 2 passes. grid_n: fixed grid. """
    n_min = int(math.ceil(fov_um / (spot_um * max_pitch_fraction))) + 1
    max_points = int(window_s * clock_hz)
    best = None
    candidates = [grid_n] if grid_n else range(n_min, int(math.sqrt(max_points / 2)) + 1)
    for n in candidates:
        passes = max_points // (n * n)
        passes -= passes % 2
        if passes < 2:
            break
        key = (n * n * passes, passes)  # most points used, then most passes
        if best is None or key > best[0]:
            best = (key, n, passes)
    if best is None:
        raise ValueError(f"A forward + backward pass with pitch <= {spot_um * max_pitch_fraction:.3f} um "
                         f"does not fit into {window_s * 1e3:.3f} ms")
    return best[1], best[2]


def serpentine_pass(n):
    """One pass over an n x n grid in [-1, 1], rows alternate direction (no flyback)."""
    axis = np.linspace(-1.0, 1.0, n)
    xs, ys = [], []
    for row, yval in enumerate(axis):
        x_row = axis if row % 2 == 0 else axis[::-1]
        xs.extend(x_row)
        ys.extend([yval] * n)
    return np.array(xs), np.array(ys)


def ping_pong(x_pass, y_pass, n_passes):
    """Forward, backward, forward, ... Turnaround points are kept so every point gets equal dwell."""
    xs, ys = [], []
    for p in range(n_passes):
        if p % 2 == 0:
            xs.append(x_pass)
            ys.append(y_pass)
        else:
            xs.append(x_pass[::-1])
            ys.append(y_pass[::-1])
    return np.concatenate(xs), np.concatenate(ys)


def load_correction(path):
    """ Amplitude factor functions of the X and Y frequency (MHz), or None. """
    if not path or not os.path.exists(path):
        return None
    c = np.load(path)
    fx = lambda f: np.interp(f, c["x_mhz"], c["x_factor"])
    fy = lambda f: np.interp(f, c["y_mhz"], c["y_factor"])
    return fx, fy


#############################
# Build
#############################

def build(correction=None, amplitude_pct=AMPLITUDE_PCT, name_suffix="", fast_edge_factors=None,
          exposure_s=None):
    """ Returns (imslib.ImageGroup, info dict). correction: (fx, fy) amplitude factor
    functions of the frequency in MHz, or None. """
    window_s = (exposure_s or EXPOSURE_S) - TRIGGER_MARGIN_S
    n, n_passes = choose_grid(FOV_UM, SPOT_FWHM_UM, MAX_PITCH_FRACTION, POINT_CLOCK_HZ, window_s, GRID_N)
    x_pass, y_pass = serpentine_pass(n)
    x, y = ping_pong(x_pass, y_pass, n_passes)

    # Sanity checks: closed path, no jumps, equal dwell
    assert x[0] == x[-1] and y[0] == y[-1], "image does not end where it starts"
    max_step = np.max(np.hypot(np.diff(x), np.diff(y))) * (n - 1) / 2.0
    assert max_step <= 1.0 + 1e-9, f"jump of {max_step:.2f} pitches in trajectory"
    ix = np.rint((x + 1) / 2 * (n - 1)).astype(int); iy = np.rint((y + 1) / 2 * (n - 1)).astype(int)
    counts = np.zeros((n, n)); np.add.at(counts, (iy, ix), 1)
    assert counts.min() == counts.max() == n_passes, "unequal dwell per grid point"

    fx_mhz = FC_MHZ + HALF_SPAN_MHZ * x
    fy_mhz = FC_MHZ + HALF_SPAN_MHZ * y
    ax = np.full(len(x), amplitude_pct); ay = np.full(len(x), amplitude_pct)
    if correction is not None:
        ax = amplitude_pct * np.clip(correction[0](fx_mhz), 0, 1)
        ay = amplitude_pct * np.clip(correction[1](fy_mhz), 0, 1)
    edge = FAST_EDGE_FACTORS if fast_edge_factors is None else fast_edge_factors
    for k, factor in enumerate(edge):   # k-th point from either end of the X axis
        ax[(ix == k) | (ix == n - 1 - k)] *= factor

    duration_s = len(x) / POINT_CLOCK_HZ
    group = imslib.ImageGroup(1, "iSCAT even illumination")
    img = group[0]
    for f1, f2, a1, a2 in zip(fx_mhz, fy_mhz, ax, ay):
        xfap = FAP(float(f1), float(a1), 0.0)
        yfap = FAP(float(f2), float(a2), 0.0)
        img.append(imslib.ImagePoint(xfap, yfap, yfap, yfap))
    if DARK_END:
        # Same position as the start/end point, amplitude 0: kept until the next trigger
        xfap = FAP(float(fx_mhz[-1]), 0.0, 0.0)
        yfap = FAP(float(fy_mhz[-1]), 0.0, 0.0)
        img.append(imslib.ImagePoint(xfap, yfap, yfap, yfap))
    img.Name = (f"Even{n} {n_passes}p{' corr' if correction is not None else ''}{name_suffix}")[:16]
    img.ClockRate = kHz(POINT_CLOCK_HZ / 1e3)

    pitch_um = FOV_UM / (n - 1)
    info = dict(n=n, passes=n_passes, points=len(x) + int(DARK_END), duration_s=duration_s,
                pitch_um=pitch_um, x=x, y=y, x_pass=x_pass, y_pass=y_pass, name=img.Name)
    return group, info


def simulate_illumination(x, y, n, half_fov_um, spot_fwhm_um, samples=301):
    """Sum of Gaussian spots weighted by dwell count. Returns (axis_um, intensity map)."""
    sigma = spot_fwhm_um / (2.0 * math.sqrt(2.0 * math.log(2.0)))
    grid_um = np.linspace(-half_fov_um, half_fov_um, n)
    ix = np.rint((x + 1.0) / 2.0 * (n - 1)).astype(int)
    iy = np.rint((y + 1.0) / 2.0 * (n - 1)).astype(int)
    counts = np.zeros((n, n))
    np.add.at(counts, (iy, ix), 1)
    extent = half_fov_um + 2 * spot_fwhm_um
    axis_um = np.linspace(-extent, extent, samples)
    g = np.exp(-(axis_um[:, None] - grid_um[None, :]) ** 2 / (2 * sigma ** 2))
    return axis_um, g @ counts @ g.T


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    correction = load_correction(os.path.join(here, CORRECTION_FILE))
    exposure_s = EXPOSURE_S
    if "--exposure-ms" in sys.argv:
        exposure_s = float(sys.argv[sys.argv.index("--exposure-ms") + 1]) * 1e-3
    group, info = build(correction, exposure_s=exposure_s)
    n, n_passes, x, y = info["n"], info["passes"], info["x"], info["y"]
    um_per_mhz = FOV_UM / (2 * HALF_SPAN_MHZ)
    half_fov_um = FOV_UM / 2.0
    axis_um, intensity = simulate_illumination(x, y, n, half_fov_um, SPOT_FWHM_UM)
    inner = np.abs(axis_um) <= half_fov_um - SPOT_FWHM_UM
    inner_map = intensity[np.ix_(inner, inner)]
    ripple_pct = (inner_map.max() - inner_map.min()) / inner_map.mean() * 100.0

    print("Even illumination image")
    print(f"  Frequency range     : {FC_MHZ - HALF_SPAN_MHZ:.2f} .. {FC_MHZ + HALF_SPAN_MHZ:.2f} MHz "
          f"({um_per_mhz:.2f} um/MHz)")
    print(f"  Grid                : {n} x {n} points, pitch {info['pitch_um']:.3f} um, spot {SPOT_FWHM_UM} um")
    print(f"  One pass            : {n * n} points = {n * n / POINT_CLOCK_HZ * 1e6:.1f} us")
    print(f"  Passes per trigger  : {n_passes} (forward/backward, ends at start point)")
    print(f"  Image               : {info['points']} points = {info['duration_s'] * 1e3:.4f} ms "
          f"@ {POINT_CLOCK_HZ / 1e6:.2f} MHz{' + dark end point' if DARK_END else ''}")
    print(f"  Exposure            : {exposure_s * 1e3:.3f} ms (image complete "
          f"{(exposure_s - info['duration_s']) * 1e6:.1f} us before its end)")
    print(f"  Amplitude correction: {'yes, ' + CORRECTION_FILE if correction else 'no'}")
    print(f"  Ripple (inner FOV)  : {ripple_pct:.3f} % peak-to-peak (simulated, without AOD effects)")

    prj = imslib.ImageProject()
    prj.ImageGroupContainer.append(group)
    out_path = os.path.join(here, OUTPUT_FILE.format(exposure_ms=exposure_s * 1e3))
    print(f"Saving image group to {out_path}")
    prj.Save(out_path)

    if "--no-plot" not in sys.argv:
        import matplotlib.pyplot as plt
        fig, (ax_traj, ax_img) = plt.subplots(1, 2, figsize=(12, 5.5))
        ax_traj.plot(FC_MHZ + HALF_SPAN_MHZ * info["x_pass"], FC_MHZ + HALF_SPAN_MHZ * info["y_pass"],
                     lw=0.6, color="tab:orange", label="path of one pass")
        ax_traj.plot(FC_MHZ + HALF_SPAN_MHZ * x[0], FC_MHZ + HALF_SPAN_MHZ * y[0],
                     "o", color="tab:red", label="start = end")
        ax_traj.set_title(f"Image points ({n}x{n}, {n_passes} passes)")
        ax_traj.set_xlabel("X Channel Frequency (MHz)")
        ax_traj.set_ylabel("Y Channel Frequency (MHz)")
        ax_traj.legend(loc="upper right", fontsize=8)
        ax_traj.set_aspect("equal")
        ext = [axis_um[0], axis_um[-1], axis_um[0], axis_um[-1]]
        im = ax_img.imshow(intensity / inner_map.mean(), origin="lower", extent=ext, cmap="inferno")
        ax_img.add_patch(plt.Rectangle((-half_fov_um, -half_fov_um), FOV_UM, FOV_UM,
                                       fill=False, ec="cyan", lw=1, ls="--"))
        ax_img.set_xlabel("x (um)"); ax_img.set_ylabel("y (um)")
        ax_img.set_title(f"Simulated illumination, ripple {ripple_pct:.2f} % (inner FOV)")
        fig.colorbar(im, ax=ax_img, label="relative intensity")
        fig.tight_layout()
        plt.show()
