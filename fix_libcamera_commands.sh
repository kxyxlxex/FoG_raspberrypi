#!/bin/bash
# Script to create symlinks from rpicam-* to libcamera-* if needed
# Run this on your Raspberry Pi if libcamera-* commands are not found

echo "=== Fixing libcamera command names ==="
echo ""

# Check what commands are available
if command -v rpicam-still &> /dev/null; then
    echo "✅ rpicam-still found"
    RPICAM_STILL=$(which rpicam-still)
else
    echo "❌ rpicam-still not found"
    exit 1
fi

if command -v rpicam-vid &> /dev/null; then
    echo "✅ rpicam-vid found"
    RPICAM_VID=$(which rpicam-vid)
else
    echo "❌ rpicam-vid not found"
    exit 1
fi

if command -v rpicam-hello &> /dev/null; then
    echo "✅ rpicam-hello found"
    RPICAM_HELLO=$(which rpicam-hello)
else
    echo "❌ rpicam-hello not found"
    exit 1
fi

echo ""
echo "Creating symlinks in /usr/local/bin (requires sudo)..."
echo ""

# Create symlinks
sudo ln -sf "$RPICAM_STILL" /usr/local/bin/libcamera-still
sudo ln -sf "$RPICAM_VID" /usr/local/bin/libcamera-vid
sudo ln -sf "$RPICAM_HELLO" /usr/local/bin/libcamera-hello

echo "✅ Created symlinks:"
echo "   libcamera-still -> $RPICAM_STILL"
echo "   libcamera-vid -> $RPICAM_VID"
echo "   libcamera-hello -> $RPICAM_HELLO"
echo ""
echo "Testing symlinks..."
if libcamera-still --help &> /dev/null; then
    echo "✅ libcamera-still works!"
else
    echo "❌ libcamera-still symlink failed"
fi

if libcamera-vid --help &> /dev/null; then
    echo "✅ libcamera-vid works!"
else
    echo "❌ libcamera-vid symlink failed"
fi

if libcamera-hello --help &> /dev/null; then
    echo "✅ libcamera-hello works!"
else
    echo "❌ libcamera-hello symlink failed"
fi

echo ""
echo "=== Done ==="
echo "You can now use libcamera-* commands"

