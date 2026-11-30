from imswitch.imcommon.framework import Signal, SignalInterface
from imswitch.imcommon.model import initLogger
import serial

class DDSManager:

    def __init__(self, setupInfo):
        self.__logger = initLogger(self)
        self.setupInfo = setupInfo
        self.com = setupInfo.comPort

        try: 
            self.serialConnection = serial.Serial(self.com, baudrate=115200, timeout=1)
        except serial.SerialException as e:
            self.serialConnection = None
            self.__logger.error(f"Error occurred while initializing DDS serial connecton: {e}")

        if self.serialConnection is not None: 
            self.__logger.info(f"Successfully connected to DDS on COM port {self.com}.")
            for i in range(4):
                reply = self.setAmplitude(channel=i, amplitude='0')
                #self.__logger.info(f"test reply for channel {i}: {reply}")
        
        """
        On startup, channels need to be zeroed.
        Communication happens via serial interface. 
        
        """ 

    def sendCommand(self, command):
        self.serialConnection.reset_input_buffer()
        self.serialConnection.write((command + "\r\n").encode("ascii"))

        reply = self.serialConnection.read_until("OK").decode("ascii", errors="replace").strip()

        if reply.endswith("OK"):
            return reply

        if reply[-2] == "?":
            self.__logger.error(f"Command {command} returned error code {reply[-2:]}")

        #reply = self.serialConnection.readline().decode("ascii", errors="replace").strip()
        return None

    def query(self):
        command = "Q"
        return self.sendCommand(command)

    def save(self):
        command = "S"
        return self.sendCommand(command)

    def clear(self):
        command = "CLR"
        return self.sendCommand(command)

    def setAmplitude(self, channel, amplitude):
        command = f"V{channel} {amplitude}"
        return self.sendCommand(command)

    def setPhase(self, channel, phase):
        command = f"P{channel} {phase}"
        return self.sendCommand(command)

    def setFrequency(self, channel, frequency):
        command = f"F{channel} {frequency}"
        return self.sendCommand(command)







