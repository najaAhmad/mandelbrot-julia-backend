#!/bin/bash
# Start Julia server in background
julia --project=. julia_server.jl &
SERVER_PID=$!

# Ensure server is killed when the script exits
trap "kill $SERVER_PID 2>/dev/null" EXIT

# Give server time to bind
sleep 2

# Start Python GUI using Pixi
pixi run python gui.py

# After GUI exits, kill the server
kill $SERVER_PID