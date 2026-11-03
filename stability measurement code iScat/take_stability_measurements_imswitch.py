# -*- coding: utf-8 -*-
"""
Stability measurement of the iScat (PhotonFocus) with the synchronized synthesizer illumination,
without (phase A) and with (phase B) focus stabilization.

Runs ImSwitch without GUI (setup iscat_oliver_noPCO.json), so the illumination and the focus lock are
exactly the ones of ImSwitch:
  * the synthesizer plays the even illumination image matching the exposure, triggered by the
    camera strobe (external trigger, 4200 kHz, repeat forever),
  * the camera runs continuously for the whole measurement (the illumination and the AOD heating
    stay constant); every INTERVAL a video of FRAMES consecutive frames is stored as .npy
    (frames, y, x) uint16, like take_stability_measurements_photonfocus.py,
  * the SLED of the focus lock is on in both phases, the focus lock spot position and the piezo
    voltage are logged all the time (focus_log_<phase>.csv),
  * a dark video (synthesizer off) is taken at the start of each phase.

The focus lock is calibrated at the start (direction of the spot motion, px/V).
Between the phases the focus is brought back to the start of phase A: first with the focus lock
spot (piezo moved until the spot is at its position at the start of phase A), then checked and
refined with the image: a small piezo scan, the voltage where the image is most similar to the
first video of phase A is used. Then the focus is locked for phase B.

The videos can be analysed with analyze_stability_measurements.py (or noise_folder_barbara.py).

usage (ImSwitch must be closed):
    python take_stability_measurements_imswitch.py <output folder> [--hours 6] [--interval-min 15]
           [--frames 10000] [--exposure-ms 1] [--phases AB]
"""
import argparse
import csv
import json
import os
import sys
import threading
import time
from datetime import datetime

import numpy as np
from scipy import ndimage

parser = argparse.ArgumentParser()
parser.add_argument('outdir')
parser.add_argument('--hours', type=float, default=6.0, help='duration of each phase')
parser.add_argument('--interval-min', type=float, default=15.0, help='time between videos')
parser.add_argument('--frames', type=int, default=10000, help='frames per video')
parser.add_argument('--exposure-ms', type=float, default=1.0)
parser.add_argument('--phases', default='AB', help='A: not stabilized, B: focus stabilized')
parser.add_argument('--setup', default='iscat_oliver_noPCO.json')
parser.add_argument('--sled-voltage', type=float, default=0.45)
args = parser.parse_args()

SYNTH_IMAGES = {1.0: 'Even32 4p corr', 5.0: 'Even32 20p corr'}  # exposure (ms) -> image name
DARK_FRAMES = 2000
WARMUP_S = 90           # AOD warm-up after starting the illumination
CHECK_FRAMES = 300      # frames averaged per image during the focus check
SCAN_RANGE_V, SCAN_STEP_V = 0.3, 0.025
CALIBRATION = (-1.0, 1.0, 21)   # focus lock calibration around the focus: from, to (V), steps
MAX_LOCK_EXCURSION_V = 2.0      # stabilized: the piezo may move at most this far from the lock
MAX_RELOCKS = 10
MAX_REFOCUS_MOVE_V = 4.0        # spot-based refocus: largest move from the voltage after phase A
safeVoltage = [None]            # piezo voltage the piezo is set back to after an error

out = args.outdir
os.makedirs(out, exist_ok=True)
logFile = open(os.path.join(out, 'log.txt'), 'a')


def log(msg):
    line = f'{datetime.now().strftime("%Y-%m-%d %H:%M:%S")} {msg}'
    print(line, flush=True)
    logFile.write(line + '\n')
    logFile.flush()


# ---------------------------------------------------------------- ImSwitch (no GUI) ---------------
from qtpy import QtTest
from imswitch.imcontrol._test.ui import getApp
app = getApp()
import imslib
from imswitch.imcontrol.model import configfiletools, Options
from imswitch.imcontrol.view import ViewSetupInfo
from imswitch.imcommon.controller import ModuleCommunicationChannel
from imswitch import imcontrol
from imswitch.imcommon.applaunch import exitProcess

baseOptions, _ = configfiletools.loadOptions()
options = Options(setupFileName=args.setup, recording=baseOptions.recording)
configfiletools._options = options
setupInfo = configfiletools.loadSetupInfo(options, ViewSetupInfo)
comm = ModuleCommunicationChannel()
comm.register(imcontrol)
view, main = imcontrol.getMainViewAndController(comm, overrideSetupInfo=setupInfo,
                                                overrideOptions=options)
focus = main.controllers['iScatFocus']
master = focus._master
piezo = master.positionersManager[focus.positioner]
synth = master.synthControlManager
cam = master.detectorsManager['iScat'].camera.camera   # pylablib PhotonFocus/BitFlow camera


def readPiezoVoltage():
    """ Actual output voltage of the piezo channel (the positioner only knows what it has set). """
    import nidaqmx
    channel = setupInfo.positioners[focus.positioner].analogChannel
    dev, ao = channel.split('/')
    with nidaqmx.Task() as task:
        task.ai_channels.add_ai_voltage_chan(f'{dev}/_{ao}_vs_aognd')
        return float(np.mean(task.read(number_of_samples_per_channel=100)))


def setPiezo(voltage):
    piezo.setPosition(float(voltage), focus.positioner)


# ---------------------------------------------------------------- camera, logging -----------------
class FrameReader:
    """ Reads all frames of the running acquisition (called often); stores them while a video is
    recorded and counts missing frames (frame index gaps). """

    def __init__(self):
        self.buffer = None
        self.n = 0
        self.lastIndex = None
        self.missing = 0

    def start(self, nframes):
        cam.read_multiple_images()                       # discard older frames
        self.buffer = np.empty((nframes, *cam.get_data_dimensions()), np.uint16)
        self.n, self.lastIndex, self.missing = 0, None, 0

    def drain(self):
        frames, infos = cam.read_multiple_images(return_info=True)
        if self.buffer is None or not frames:
            return
        for frame, info in zip(frames, infos):
            if self.n >= len(self.buffer):
                break
            index = getattr(info, 'frame_index', None)
            if index is not None and self.lastIndex is not None and index != self.lastIndex + 1:
                self.missing += index - self.lastIndex - 1
            self.lastIndex = index
            self.buffer[self.n] = frame
            self.n += 1

    def done(self):
        return self.buffer is not None and self.n >= len(self.buffer)

    def take(self):
        video, self.buffer = self.buffer[:self.n], None
        return video


reader = FrameReader()
focusLog = []
focusLogPhase = ['setup']
_lastFocusLog = [0.0]


def logFocus():
    now = time.time()
    if now - _lastFocusLog[0] >= 0.25:
        _lastFocusLog[0] = now
        focusLog.append((now, focusLogPhase[0], float(focus.setPointSignal), float(piezo.get_abs()),
                         int(bool(focus.locked))))


def writeFocusLog():
    """ Appends the logged rows to focus_log_<phase>.csv (phase of each row). """
    for phase in sorted({row[1] for row in focusLog}):
        path = os.path.join(out, f'focus_log_{phase}.csv')
        new = not os.path.exists(path)
        with open(path, 'a', newline='') as f:
            w = csv.writer(f)
            if new:
                w.writerow(['unix_time', 'phase', 'spot_px', 'piezo_V', 'locked'])
            w.writerows(row for row in focusLog if row[1] == phase)
    focusLog.clear()


_lastWrite = [time.time()]


def pump(seconds):
    """ Keeps ImSwitch (focus lock), the camera readout and the logging running. """
    end = time.time() + seconds
    while True:
        QtTest.QTest.qWait(10)
        reader.drain()
        logFocus()
        if time.time() - _lastWrite[0] > 30:
            writeFocusLog()
            _lastWrite[0] = time.time()
        if time.time() >= end:
            return


def record(nframes):
    reader.start(nframes)
    t0 = time.time()
    while not reader.done():
        pump(0.02)
        if time.time() - t0 > nframes * 0.05 + 30:
            raise TimeoutError(f'only {reader.n} of {nframes} frames recorded')
    missing = reader.missing
    return reader.take(), missing


def spotMean(seconds=2.0):
    values = []
    end = time.time() + seconds
    while time.time() < end:
        pump(0.05)
        values.append(focus.setPointSignal)
    values = np.asarray(values, float)
    return float(np.nanmedian(values)) if np.isfinite(values).any() else float('nan')


_saveThread = [None]


def saveVideo(name, video):
    """ Saves in a thread (the focus lock keeps running meanwhile). """
    if _saveThread[0] is not None:
        _saveThread[0].join()
    path = os.path.join(out, name + '.npy')
    _saveThread[0] = threading.Thread(target=np.save, args=(path, video))
    _saveThread[0].start()
    return path


def similarity(img, ref):
    """ Normalized cross-correlation of the band-passed images (lateral shift allowed). Returns
    (peak correlation, shift row, shift col). """
    def band(x):
        y = ndimage.gaussian_filter(x, 1.0) - ndimage.gaussian_filter(x, 8.0)
        y = y[8:-8, 8:-8]
        return (y - y.mean()) / y.std()
    a, b = band(img), band(ref)
    c = np.fft.irfft2(np.fft.rfft2(a) * np.conj(np.fft.rfft2(b)), a.shape) / a.size
    c = np.fft.fftshift(c)
    k = np.unravel_index(np.argmax(c), c.shape)
    return float(c[k]), int(k[0] - a.shape[0] // 2), int(k[1] - a.shape[1] // 2)


# ---------------------------------------------------------------- synthesizer, SLED ---------------
def startIllumination():
    name = SYNTH_IMAGES[args.exposure_ms]
    handles = [int(h) for h, _, n in synth.getImageTable() if n.strip() == name]
    if not handles:
        raise RuntimeError(f'synthesizer image "{name}" not found, download it in ImSwitch first')
    ok = synth.startPlayer({'clockrate': imslib.kHz(4200), 'repeats': 0, 'imageID': handles[0],
                            'repeatOption': imslib.ImageRepeats_FOREVER,
                            'trigger': imslib.ImageTrigger.EXTERNAL})
    if not ok:
        raise RuntimeError('synthesizer playback did not start')
    log(f'illumination on: "{name}" (ID {handles[0]})')


def stopIllumination():
    synth.stopPlayer()
    log('illumination off')


def sledOn():
    focus._widget.sledEnable.setChecked(True)
    focus.sledEnable()
    focus._widget.sledEnableAI.setChecked(True)
    focus.sledEnableAI()
    focus.updateSledControl(args.sled_voltage)
    log(f'SLED on, {args.sled_voltage} V')


def calibrateFocusLock():
    """ Calibration of the focus lock (direction of the spot motion and px/V). Without it the
    lock uses the x position of the spot, which can move the wrong way (the piezo runs away). """
    focus.runCalibration(*CALIBRATION)
    t0 = time.time()
    pump(0.5)
    while focus._routineRunning:
        pump(0.5)
        if time.time() - t0 > 600:
            raise TimeoutError('focus lock calibration did not finish')
    if focus.px_per_volt is None or focus.px_per_volt <= 0:
        raise RuntimeError('focus lock calibration failed (see the ImSwitch log)')
    setPiezo(safeVoltage[0])
    pump(2.0)
    log(f'focus lock calibrated: {focus.px_per_volt:.2f} px/V (forward {focus.px_per_volt_forward:.2f}, '
        f'backward {focus.px_per_volt_backward:.2f}), piezo back at {piezo.get_abs():.4f} V')


def lock():
    focus._widget.lockButton.setChecked(True)
    focus.toggleFocus()


def lockAndCheck():
    """ Locks and checks that the lock holds (no runaway) for 10 s. """
    v0 = piezo.get_abs()
    lock()
    end = time.time() + 10
    while time.time() < end:
        pump(0.2)
        if not focus.locked or abs(piezo.get_abs() - v0) > 0.2:
            unlock()
            setPiezo(v0)
            raise RuntimeError(f'focus lock does not hold (locked {focus.locked}, piezo moved from '
                               f'{v0:.4f} to {piezo.get_abs():.4f} V); piezo set back')
    safeVoltage[0] = v0
    return v0


def unlock():
    focus._widget.lockButton.setChecked(False)
    focus.toggleFocus()


# ---------------------------------------------------------------- measurement ---------------------
def takeDark(phase):
    stopIllumination()
    pump(1.0)
    video, missing = record(DARK_FRAMES)
    dark = video.mean(0).astype(np.float32)
    np.save(os.path.join(out, f'dark_{phase}.npy'), dark)
    log(f'{phase}: dark video {len(video)} frames, mean {dark.mean():.1f}, missing frames {missing}')
    return dark


def runPhase(phase, stabilized, dark):
    nVideos = int(round(args.hours * 60 / args.interval_min)) + 1
    log(f'{phase}: {"focus stabilized" if stabilized else "not stabilized"}, {nVideos} videos of '
        f'{args.frames} frames every {args.interval_min} min')
    summary = []
    tStart = time.time()
    vLock = piezo.get_abs()
    relocks = 0
    for k in range(nVideos):
        tNext = tStart + k * args.interval_min * 60
        while time.time() < tNext:
            pump(min(1.0, tNext - time.time()))
            if stabilized and (not focus.locked or abs(piezo.get_abs() - vLock) > MAX_LOCK_EXCURSION_V):
                relocks += 1
                log(f'{phase}: focus lock lost or out of range (locked {focus.locked}, spot '
                    f'{focus.setPointSignal:.2f} px, piezo {piezo.get_abs():.4f} V, lock at {vLock:.4f} V), '
                    f'piezo back and locking again ({relocks}/{MAX_RELOCKS})')
                unlock()
                setPiezo(vLock)
                if relocks > MAX_RELOCKS:
                    raise RuntimeError('focus lock unstable, measurement stopped')
                pump(1.0)
                lockAndCheck()
        tVideo = time.time()
        video, missing = record(args.frames)
        name = f'{phase}_{k:02d}_{datetime.now().strftime("%H_%M_%S")}_stability_{args.exposure_ms:g}ms'
        saveVideo(name, video)
        mean = video.mean(0).astype(np.float32) - dark
        first = video[:CHECK_FRAMES].mean(0).astype(np.float32) - dark
        np.save(os.path.join(out, name + '_mean.npy'), mean)
        entry = dict(video=name, index=k, unix_time=tVideo, t_h=(tVideo - tStart) / 3600,
                     frames=len(video), missing_frames=int(missing), mean_counts=float(mean.mean()),
                     spot_px=float(focus.setPointSignal), piezo_V=float(piezo.get_abs()),
                     locked=bool(focus.locked))
        if k == 0 and phase == 'A':
            np.save(os.path.join(out, 'reference_image.npy'), first)
        ref = os.path.join(out, 'reference_image.npy')
        if os.path.exists(ref):
            entry['similarity_to_A0'], entry['shift_row'], entry['shift_col'] = similarity(first, np.load(ref))
        summary.append(entry)
        json.dump(summary, open(os.path.join(out, f'videos_{phase}.json'), 'w'), indent=1)
        log(f'{phase}: video {k + 1}/{nVideos} {name}: {len(video)} frames, missing {missing}, '
            f'mean {entry["mean_counts"]:.0f} counts, spot {entry["spot_px"]:.2f} px, piezo '
            f'{entry["piezo_V"]:.4f} V, similarity to A0 {entry.get("similarity_to_A0", float("nan")):.3f}')
        del video
    writeFocusLog()


def refocus(dark):
    """ Back to the focus of the start of phase A: spot position first, then the image. """
    ref = json.load(open(os.path.join(out, 'reference_focus.json')))
    refImage = np.load(os.path.join(out, 'reference_image.npy'))
    result = {'reference': ref, 'start_piezo_V': piezo.get_abs()}

    def imageAt(voltage):
        setPiezo(voltage)
        pump(0.4)
        video, _ = record(CHECK_FRAMES)
        return video.mean(0).astype(np.float32) - dark

    spot = spotMean()
    log(f'refocus: spot {spot:.2f} px (start of A: {ref["spot_px"]:.2f} px), piezo {piezo.get_abs():.4f} V')
    if np.isfinite(spot) and np.isfinite(ref['spot_px']):
        v0 = piezo.get_abs()
        setPiezo(v0 + 0.05)
        pump(1.0)
        slope = (spotMean() - spot) / 0.05
        setPiezo(v0)
        pump(1.0)
        log(f'refocus: spot moves {slope:.1f} px/V (calibration {focus.px_per_volt:.1f} px/V)')
        if 0.5 < slope / focus.px_per_volt < 2:
            for _ in range(20):
                spot = spotMean()
                step = float(np.clip((ref['spot_px'] - spot) / slope, -0.5, 0.5))
                if abs(ref['spot_px'] - spot) < 0.1:
                    break
                target = float(np.clip(piezo.get_abs() + step, v0 - MAX_REFOCUS_MOVE_V, v0 + MAX_REFOCUS_MOVE_V))
                setPiezo(target)
                pump(1.0)
        else:
            log('refocus: slope does not match the calibration, spot-based correction skipped')
            log(f'refocus: spot back at {spotMean():.2f} px, piezo {piezo.get_abs():.4f} V')
    result['spot_piezo_V'] = piezo.get_abs()
    s, dy, dx = similarity(imageAt(piezo.get_abs()), refImage)
    result['spot_similarity'] = [s, dy, dx]
    log(f'refocus: image similarity to A0 after the spot correction {s:.3f} (shift {dy}, {dx} px)')

    # Image check: small piezo scan, best similarity to the first image of phase A. If the best
    # image is at the edge of the scan, the scan is moved there and repeated (at most 4 times).
    vc = piezo.get_abs()
    for attempt in range(5):
        scan = []
        for v in vc + np.arange(-SCAN_RANGE_V, SCAN_RANGE_V + 1e-9, SCAN_STEP_V):
            s, dy, dx = similarity(imageAt(v), refImage)
            scan.append((float(v), s, dy, dx))
        scan = np.array(scan)
        i = int(np.argmax(scan[:, 1]))
        if 0 < i < len(scan) - 1 or attempt == 4:
            break
        log(f'refocus: best image at the edge of the scan ({scan[i, 0]:.3f} V, similarity {scan[i, 1]:.3f}), '
            f'scanning again around it')
        vc = scan[i, 0]
    best = scan[i, 0]
    if 0 < i < len(scan) - 1:                      # parabola through the maximum
        y0, y1, y2 = scan[i - 1:i + 2, 1]
        denom = y0 - 2 * y1 + y2
        if denom < 0:
            best += 0.5 * SCAN_STEP_V * (y0 - y2) / denom
    s, dy, dx = similarity(imageAt(best), refImage)
    result.update(scan=scan.tolist(), best_piezo_V=float(best), best_similarity=[s, dy, dx],
                  spot_at_best_px=spotMean())
    json.dump(result, open(os.path.join(out, 'refocus.json'), 'w'), indent=1)
    log(f'refocus: image scan {vc - SCAN_RANGE_V:.3f}..{vc + SCAN_RANGE_V:.3f} V, best {best:.4f} V, '
        f'similarity {s:.3f} (shift {dy}, {dx} px; edge of scan: {i in (0, len(scan) - 1)}), '
        f'spot {result["spot_at_best_px"]:.2f} px')


try:
    log(f'start: {vars(args)}')
    v = readPiezoVoltage()
    setPiezo(round(v, 4))
    safeVoltage[0] = round(v, 4)
    log(f'piezo at {v:.4f} V')
    sledOn()
    cam.set_exposure(args.exposure_ms * 1e-3)
    cam.setup_acquisition(mode='sequence', nframes=4000)
    cam.start_acquisition()
    log(f'camera: {cam.get_data_dimensions()}, exposure {cam.get_exposure() * 1e3:.3f} ms, '
        f'frame period {cam.get_frame_period() * 1e3:.3f} ms')
    startIllumination()

    if 'A' in args.phases:
        focusLogPhase[0] = 'A_setup'
        dark = takeDark('A')
        startIllumination()
        log(f'A: warm-up {WARMUP_S} s')
        pump(WARMUP_S)
        calibrateFocusLock()
        focusLogPhase[0] = 'A'
        spot = spotMean(10)
        json.dump({'spot_px': spot, 'piezo_V': piezo.get_abs(), 'unix_time': time.time()},
                  open(os.path.join(out, 'reference_focus.json'), 'w'), indent=1)
        log(f'A: reference focus: spot {spot:.2f} px, piezo {piezo.get_abs():.4f} V')
        runPhase('A', False, dark)

    if 'B' in args.phases:
        focusLogPhase[0] = 'B_setup'
        dark = takeDark('B')
        startIllumination()
        log(f'B: warm-up {WARMUP_S} s')
        pump(WARMUP_S)
        if focus.px_per_volt is None:          # phase B alone: calibrate around the current focus
            safeVoltage[0] = piezo.get_abs()
            calibrateFocusLock()
        safeVoltage[0] = piezo.get_abs()
        refocus(dark)
        safeVoltage[0] = piezo.get_abs()
        lockAndCheck()
        focusLogPhase[0] = 'B'
        log(f'B: focus locked: {focus.locked}, spot {spotMean():.2f} px, piezo {piezo.get_abs():.4f} V')
        runPhase('B', True, dark)
    log('measurement done')
except Exception as e:
    import traceback
    log('ERROR: ' + ''.join(traceback.format_exception(type(e), e, e.__traceback__)))
finally:
    writeFocusLog()
    if _saveThread[0] is not None:
        _saveThread[0].join()
    try:
        if focus.locked:
            unlock()
        if safeVoltage[0] is not None and abs(piezo.get_abs() - safeVoltage[0]) > 0.5:
            log(f'piezo set back from {piezo.get_abs():.4f} V to {safeVoltage[0]:.4f} V')
            setPiezo(safeVoltage[0])
        stopIllumination()
        cam.stop_acquisition()
    except Exception as e:
        log(f'cleanup: {e}')
    log(f'end, piezo at {piezo.get_abs():.4f} V')
    try:
        focus.sledOff()
    except Exception as e:
        log(f'SLED off: {e}')
    logFile.close()
    main.closeEvent()
    exitProcess(0)
