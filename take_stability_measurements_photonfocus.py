

# -*- coding: utf-8 -*-
"""
Created on Mon Jun 12 13:39:30 2023

@author: LabUser (Barbara)

This is a simple script to take multiple videos with the photonfocus camera.
Just choose a filename and parameters for vidlength (in frames) and number of recorded videos.
The output of this script can easily be analysed with the noise_folder_barbara.py script.
"""

from pylablib.devices import PhotonFocus
# from pylablib.devices import BitFlow

import numpy as np
# import matplotlib.pyplot as plt
# from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
# import matplotlib.ticker as ticker
# import PySimpleGUI as sg
import time
from datetime import datetime
import os
# import cv2
# import tifffile

FILENAME = "stability_" + "without_autofocus_230925"
VIDLENGTH = 3000
N_VIDEOS = 40

def create_folder():
    """creates a directory where all videos are saved for today
    """
    photon_folder = os.path.join('Z:','Work','microscopy','Personal Share','Hanieh','iscat_main lab','Stability Measurements')
    today_folder = os.path.join(photon_folder, datetime.today().strftime("%Y_%m_%d") + "_data")
    try:
        os.mkdir(path=today_folder)
    except FileExistsError:
        print(f"path {today_folder} already exists")
    return today_folder

def create_filename(FILENAME):
    now = datetime.now().strftime("%H_%M_%S")
    filename = now + '_' + FILENAME
    return filename


today_folder = create_folder()

with PhotonFocus.PhotonFocusBitFlowCamera() as cam: #needed
    print(f"opened camera, {datetime.now()}")
    
    cam.start_acquisition(nframes=100)
    
    for i in range(N_VIDEOS):
          
        print(f"take vid {i}, {datetime.now()}")
        vid=[]
        for j in range(VIDLENGTH):
            cam.wait_for_frame()
            newframe = cam.read_newest_image()
            vid.append(newframe)
        
        video = np.array(vid)
        print(f"video shape: {np.shape(video)}")
        filename = create_filename(FILENAME)
        filepath = os.path.join(today_folder, filename)
        print(f"saving video: {filepath}")
        np.save(filepath, video)
        # filepath_tif = filepath + '.tif'
        # tifffile.imsave(filepath_tif, (2**4)*np.array(vid, dtype=np.uint16))
        print(f"vid {i} done, {datetime.now()}")
        time.sleep(900)

