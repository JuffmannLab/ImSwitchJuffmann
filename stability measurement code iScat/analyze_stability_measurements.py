# -*- coding: utf-8 -*-
"""
Analysis of the stability measurement of take_stability_measurements_imswitch.py.

1. Noise vs averaging (Allan-type) for every video: the frames are dark-subtracted and normalized to
   their mean (power normalization as in noise_folder_barbara.py). For N averaged frames the video
   is cut into blocks of N frames; for every pair of consecutive blocks the standard deviation (over
   the pixels) of the difference of their means is calculated - this is what the differential view
   shows with batch size N, and what noise_folder_barbara.py calculates for the first pair only.
   The rms over all pairs of the video is used (sigma_diff); the Allan deviation is sigma_diff / sqrt(2).
2. Stability over the measurement: noise at the optimum averaging per video, similarity of the
   image to the first video of phase A, lateral image shift.
3. Focus drift from the focus lock log: spot position and piezo voltage, Allan deviation of the
   focus signal (spot position without stabilization, piezo voltage with stabilization).

usage: python analyze_stability_measurements.py <measurement folder>
"""
import csv
import json
import os
import re
import sys

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

folder = sys.argv[1]
out = os.path.join(folder, 'analysis')
os.makedirs(out, exist_ok=True)
log = open(os.path.join(folder, 'log.txt')).read()
framePeriod = float(re.search(r'frame period ([\d.]+) ms', log).group(1)) * 1e-3
PHASES = {'A': 'not stabilized', 'B': 'focus stabilized'}
COLORS = {'A': 'tab:red', 'B': 'tab:blue'}


def noiseCurve(path, dark, Ns):
    """ sigma_diff(N) of one video (rms over all pairs of consecutive blocks of N frames). """
    video = np.load(path, mmap_mode='r')
    n = len(video)
    x = np.empty(video.shape, np.float32)
    for i in range(0, n, 500):
        part = np.asarray(video[i:i + 500], np.float32) - dark
        x[i:i + 500] = part / part.mean(axis=(1, 2), keepdims=True)
    c = np.zeros((n + 1, *x.shape[1:]), np.float64)
    np.cumsum(x, axis=0, out=c[1:])
    del x
    sigma = []
    for N in Ns:
        idx = np.arange(0, n // N + 1) * N
        s = c[idx]                                                # sums up to the block borders
        d = (s[2:] - 2 * s[1:-1] + s[:-2]) / N                    # mean(block j+1) - mean(block j)
        sigma.append(np.sqrt(np.mean(d.reshape(len(d), -1).std(axis=1) ** 2)))
    return np.array(sigma)


def allan(y, dt, taus):
    """ Overlapping Allan deviation of the time series y (sample time dt) for averaging times taus. """
    y = np.asarray(y, float)
    good = np.isfinite(y)
    y = np.interp(np.arange(len(y)), np.flatnonzero(good), y[good])
    c = np.concatenate([[0], np.cumsum(y)])
    result = []
    for tau in taus:
        m = int(round(tau / dt))
        if m < 1 or 2 * m >= len(y):
            result.append(np.nan)
            continue
        avg = (c[m:] - c[:-m]) / m
        d = avg[m:] - avg[:-m]
        result.append(np.sqrt(0.5 * np.mean(d ** 2)))
    return np.array(result)


results = {}
for phase in PHASES:
    jpath = os.path.join(folder, f'videos_{phase}.json')
    if not os.path.exists(jpath):
        continue
    videos = json.load(open(jpath))
    dark = np.load(os.path.join(folder, f'dark_{phase}.npy'))
    frames = min(v['frames'] for v in videos)
    Ns = np.unique(np.round(np.logspace(0, np.log10(frames // 2 - 1), 50)).astype(int))
    curves = []
    for v in videos:
        print(f'{phase}: {v["video"]}', flush=True)
        curves.append(noiseCurve(os.path.join(folder, v['video'] + '.npy'), dark, Ns))
    curves = np.array(curves)
    results[phase] = dict(videos=videos, Ns=Ns, curves=curves, median=np.median(curves, axis=0))
    np.savez(os.path.join(out, f'noise_curves_{phase}.npz'), N=Ns, tau_s=Ns * framePeriod,
             curves=curves, median=results[phase]['median'],
             t_h=[v['t_h'] for v in videos])

# ---------------------------------------------------------------- 1. noise curves -----------------
fig, ax = plt.subplots(figsize=(10, 7))
summary = {}
for phase, r in results.items():
    tau = r['Ns'] * framePeriod
    for c in r['curves']:
        ax.loglog(tau, c, color=COLORS[phase], alpha=0.15, lw=0.8)
    med = r['median']
    i = int(np.argmin(med))
    ax.loglog(tau, med, color=COLORS[phase], lw=2.5,
              label=f'{phase}: {PHASES[phase]} (median of {len(r["curves"])} videos), '
                    f'min {med[i]:.2e} at {tau[i] * 1e3:.0f} ms (N = {r["Ns"][i]})')
    summary[phase] = dict(min_sigma_diff=float(med[i]), min_allan=float(med[i] / np.sqrt(2)),
                          N_min=int(r['Ns'][i]), tau_min_s=float(tau[i]), sigma_diff_N1=float(med[0]))
if results:
    first = next(iter(results.values()))
    tau = first['Ns'] * framePeriod
    ax.loglog(tau, first['median'][0] / np.sqrt(first['Ns']), 'k--', lw=1, label='shot noise (1/sqrt(N))')
ax.set_xlabel(f'averaging time per image (s)   [N frames x {framePeriod * 1e3:.3f} ms]')
ax.set_ylabel('differential noise sigma_diff (std of the difference of two consecutive averages)')
ax.set_title('iScat noise vs averaging (Allan deviation = sigma_diff / sqrt 2)')
ax.grid(True, which='both', alpha=0.3)
ax.legend(fontsize=9)
sec = ax.secondary_xaxis('top', functions=(lambda t: t / framePeriod, lambda n: n * framePeriod))
sec.set_xlabel('N averaged frames (batch size of the differential view)')
fig.tight_layout()
fig.savefig(os.path.join(out, 'noise_vs_averaging.png'), dpi=120)

# ---------------------------------------------------------------- 2. stability over time ----------
fig, ax = plt.subplots(3, 1, figsize=(10, 11), sharex=True)
for phase, r in results.items():
    t = np.array([v['t_h'] for v in r['videos']])
    iMin = summary[phase]['N_min']
    k = int(np.flatnonzero(r['Ns'] == iMin)[0])
    ax[0].plot(t, r['curves'][:, k], 'o-', color=COLORS[phase], label=f'{phase}: {PHASES[phase]}')
    sim = [v.get('similarity_to_A0', np.nan) for v in r['videos']]
    ax[1].plot(t, sim, 'o-', color=COLORS[phase], label=phase)
    ax[2].plot(t, [v.get('shift_row', np.nan) for v in r['videos']], 'o-', color=COLORS[phase], label=f'{phase} rows')
    ax[2].plot(t, [v.get('shift_col', np.nan) for v in r['videos']], 's--', color=COLORS[phase], label=f'{phase} columns')
ax[0].set_ylabel('sigma_diff at the optimum N'); ax[0].legend(); ax[0].grid(alpha=0.3)
ax[1].set_ylabel('image similarity to the first video of A'); ax[1].grid(alpha=0.3); ax[1].legend()
ax[2].set_ylabel('lateral image shift (px)'); ax[2].set_xlabel('time in the phase (h)'); ax[2].grid(alpha=0.3); ax[2].legend()
fig.tight_layout()
fig.savefig(os.path.join(out, 'stability_over_time.png'), dpi=120)

# ---------------------------------------------------------------- 3. focus drift ------------------
logs = {}
for phase in PHASES:
    p = os.path.join(folder, f'focus_log_{phase}.csv')
    if os.path.exists(p):
        rows = list(csv.DictReader(open(p)))
        logs[phase] = {k: np.array([float(r[k]) for r in rows]) for k in ('unix_time', 'spot_px', 'piezo_V', 'locked')}
if logs:
    fig, ax = plt.subplots(3, 1, figsize=(10, 11))
    for phase, L in logs.items():
        t = (L['unix_time'] - L['unix_time'][0]) / 3600
        ax[0].plot(t, L['spot_px'], color=COLORS[phase], lw=0.6, label=f'{phase}: spot position')
        ax[1].plot(t, L['piezo_V'], color=COLORS[phase], lw=0.8, label=f'{phase}: piezo voltage')
        # Allan deviation of the focus: spot (not stabilized) or piezo correction (stabilized)
        dt = 0.25
        tt = np.arange(L['unix_time'][0], L['unix_time'][-1], dt)
        taus = np.logspace(np.log10(dt), np.log10((tt[-1] - tt[0]) / 3), 40)
        spot = np.interp(tt, L['unix_time'], L['spot_px'])
        ax[2].loglog(taus, allan(spot, dt, taus), color=COLORS[phase], label=f'{phase}: spot position (px)')
        if phase == 'B':
            pz = np.interp(tt, L['unix_time'], L['piezo_V'])
            ax[2].loglog(taus, allan(pz, dt, taus) * 1e3, color=COLORS[phase], ls='--',
                         label=f'{phase}: piezo correction (mV)')
        summary.setdefault(phase, {})['spot_range_px'] = float(np.nanmax(L['spot_px']) - np.nanmin(L['spot_px']))
        summary[phase]['piezo_range_V'] = float(np.nanmax(L['piezo_V']) - np.nanmin(L['piezo_V']))
    ax[0].set_ylabel('focus lock spot (px)'); ax[0].legend(); ax[0].grid(alpha=0.3)
    ax[1].set_ylabel('piezo (V)'); ax[1].set_xlabel('time in the phase (h)'); ax[1].legend(); ax[1].grid(alpha=0.3)
    ax[2].set_xlabel('averaging time tau (s)'); ax[2].set_ylabel('Allan deviation'); ax[2].grid(True, which='both', alpha=0.3); ax[2].legend()
    ax[2].set_title('Focus stability (focus lock signal)')
    fig.tight_layout()
    fig.savefig(os.path.join(out, 'focus_drift.png'), dpi=120)

json.dump(summary, open(os.path.join(out, 'summary.json'), 'w'), indent=1)
print(json.dumps(summary, indent=1))
print('figures in', out)
