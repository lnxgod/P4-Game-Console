#!/usr/bin/env python3
"""Replay the owned Core2 source with a full draw on every update. Host only."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

# Use the station's bounded replay parser and source hash. A source checkout
# has the same layout under root/usr as the installed stock skill under /usr.
here = Path(__file__).resolve()
usr = next((p for p in here.parents if p.name == 'usr' and
            (p/'local/lib/codex-tools/capture.py').is_file()), Path('/usr'))
sys.path.insert(0, str(usr/'local/lib/codex-tools'))
import capture
import core2_mission

SUPPORT = usr/'share/codex-desktop/core2-faces/support'

# Exercise the same two callbacks as the SDK, with no window, USB, audio
# device or mission state. Keep the extra test buffers out of the firmware.
DRIVER = r"""
#include "core2_game.hpp"
#include <array>
#include <chrono>
#include <cstdio>
#include <fstream>
#include <string>
#include <vector>

using namespace core2;
constexpr int pixels = width * height;
using Frame = std::array<uint16_t, pixels + 2 * width>;
static Frame first, second, previous;

bool paint(Frame& frame, uint16_t fill) {
    Canvas canvas{frame.data() + width};
    game_draw(canvas);
    auto intact = [fill](uint16_t p){return p == fill;};
    return std::all_of(frame.begin(), frame.begin()+width, intact) &&
           std::all_of(frame.end()-width, frame.end(), intact);
}

int main(int argc, char**) {
    using namespace std::chrono;
    const bool snapshots = argc > 1;
    std::ofstream stats("stats");
    unsigned elapsed=0, frames=0, still=0, longest=0, tones=0, index=0;
    std::vector<long long> costs;
    uint8_t held=0;
    game_reset();
    unsigned dt, mask, mark;
    while (std::scanf("%u%u%u", &dt, &mask, &mark) == 3) {
        first.fill(0);
        second.fill(0xffff);
        const auto start = steady_clock::now();
        if (dt) {
            const uint8_t pressed = uint8_t(mask & ~held);
            held = uint8_t(mask);
            if (game_update({held, pressed, dt})) ++tones;
            elapsed += dt;
            ++frames;
        }
        // The stock capture runner skips game_draw between snapshots. A
        // later frame must not depend on how often game_draw was called.
        if (snapshots && !mark) continue;
        const bool inside = paint(first, 0);
        const auto cost = duration_cast<nanoseconds>(steady_clock::now() - start).count();
        if (!inside || (!snapshots && !paint(second, 0xffff))) {
            std::fprintf(stderr, "Canvas guard overwritten at %u ms\n", elapsed);
            return 1;
        }
        const auto begin = first.begin()+width, end = begin+pixels;
        const auto diff = snapshots ? end : std::mismatch(begin, end, second.begin()+width).first;
        if (diff != end) {
            const int i = int(diff-begin);
            std::fprintf(stderr, "Incomplete or stateful draw at %u ms, pixel (%d,%d)\n",
                         elapsed, i%width, i/width);
            return 1;
        }
        if (dt) {
            costs.push_back(cost);
            still = (first == previous) ? still+dt : 0;
            longest = std::max(longest, still);
        }
        previous = first;
        if (mark) {
            std::ofstream image(std::to_string(index++), std::ios::binary);
            image.write(reinterpret_cast<const char*>(first.data()+width), pixels*sizeof(uint16_t));
            image.close();
            if (!image) return 2;
            stats << elapsed << ' ' << longest << ' ' << tones << '\n';
            longest = still = tones = 0;
        }
    }
    if (snapshots) return 0;
    if (!frames) return 2;
    std::sort(costs.begin(), costs.end());
    stats << frames << ' ' << costs[(frames*95-1)/100] << ' ' << costs.back() << '\n';
    return stats.good() ? 0 : 2;
}
"""


def timeline(steps, uneven):
    # Keep absolute input and capture times fixed. Split only within a step.
    pattern = (7, 41, 19, 33, 100)
    index = 0
    yield '0 0 0'  # Initial render before polling the pad.
    for step in steps:
        if not step['frames']:
            yield '0 0 1'
            continue
        mask = sum(capture.BUTTONS[b] for b in step['buttons'])
        remaining = step['frames'] * step['dtMs']
        while remaining:
            dt = min(pattern[index % len(pattern)], remaining) if uneven else step['dtMs']
            index += 1
            remaining -= dt
            yield f"{dt} {mask} {int(not remaining and bool(step['capture']))}"


def review(game, replay):
    steps = capture.load_replay(replay)['steps']
    if any(s.get('touch') is not None for s in steps) or not any(s['frames'] for s in steps):
        raise ValueError('Include at least one timed step and use only FACES buttons.')
    labels = [s['capture'] for s in steps if s['capture']]
    game = game.resolve(strict=True)
    digest = core2_mission.source_hash(game)
    result = dict(sourceHash=digest, deviceTested=False, size=[320, 240])
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        exe = root/'review'
        subprocess.run(['c++', '-std=c++17', '-O2', '-I'+str(SUPPORT),
                        str(game/'core2/main/game.cpp'), '-x', 'c++', '-', '-o', str(exe)],
                       cwd=root, input=DRIVER, text=True, timeout=60, check=True)
        for mode in ('original', 'snapshots', 'uneven'):
            folder = root/mode
            folder.mkdir()
            script = '\n'.join(timeline(steps, mode == 'uneven'))
            command = [exe, '--snapshots'] if mode == 'snapshots' else [exe]
            subprocess.run(command, input=script, text=True, cwd=folder, timeout=45,
                           preexec_fn=capture.native_limits, check=True)
            if mode == 'snapshots':
                for i, label in enumerate(labels):
                    if (root/'original'/str(i)).read_bytes() != (folder/str(i)).read_bytes():
                        raise ValueError('Frame depends on how often game_draw runs at '+label)
                result['snapshotsMatched'] = len(labels)
                continue
            rows = (folder/'stats').read_text().splitlines()
            if len(rows) != len(labels) + 1:
                raise ValueError('Motion review did not finish the full route.')
            frames, p95, peak = map(int, rows.pop().split())
            intervals = {}
            for label, row in zip(labels, rows, strict=True):
                elapsed, still, tones = map(int, row.split())
                intervals[label] = dict(atMs=elapsed, longestUnchangedMs=still, toneTriggers=tones)
            result[mode] = dict(frames=frames, hostWorkUsP95=p95/1000,
                                hostWorkUsMax=peak/1000, intervals=intervals)
        result['differentFrames'] = [
            label for i, label in enumerate(labels)
            if (root/'original'/str(i)).read_bytes() != (root/'uneven'/str(i)).read_bytes()]
    if core2_mission.source_hash(game) != digest:
        raise ValueError('Game changed during motion review. Review the final source again.')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('game', type=Path, help='Owned game directory containing core2/main/game.cpp')
    parser.add_argument('replay', type=Path, help='Same JSON as workshop-mission capture --replay')
    args = parser.parse_args()
    try:
        print(json.dumps(review(args.game, args.replay), indent=2))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
