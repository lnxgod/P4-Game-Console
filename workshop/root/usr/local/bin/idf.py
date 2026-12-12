#!/bin/bash
exec /usr/local/bin/idf-env "${IDF_PATH:-/opt/esp/esp-idf}/tools/idf.py" "$@"
