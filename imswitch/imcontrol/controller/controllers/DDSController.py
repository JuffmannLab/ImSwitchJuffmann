from imswitch.imcommon.model import initLogger
from ..basecontrollers import ImConWidgetController


class DDSController(ImConWidgetController):
    """"Linked to DDSWidget."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.__logger = initLogger(self)

        self._widget.sigSetClicked.connect(self.setChannels)
        self._widget.sigTableCommandClicked.connect(self.sendTableCommand)
        self._widget.sigAddRowClicked.connect(self.addRow)
        self._widget.sigActivateRowsClicked.connect(self.activateRows)
        self._widget.sigDisplayTableClicked.connect(self.displayTable)


    def setChannels(self):
        paramsToSet = {}
        for i in range(0, 4):
            if self._widget.isActive(i):
                currentParams = [self._widget.getFreq(i), self._widget.getPhase(i), self._widget.getAmplitude(i)]
                paramsToSet.update({i: currentParams})

        if len(paramsToSet) != 0:
            for k in paramsToSet.keys():
                self._master.DDSManager.setFrequency(k, paramsToSet[k][0])
                self._master.DDSManager.setPhase(k, paramsToSet[k][1])
                self._master.DDSManager.setAmplitude(k, paramsToSet[k][2])

    def sendTableCommand(self):
        command = self._widget.getTableCommand()
        self._master.DDSManager.sendCommand(command)

    def addRow(self):
        rowData = self._widget.getRowData()
        command = f"T {rowData}"
        self._master.DDSManager.sendCommand(command)

    def activateRows(self):
        start, end = self._widget.getDisplayRange()
        command = f"TRNG {start} {end}"
        self._master.DDSManager.sendCommand(command)

    def displayTable(self):
        start, end = self._widget.getDisplayRange()
        command = f"D {start} {end}"
        response = self._master.DDSManager.sendCommand(command)
        print(response)


