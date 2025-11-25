#!/usr/bin/env python3
"""Test script to debug camera command detection on Raspberry Pi"""
import subprocess
from pathlib import Path

def find_libcamera_command(cmd_name):
    """Find libcamera command in common locations"""
    print(f"\n=== Testing {cmd_name} ===")
    
    # Try running directly first (most reliable)
    print("1. Testing direct execution...")
    try:
        test_result = subprocess.run([cmd_name, "--help"], capture_output=True, timeout=2)
        if test_result.returncode in [0, 1]:
            print(f"   ✅ SUCCESS: {cmd_name} works via direct execution")
            return cmd_name
        else:
            print(f"   ❌ Failed: return code {test_result.returncode}")
    except FileNotFoundError:
        print(f"   ❌ FileNotFoundError: {cmd_name} not found")
    except Exception as e:
        print(f"   ❌ Error: {e}")
    
    # Try which
    print("2. Testing 'which' command...")
    try:
        result = subprocess.run(["which", cmd_name], capture_output=True, text=True, timeout=1)
        if result.returncode == 0 and result.stdout.strip():
            found_path = result.stdout.strip()
            print(f"   ✅ SUCCESS: Found via which: {found_path}")
            return found_path
        else:
            print(f"   ❌ which returned: {result.returncode}, stdout: {result.stdout.strip()}")
    except Exception as e:
        print(f"   ❌ Error: {e}")
    
    # Try common paths
    print("3. Testing common paths...")
    common_paths = ["/usr/bin/", "/usr/local/bin/", "/opt/vc/bin/"]
    for path in common_paths:
        full_path = path + cmd_name
        if Path(full_path).exists():
            print(f"   ✅ SUCCESS: Found at: {full_path}")
            return full_path
        else:
            print(f"   ❌ Not found at: {full_path}")
    
    # Try to find via dpkg
    print("4. Testing dpkg package files...")
    try:
        result = subprocess.run(["dpkg", "-L", "libcamera-apps"], capture_output=True, text=True, timeout=2)
        if result.returncode == 0:
            found = False
            for line in result.stdout.split('\n'):
                if cmd_name in line and ('/bin/' in line or '/usr/bin/' in line):
                    if Path(line.strip()).exists():
                        print(f"   ✅ SUCCESS: Found via dpkg: {line.strip()}")
                        return line.strip()
                    else:
                        print(f"   ⚠️  Listed in package but file missing: {line.strip()}")
            if not found:
                print(f"   ❌ {cmd_name} not found in package file list")
        else:
            print(f"   ❌ dpkg failed: {result.returncode}")
    except Exception as e:
        print(f"   ❌ Error: {e}")
    
    print(f"   ❌ FAILED: Could not find {cmd_name} anywhere")
    return None

if __name__ == "__main__":
    print("=" * 60)
    print("Camera Command Detection Test")
    print("=" * 60)
    
    # Test libcamera-still
    result1 = find_libcamera_command("libcamera-still")
    
    # Test libcamera-hello
    result2 = find_libcamera_command("libcamera-hello")
    
    # Test libcamera-vid
    result3 = find_libcamera_command("libcamera-vid")
    
    print("\n" + "=" * 60)
    print("Summary:")
    print(f"  libcamera-still: {'✅ Found' if result1 else '❌ Not found'}")
    print(f"  libcamera-hello: {'✅ Found' if result2 else '❌ Not found'}")
    print(f"  libcamera-vid:   {'✅ Found' if result3 else '❌ Not found'}")
    print("=" * 60)
    
    # Check package status
    print("\nChecking libcamera-apps package status...")
    try:
        result = subprocess.run(["dpkg", "-l", "libcamera-apps"], capture_output=True, text=True, timeout=2)
        if "libcamera-apps" in result.stdout:
            print("✅ libcamera-apps package is installed")
            print("\nPackage files (first 20):")
            pkg_files = subprocess.run(["dpkg", "-L", "libcamera-apps"], capture_output=True, text=True, timeout=2)
            for line in pkg_files.stdout.split('\n')[:20]:
                if line.strip():
                    print(f"  {line}")
        else:
            print("❌ libcamera-apps package not found")
    except Exception as e:
        print(f"❌ Error checking package: {e}")

