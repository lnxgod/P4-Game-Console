#!/bin/bash
set -eu
project=$1
build=$2
jobs=$3
output=$4
# The pinned ESP-IDF uses the selected interpreter for esptool and CMake.
cmake -G Ninja -S "$project" -B "$build" -DIDF_TARGET=esp32 \
    -DSDKCONFIG="$build/sdkconfig" -DPYTHON_DEPS_CHECKED=1
cmake --build "$build" --parallel "$jobs"
(cd "$build" && python -m esptool --chip esp32 merge_bin -o "$output" @flash_args)
