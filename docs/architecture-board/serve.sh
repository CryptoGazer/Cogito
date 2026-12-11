#!/bin/sh
cd "$(dirname "$0")"
echo http://127.0.0.1:8000
python3 -m http.server 8000
