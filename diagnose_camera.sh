#!/bin/bash
# Camera diagnostic script for Raspberry Pi
# Run this on your Pi to help diagnose camera issues

echo "=== Camera Diagnostics ==="
echo ""

echo "1. Checking if libcamera-apps package is installed..."
dpkg -l | grep libcamera-apps || echo "  ❌ libcamera-apps not found in package list"
echo ""

echo "2. Checking for libcamera-still command..."
if command -v libcamera-still &> /dev/null; then
    echo "  ✅ libcamera-still found at: $(which libcamera-still)"
else
    echo "  ❌ libcamera-still not in PATH"
fi

echo "3. Checking for rpicam-still command (alternative name)..."
if command -v rpicam-still &> /dev/null; then
    echo "  ✅ rpicam-still found at: $(which rpicam-still)"
else
    echo "  ❌ rpicam-still not in PATH"
fi

echo "4. Checking common installation paths..."
for path in /usr/bin/libcamera-still /usr/local/bin/libcamera-still /opt/vc/bin/libcamera-still; do
    if [ -f "$path" ]; then
        echo "  ✅ Found at: $path"
    fi
done

echo "5. Checking camera hardware..."
if command -v vcgencmd &> /dev/null; then
    vcgencmd get_camera
else
    echo "  ⚠️  vcgencmd not available"
fi

echo ""
echo "6. Testing libcamera-still directly..."
if libcamera-still --help &> /dev/null; then
    echo "  ✅ libcamera-still works!"
elif rpicam-still --help &> /dev/null; then
    echo "  ✅ rpicam-still works (use this instead)"
else
    echo "  ❌ Neither command works"
fi

echo ""
echo "=== Diagnostic Complete ==="

