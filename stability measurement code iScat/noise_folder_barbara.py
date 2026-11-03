# -*- coding: utf-8 -*-
"""
Created on Wed Jun  7 16:46:59 2023

@author: LabUser (Barbara, math analysis taken from Clara)

This script takes multiple .npy video files as input and calculates the differential standard deviation of them.
The commented sections can be used to select whole folders etc.
to analyse .mat videos, pay attention to the shape of the arrays! npy are (x,y,frame), matlab are (frame, y, x) I think
in the end, it outputs a plot with all noise curves and the median of them, and a scatterplot with all differencves to this median value, at the minimum of the median curve
"""

import FreeSimpleGUI as sg
# import scipy.io as sio
import numpy as np
import matplotlib.pyplot as plt
# from scipy.optimize import curve_fit
# import sys
import os
# import mat73
from mpy_functions import *
from datetime import datetime

def create_filename(FILENAME):
    now = datetime.now().strftime("%H_%M_%S")
    filename = FILENAME + '_' + now
    return filename

### for seperate files ###
files = sg.popup_get_file("choose all files", multiple_files=True)
files = files.split(';')
print(files)

directory = os.path.commonpath(files)
vid_list = []
for f in files:
    if os.path.splitext(f)[1] == '.npy':
        vid_list.append(f)

#%%
# directory = sg.popup_get_folder('Select Folder')
# if directory is None:
#     exit()

### for claras matlab videos ###    
# vid_list = []
# for name in os.listdir(directory):
#     f = os.path.join(directory, name)
#     f_vid = os.path.join(f, 'video.mat')
#     if os.path.isdir(f) and os.path.exists(f_vid):
#         vid_list.append(f_vid)


### for nested directories ###
# vid_list = []
# for root, dirs, files in os.walk(directory):
#     for f in files:
#         if os.path.splitext(f)[1] == '.npy': ## splits path into root and extension (.bla)
#             fullpath = os.path.join(root, f)
#             print(fullpath)
#             vid_list.append(fullpath)

### for one single directory ###
# vid_list = []
# for file in os.listdir(directory):
#     if os.path.splitext(file)[1] == '.npy':
#         fullpath = os.path.join(directory, file)
#         vid_list.append(fullpath)
        
        

#%%        
print(vid_list)
print(len(vid_list))

sn_list = []

n = 1
for filename in vid_list:
    print(f"filename: {filename}")
    # info_part = os.path.split(os.path.split(filename)[0])[1]
    info_part = os.path.splitext(os.path.split(filename)[1])[0]
    print(info_part)
    print(str(n) + '/' + str(np.size(vid_list)))
    n = n + 1
    # vidFile = load_mat(filename, 'mov1')
    vidFile = np.load(filename)
    vidFile = np.moveaxis(vidFile, [0,1,2], [2,0,1])  # for npy files! clara wrote code for mat files
    max_frames = np.shape(vidFile)[2]
    # --- Power Normalisation --- #
    vid_pn = np.sum(vidFile, (0,1))/(np.shape(vidFile)[0]*np.shape(vidFile)[1])
    vid = vidFile/vid_pn
    print(f"shape new: {np.shape(vid)}")
    # --- Spatial Noise Analysis --- #
    diff_a = vid[:,:,0]
    diff_b = vid[:,:,1]
    diff_np = noise_map(diff_a-diff_b, 'Noise Map: None')
    #shot_noise = np.std(diff_np)/np.sqrt(np.array(range(1,int(max_frames/2-10),1)))
    sn = np.array(np.std(diff_np))
    for no_frames in range(1,int(max_frames/2-10),1):
        progressbar(no_frames, int(max_frames/2-10), suffix = 'spatial noise curve')
        diff_a = diff_a + vid[:,:,no_frames]
        diff_b = diff_b - vid[:,:,no_frames] + vid[:,:,no_frames+no_frames] + vid[:,:,no_frames+no_frames+1]
        diff_np = noise_map(diff_a-diff_b, 'Noise Map: None')
        sn = np.append(sn, np.std(diff_np/(no_frames+1)))
        #  print(np.shape(sn))
    sn_list.append(sn)
    plt.plot(sn)
    #plt.plot(shot_noise)
    plt.ylabel('std')
    plt.yscale('log')
    plt.xscale('log')
    plt.xlim(1, int(max_frames/2-10))
    
    new_folder = os.path.join(directory, 'analysis')
    # path = os.path.join(filename[0:80], 'mp_scat/spatial_noise')
    make_folder(new_folder)
    new_filename =os.path.join(new_folder, info_part)
    if not os.path.exists(create_filename(new_filename) + '.npy'):
        np.save(create_filename(new_filename), sn)
    if not os.path.exists(create_filename(new_filename) + '.png'):
        plt.savefig(create_filename(new_filename))
    # fn = version + '_' + filename[81:-10]
    # if not os.path.exists(os.path.join(path, fn)+'.npy'):
    #     np.save(os.path.join(path, fn), sn)
    # if not os.path.exists(os.path.join(path, fn)+'.png'):
    #     plt.savefig(os.path.join(path, fn))
    plt.show(block=False)
    plt.pause(0.5)
    plt.close()
#%%
plt.figure(figsize=(20,16))
for sn in sn_list:
    plt.plot(sn, alpha=0.2)
# average = np.average(np.array(sn_list), axis=0)
# print(average)
# plt.plot(average, label='average', linewidth=5, alpha=0.7)
# plt.ylabel('std')
# plt.yscale('log')
# plt.xscale('log')
# plt.xlim(1, int(max_frames/2-10))
# plt.legend()   
# plt.savefig(os.path.join(new_folder, 'all_plots'))
# plt.show()

# average = np.average(np.array(sn_list), axis=0)
average = np.median(np.array(sn_list), axis=0) # less susceptible to outliers
print(np.shape(average))


plt.scatter(np.argmin(average),np.min(average), label=f"min: ({np.argmin(average)}, {np.format_float_scientific(np.min(average), precision=2)})")
plt.plot(average, label='average', linewidth=5, alpha=0.7)

plt.title(f"differential noise  ({info_part})")
plt.ylabel('std')
plt.xlabel('n of averaged frames')
plt.yscale('log')
plt.xscale('log')
plt.xlim(1, int(max_frames/2-10))
plt.legend()
plt.savefig(os.path.join(new_folder, create_filename('all_plots')))
plt.show()

#%%
differences = []
for i in range(len(sn_list)):
    difference = sn_list[i][np.argmin(average)] - np.min(average)
    print(f"video nr. {i}: {difference}")
    differences.append(difference)
x = np.arange(0, len(sn_list), 1)
plt.scatter(x, differences)
plt.title(f"stability over time ({info_part})")
plt.xlabel("n videos")
plt.ylabel("std(vid)-median(std)")
plt.savefig(os.path.join(new_folder, create_filename('time_differences')))
plt.show()