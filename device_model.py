import asyncio
import bleak


class DeviceModel:
    def __init__(self, deviceName, BLEDevice, callback_method, connection_callback=None):
        self.deviceName = deviceName
        self.BLEDevice = BLEDevice
        self.client = None
        self.writer_characteristic = None
        self.isOpen = False
        self.callback_method = callback_method
        self.connection_callback = connection_callback
        self.deviceData = {}
        self.sendDataTh_task = None
        self.TempBytes = []

    def set(self, key, value):
        self.deviceData[key] = value

    def get(self, key):
        return self.deviceData.get(key)

    def remove(self, key):
        if key in self.deviceData:
            del self.deviceData[key]

    async def openDevice(self):
        print("Opening device...")
        target_service_uuid = "0000ffe5-0000-1000-8000-00805f9a34fb"
        target_characteristic_uuid_read = "0000ffe4-0000-1000-8000-00805f9a34fb"
        target_characteristic_uuid_write = "0000ffe9-0000-1000-8000-00805f9a34fb"
        
        async with bleak.BleakClient(self.BLEDevice, timeout=15) as client:
            self.client = client
            self.isOpen = True
            notify_characteristic = None

            for service in client.services:
                if service.uuid == target_service_uuid:
                    for characteristic in service.characteristics:
                        if characteristic.uuid == target_characteristic_uuid_read:
                            notify_characteristic = characteristic
                        if characteristic.uuid == target_characteristic_uuid_write:
                            self.writer_characteristic = characteristic
                    if notify_characteristic:
                        break

            if self.writer_characteristic:
                await asyncio.sleep(3)
                self.sendDataTh_task = asyncio.create_task(self.sendDataTh())

            if notify_characteristic:
                await client.start_notify(notify_characteristic.uuid, self.onDataReceived)
                if self.connection_callback:
                    self.connection_callback(True, "Device connected successfully")

                try:
                    while self.isOpen:
                        await asyncio.sleep(1)
                except asyncio.CancelledError:
                    self.isOpen = False
                finally:
                    if self.sendDataTh_task and not self.sendDataTh_task.done():
                        self.sendDataTh_task.cancel()
                        try:
                            await self.sendDataTh_task
                        except asyncio.CancelledError:
                            pass
                    
                    try:
                        if notify_characteristic and client.is_connected:
                            await client.stop_notify(notify_characteristic.uuid)
                    except Exception as e:
                        print(f"Error stopping notifications: {e}")

    def closeDevice(self):
        self.isOpen = False

    async def sendDataTh(self):
        try:
            while self.isOpen:
                await self.readReg(0x3A)
                await asyncio.sleep(0.1)
                await self.readReg(0x51)
                await asyncio.sleep(0.1)
        except asyncio.CancelledError:
            print("sendDataTh task cancelled")
            raise
        except Exception as e:
            print(f"Error in sendDataTh: {e}")
            raise

    def onDataReceived(self, sender, data):
        tempdata = bytes.fromhex(data.hex())
        for var in tempdata:
            self.TempBytes.append(var)
            if len(self.TempBytes) == 1 and self.TempBytes[0] != 0x55:
                del self.TempBytes[0]
                continue
            if len(self.TempBytes) == 2 and (self.TempBytes[1] != 0x61 and self.TempBytes[1] != 0x71):
                del self.TempBytes[0]
                continue
            if len(self.TempBytes) == 20:
                self.processData(self.TempBytes)
                self.TempBytes.clear()

    def processData(self, Bytes):
        if Bytes[1] == 0x61:
            Ax = self.getSignInt16(Bytes[3] << 8 | Bytes[2]) / 32768 * 16
            Ay = self.getSignInt16(Bytes[5] << 8 | Bytes[4]) / 32768 * 16
            Az = self.getSignInt16(Bytes[7] << 8 | Bytes[6]) / 32768 * 16
            Gx = self.getSignInt16(Bytes[9] << 8 | Bytes[8]) / 32768 * 2000
            Gy = self.getSignInt16(Bytes[11] << 8 | Bytes[10]) / 32768 * 2000
            Gz = self.getSignInt16(Bytes[13] << 8 | Bytes[12]) / 32768 * 2000
            AngX = self.getSignInt16(Bytes[15] << 8 | Bytes[14]) / 32768 * 180
            AngY = self.getSignInt16(Bytes[17] << 8 | Bytes[16]) / 32768 * 180
            AngZ = self.getSignInt16(Bytes[19] << 8 | Bytes[18]) / 32768 * 180
            self.set("AccX", round(Ax, 3))
            self.set("AccY", round(Ay, 3))
            self.set("AccZ", round(Az, 3))
            self.set("AsX", round(Gx, 3))
            self.set("AsY", round(Gy, 3))
            self.set("AsZ", round(Gz, 3))
            self.set("AngX", round(AngX, 3))
            self.set("AngY", round(AngY, 3))
            self.set("AngZ", round(AngZ, 3))
            self.callback_method(self)
        else:
            if Bytes[2] == 0x3A:
                Hx = self.getSignInt16(Bytes[5] << 8 | Bytes[4]) / 120
                Hy = self.getSignInt16(Bytes[7] << 8 | Bytes[6]) / 120
                Hz = self.getSignInt16(Bytes[9] << 8 | Bytes[8]) / 120
                self.set("HX", round(Hx, 3))
                self.set("HY", round(Hy, 3))
                self.set("HZ", round(Hz, 3))
            elif Bytes[2] == 0x51:
                Q0 = self.getSignInt16(Bytes[5] << 8 | Bytes[4]) / 32768
                Q1 = self.getSignInt16(Bytes[7] << 8 | Bytes[6]) / 32768
                Q2 = self.getSignInt16(Bytes[9] << 8 | Bytes[8]) / 32768
                Q3 = self.getSignInt16(Bytes[11] << 8 | Bytes[10]) / 32768
                self.set("Q0", round(Q0, 5))
                self.set("Q1", round(Q1, 5))
                self.set("Q2", round(Q2, 5))
                self.set("Q3", round(Q3, 5))

    @staticmethod
    def getSignInt16(num):
        if num >= pow(2, 15):
            num -= pow(2, 16)
        return num

    async def sendData(self, data):
        try:
            if self.client.is_connected and self.writer_characteristic is not None:
                await self.client.write_gatt_char(self.writer_characteristic.uuid, bytes(data))
        except Exception as ex:
            print(ex)

    async def readReg(self, regAddr):
        await self.sendData(self.get_readBytes(regAddr))

    async def writeReg(self, regAddr, sValue):
        await self.unlock()
        await asyncio.sleep(0.1)
        await self.sendData(self.get_writeBytes(regAddr, sValue))
        await asyncio.sleep(0.1)
        await self.save()

    @staticmethod
    def get_readBytes(regAddr):
        return [0xff, 0xaa, 0x27, regAddr, 0]

    @staticmethod
    def get_writeBytes(regAddr, rValue):
        return [0xff, 0xaa, regAddr, rValue & 0xff, rValue >> 8]

    async def unlock(self):
        await self.sendData(self.get_writeBytes(0x69, 0xb588))

    async def save(self):
        await self.sendData(self.get_writeBytes(0x00, 0x0000))

