

# -*- coding: utf-8 -*-
"""
Created on Mon Jun 12 12:51:03 2023

@author: LabUser (Barbara)

This script takes noise curves as input (taken from clara's or my noise_folder script), and it plots all of them in a single image
If you used boise_folder_barbara.py, this script is not needed anymore.
"""

import numpy as np
import os
import PySimpleGUI as sg
import matplotlib.pyplot as plt

# folder = sg.popup_get_folder("choose folder with noise data")
#%%

# noise_list = []

# for root, dirs, files in os.walk(folder):
#     for f in files:
#         if os.path.splitext(f)[1] == '.npy': ## splits path into root and extension (.bla)
#             fullpath = os.path.join(root, f)
#             print(fullpath)
#             noise_file = np.load(fullpath)
#             noise_list.append(noise_file)

#%%
files = sg.popup_get_file("choose all files", multiple_files=True)
files = files.split(';')
print(files)

noise_list = []

for f in files:
    if os.path.splitext(f)[1] == '.npy':
        noise = np.load(f)
        noise_list.append(noise)

#%%
for noise in noise_list:
    plt.plot(noise)

    
average = np.average(np.array(noise_list), axis=0)
print(np.shape(average))
plt.scatter(np.argmin(average),np.min(average), label=f"min: ({np.argmin(average)}, {np.format_float_scientific(np.min(average), precision=2)})")
plt.plot(average, label='average', linewidth=5, alpha=0.7)

plt.title("differential noise")
plt.ylabel('std')
plt.xlabel('n of averaged frames')
plt.yscale('log')
plt.xscale('log')
plt.legend()

saving_folder = sg.popup_get_folder("choose a folder where you want to save the figure")
filename = os.path.join(saving_folder, "all_plots_averaged")
plt.savefig(filename)

