from pylablib.devices import PhotonFocus
import numpy as np
import time
from datetime import datetime
import os
import nidaqmx
from nidaqmx.constants import AcquisitionType

FILENAME = "piezo_scan_"
VIDLENGTH = 3000
N_STEPS = 60  
MIN_VOLTAGE = -1.0  
MAX_VOLTAGE = 1.0    

def create_folder():
    """creates a directory where all videos are saved for today"""
    photon_folder = os.path.join('Z:','Work','microscopy','Personal Share','Oliver','photonfocus_data')
    today_folder = os.path.join(photon_folder, datetime.today().strftime("%Y_%m_%d") + "_data")
    try:
        os.mkdir(path=today_folder)
    except FileExistsError:
        print(f"path {today_folder} already exists")
    return today_folder

def create_filename(base_name, voltage):
    now = datetime.now().strftime("%H_%M_%S")
    filename = f"{now}_{base_name}{voltage:.3f}V"
    return filename

def generate_voltage_steps(min_v, max_v, n_steps):
    """Generate evenly spaced voltage steps"""
    return np.linspace(min_v, max_v, n_steps)

today_folder = create_folder()
voltage_steps = generate_voltage_steps(MIN_VOLTAGE, MAX_VOLTAGE, N_STEPS)

with PhotonFocus.PhotonFocusBitFlowCamera() as cam, \
     nidaqmx.Task() as piezo_task:
    
    piezo_task.ao_channels.add_ao_voltage_chan("Dev1/ao2")  
    piezo_task.start()
    
    print(f"opened camera and DAQ, {datetime.now()}")
    cam.start_acquisition(nframes=100)
    
    for i, voltage in enumerate(voltage_steps):
        piezo_task.write(voltage)
        time.sleep(0.1) 
        
        print(f"Step {i+1}/{N_STEPS}: Taking video at {voltage:.3f}V, {datetime.now()}")
        vid = []
        for j in range(VIDLENGTH):
            cam.wait_for_frame()
            newframe = cam.read_newest_image()
            vid.append(newframe)
        
        video = np.array(vid)
        print(f"video shape: {np.shape(video)}")
        filename = create_filename(FILENAME, voltage)
        filepath = os.path.join(today_folder, filename)
        print(f"saving video: {filepath}")
        np.save(filepath, video)
        print(f"step {i+1} done, {datetime.now()}")
        time.sleep(1)
    
    piezo_task.write(0.0)
    print("Scan complete, piezo returned to 0V")