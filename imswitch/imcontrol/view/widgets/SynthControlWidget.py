from .basewidgets import Widget
from qtpy import QtWidgets, QtCore
from imswitch.imcontrol.view import guitools as guitools
import imslib

class SynthControlWidget(Widget):
    sigStartPlayerClicked = QtCore.Signal(bool)
    sigStopPlayerClicked = QtCore.Signal(bool)
    sigDownloadClicked = QtCore.Signal(bool)
    sigRepeatOptionChanged = QtCore.Signal(int)
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        #main layout
        self.setLayout(QtWidgets.QGridLayout())

        #ImagePlayer Config group
        self.imPlayerGroup = QtWidgets.QGroupBox("Image Player Configuration")
        imPlayerLayout = QtWidgets.QGridLayout()

        self.clockRateLabel = QtWidgets.QLabel("Clock (kHz)")
        self.clockRateLabel.setToolTip("Clock rate, 1-5000 kHz")
        self.clockRateEdit = QtWidgets.QSpinBox()
        self.clockRateEdit.setRange(1, 5000)
        self.clockRateEdit.setValue(100)

        self.downloadButton = guitools.BetterPushButton("Download images")

        self.triggerRadioButtonCon = QtWidgets.QRadioButton("Continuous")
        self.triggerRadioButtonCon.setToolTip("Continuous trigger")
        self.triggerRadioButtonExt = QtWidgets.QRadioButton("External")
        self.triggerRadioButtonExt.setToolTip("External trigger")
        self.triggerRadioButtonExt.setChecked(True)

        self.repeatOptions = QtWidgets.QComboBox()
        self.repeatOptions.addItem("No Repeats")
        self.repeatOptions.addItem("Programmed Repeats")
        self.repeatOptions.addItem("Repeat Forever")

        self.programmedRepeats = QtWidgets.QSpinBox()
        self.programmedRepeats.setMinimum(0)
        self.programmedRepeats.setValue(0)
        self.programmedRepeats.setEnabled(False)

        self.imageTable = QtWidgets.QTableWidget(1,4)
        self.imageTable.setMinimumHeight(120)
        self.imageTable.horizontalHeader().setStretchLastSection(True)

        self.currentImageLabel = QtWidgets.QLabel("Image:")
        self.currentImageLabel.setToolTip("Currently selected image")
        self.currentImage = QtWidgets.QComboBox()

        self.startButton = guitools.BetterPushButton("Start playback")
        self.startButton.setCheckable(True)
        self.stopButton = guitools.BetterPushButton("Stop playback")


        imPlayerLayout.addWidget(self.clockRateLabel, 0, 0, 1, 1)
        imPlayerLayout.addWidget(self.clockRateEdit, 0, 1, 1, 1)

        imPlayerLayout.addWidget(self.triggerRadioButtonCon, 1, 0, 1, 1)
        imPlayerLayout.addWidget(self.triggerRadioButtonExt, 1, 1, 1, 1)

        imPlayerLayout.addWidget(self.downloadButton, 2, 0, 1, 2)

        imPlayerLayout.addWidget(self.currentImageLabel, 3, 0, 1, 1)
        imPlayerLayout.addWidget(self.currentImage, 3, 1, 1, 1)
        imPlayerLayout.addWidget(self.repeatOptions, 3, 2, 1, 1)
        imPlayerLayout.addWidget(self.programmedRepeats, 3, 3, 1, 1)

        imPlayerLayout.addWidget(self.startButton, 4, 0, 1, 2)
        imPlayerLayout.addWidget(self.stopButton, 4, 2, 1, 2)

        # Table of the loaded images below the controls, with the full width
        imPlayerLayout.addWidget(self.imageTable, 5, 0, 1, 4)
        imPlayerLayout.setRowStretch(5, 1)

        #Add signals
        self.repeatOptions.currentIndexChanged.connect(self.sigRepeatOptionChanged)
        self.startButton.clicked.connect(self.sigStartPlayerClicked)
        self.stopButton.clicked.connect(self.sigStopPlayerClicked)
        self.downloadButton.clicked.connect(self.sigDownloadClicked)

        self.imPlayerGroup.setLayout(imPlayerLayout)
        self.layout().addWidget(self.imPlayerGroup)


    def setImageTable(self, imageTableInfo):
        """ Shows the image table of the synthesizer; the image list is rebuilt (not appended),
        each entry stores the image ID, so the selection always matches the table. """
        rows = len(imageTableInfo)
        cols = 3
        self.imageTable.clearContents()
        self.currentImage.clear()
        self.imageTable.setRowCount(rows)
        self.imageTable.setColumnCount(cols)
        self.imageTable.setHorizontalHeaderLabels(["ID", "Image Points", "Name"])
        for i in range(rows):
            c1 = QtWidgets.QTableWidgetItem(imageTableInfo[i][0])
            c2 = QtWidgets.QTableWidgetItem(imageTableInfo[i][1])
            c3 = QtWidgets.QTableWidgetItem(imageTableInfo[i][2])
            self.imageTable.setItem(i,0,c1)
            self.imageTable.setItem(i,1,c2)
            self.imageTable.setItem(i,2,c3)
            self.currentImage.addItem(
                f"ID: {imageTableInfo[i][0]} ({imageTableInfo[i][2].strip()}, "
                f"{imageTableInfo[i][1]} pts)", int(imageTableInfo[i][0]))

    def enableRepeatSpinBox(self, enable):
        self.programmedRepeats.setEnabled(enable)

    def getConfig(self):
        config = {
            "clockrate": imslib.kHz(self.clockRateEdit.value()),
            "repeats": self.programmedRepeats.value(),
            "imageID": (self.currentImage.currentData()
                        if self.currentImage.currentData() is not None
                        else self.currentImage.currentIndex())
        }

        option_idx = self.repeatOptions.currentIndex()
        if option_idx == 0:
            config.update({"repeatOption": imslib.ImageRepeats_NONE})
        elif option_idx == 1:
            config.update({"repeatOption": imslib.ImageRepeats_PROGRAM})
        elif option_idx == 2:
            config.update({"repeatOption": imslib.ImageRepeats_FOREVER})

        if self.triggerRadioButtonExt.isChecked():
            config.update({"trigger": imslib.ImageTrigger.EXTERNAL})
        else:
            config.update({"trigger": imslib.ImageTrigger.CONTINUOUS})

        return config

    def isPlaying(self):
        return self.startButton.isChecked()

    def stopClicked(self):
        self.startButton.setChecked(False)

    def setConfig(self, clockrate, trigger, repeatID):

        self.clockRateEdit.setValue(clockrate)

        if trigger == "external":
            self.triggerRadioButtonExt.setChecked(True)
        else:
            self.triggerRadioButtonCon.setChecked(True)

        self.repeatOptions.setCurrentIndex(repeatID)
