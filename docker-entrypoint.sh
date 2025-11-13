#!/bin/bash
# Docker entrypoint script for gracenote-xmltv

set -e

# Create directories if they don't exist
# mkdir -p /config
# mkdir -p /output

# Change to app directory
cd /app

# Update config.json location to use mounted volume
if [ ! -f /config/config.json ] && [ -f config.json ]; then
    mv config.json /config/config.json
fi

# Symlink config to /config if not in place
if [ ! -L config.json ]; then
    rm -f config.json
    ln -s /config/config.json config.json 2>/dev/null || true
fi

# Handle config.json not existing yet
if [ ! -f /config/config.json ]; then
    # For configure command, create empty placeholder
    if [ "$1" = "configure" ]; then
        touch /config/config.json
        ln -s /config/config.json config.json 2>/dev/null || true
    fi
fi

# Run the application
python main.py "$@"
