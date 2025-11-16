#!/usr/bin/env python3
"""
Quick test script to verify BLE scanning works
Run this to test if your system can scan for BLE devices
"""
import asyncio
import bleak

async def test_scan():
    print("Testing BLE scanning...")
    print("Make sure your WiT IMU is powered on and nearby")
    print("Scanning for 10 seconds...\n")
    
    try:
        devices = await bleak.BleakScanner.discover(timeout=10.0)
        print(f"\nScan complete! Found {len(devices)} devices:\n")
        
        if len(devices) == 0:
            print("No devices found. Check:")
            print("1. Bluetooth is enabled")
            print("2. WiT IMU is powered on")
            print("3. Device is in range")
            return
        
        wit_devices = []
        for d in devices:
            name = d.name or "Unknown"
            print(f"  - {name} ({d.address})")
            name_upper = name.upper()
            if "WT" in name_upper or "BWT901" in name_upper or "WIT" in name_upper:
                wit_devices.append(d)
        
        if wit_devices:
            print(f"\n✓ Found {len(wit_devices)} WiT IMU device(s):")
            for d in wit_devices:
                print(f"  → {d.name or d.address} ({d.address})")
        else:
            print("\n✗ No WiT IMU devices found")
            print("   (Devices with 'WT', 'BWT901', or 'WIT' in the name)")
        
    except Exception as e:
        print(f"\n✗ Error during scan: {e}")
        import traceback
        traceback.print_exc()
        print("\nTroubleshooting:")
        print("1. On macOS: Grant Bluetooth permissions to Terminal/Python")
        print("2. On Linux: Run with sudo or add user to bluetooth group")
        print("3. Check if Bluetooth is enabled")

if __name__ == '__main__':
    asyncio.run(test_scan())

