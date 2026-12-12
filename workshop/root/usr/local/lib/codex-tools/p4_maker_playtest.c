/* Drive the compiled cartridge with public game inputs. 'plan.h' contains only
 * checked numeric input rows. No game-authored executable test code is loaded. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "p4/achievements.h"
#include "p4/audio.h"
#include "p4/game.h"
#include "p4/game_save.h"
#include "p4/input.h"
#include "plan.h"

extern const p4_game_descriptor_t GAME_ENTRY;
enum { WIDTH = 768, HEIGHT = 480, STRIDE = 776, GUARD = 16, CANARY = 0x9a75 };
static uint16_t screen[2][GUARD + STRIDE * HEIGHT + GUARD];
static int rotate_surfaces;
static p4_game_surface_t surface = {
    .pixels = screen[0] + GUARD, .width = WIDTH, .height = HEIGHT, .stride_pixels = STRIDE
};
static p4_game_input_mapper_t mapper;
static p4_game_instance_t instance;
static p4_audio_mixer_t mixer;
static unsigned audio_peak;
static FILE *motion_log, *audio_log, *audio_wav;
static uint32_t wav_bytes;
/* Keep the game and mixer unmodified. The reviewer observes normal update calls
 * and 256 stereo samples, exactly one 16 ms tick at the SDK's 16 kHz rate. */
enum { TRACKED_TONES_PER_TICK = 8 };
static p4_tone_t tick_tones[TRACKED_TONES_PER_TICK];
static unsigned tick_tone_count;
static int recording_update;
static uint16_t motion_previous[192 * 120];
static unsigned motion_tick, motion_every, motion_sample;
static p4_achievement_catalog_t achievements;
static p4_game_save_memory_t saves;
static uint8_t saves_memory[P4_GAME_SAVE_MEMORY_WORKSPACE_BYTES];
#ifdef COLD_SAVE_PLAN
/* NOS 1.18 opens AUTO for the cartridge launch snapshot. Other slots still
 * use the ordinary SDK queue and ticket service during the game. */
static uint8_t cold_payload[P4_GAME_SAVE_MAX_BYTES];
static uint8_t cold_envelope[P4_GAME_SAVE_MAX_FILE_BYTES];

static bool export_cold_save(void)
{
    size_t bytes = 0, encoded = 0;
    uint32_t schema = 0, sequence = 0;
    p4_game_save_memory_process(&saves, P4_GAME_SAVE_MAX_SLOTS);
    if (!p4_game_save_memory_copy_snapshot(&saves, "AUTO", cold_payload,
            sizeof(cold_payload), &bytes, &schema, &sequence) || !bytes || !sequence) return false;
    if (p4_game_save_encode(GAME_ID, "AUTO", schema, sequence, cold_payload, bytes,
            cold_envelope, sizeof(cold_envelope), &encoded) != P4_GAME_SAVE_VALID) return false;
    FILE *file = fopen("cold-save.bin", "wb");
    if (!file) return false;
    const bool written = fwrite(cold_envelope, 1, encoded, file) == encoded;
    return fclose(file) == 0 && written;
}

static bool import_cold_save(p4_game_services_t *services)
{
    FILE *file = fopen("cold-save.bin", "rb");
    if (!file) return false;
    const size_t bytes = fread(cold_envelope, 1, sizeof(cold_envelope), file);
    const bool complete = fgetc(file) == EOF && !ferror(file);
    const int closed = fclose(file);
    p4_game_save_info_t info;
    if (!complete || closed || p4_game_save_parse(cold_envelope, bytes, GAME_ID, "AUTO", &info)
            != P4_GAME_SAVE_VALID) return false;
    const uint8_t *data = cold_envelope + info.payload_offset;
    if (!p4_game_save_memory_seed(&saves, "AUTO", info.schema_version, info.sequence,
            data, info.payload_bytes)) return false;
    services->save_data = data;
    services->save_bytes = info.payload_bytes;
    services->save_schema_version = info.schema_version;
    services->save_sequence = info.sequence;
    return true;
}
#endif

static void require(int condition, const char *message)
{
    if (!condition) {
        fprintf(stderr, "Playtest failed: %s\n", message);
        exit(EXIT_FAILURE);
    }
}

/* Optional isolated QA artifact. No microphone, resampling or host audio device:
 * these are exactly the samples already rendered by the cartridge's mixer. */
static void wav_u32(FILE *file, uint32_t value)
{
    for (unsigned byte = 0; byte < 4; ++byte)
        require(fputc((int)((value >> (byte * 8U)) & 255U), file) != EOF,
                "incomplete QA audio header");
}

static void wav_header(void)
{
    require(fseek(audio_wav, 0, SEEK_SET) == 0, "cannot finalize QA audio");
    require(fwrite("RIFF", 1, 4, audio_wav) == 4, "incomplete QA audio header");
    wav_u32(audio_wav, wav_bytes + 36U);
    require(fwrite("WAVEfmt ", 1, 8, audio_wav) == 8, "incomplete QA audio header");
    wav_u32(audio_wav, 16);
    require(fwrite("\1\0\2\0", 1, 4, audio_wav) == 4, "incomplete QA audio format");
    wav_u32(audio_wav, 16000); wav_u32(audio_wav, 64000);
    require(fwrite("\4\0\20\0data", 1, 8, audio_wav) == 8, "incomplete QA audio format");
    wav_u32(audio_wav, wav_bytes);
}

static bool observed_play_tone(void *context, const p4_tone_t *tone)
{
    const bool accepted = p4_audio_mixer_service_play_tone(context, tone);
    if (accepted && recording_update) {
        if (tick_tone_count < TRACKED_TONES_PER_TICK) tick_tones[tick_tone_count] = *tone;
        if (tick_tone_count < UINT32_MAX) ++tick_tone_count;
    }
    return accepted;
}

static void check_bounds(void)
{
    const uint16_t *lease = surface.pixels - GUARD;
    for (unsigned i = 0; i < GUARD; ++i)
        require(lease[i] == CANARY && lease[GUARD + STRIDE * HEIGHT + i] == CANARY,
                "game wrote outside the framebuffer");
    for (unsigned y = 0; y < HEIGHT; ++y)
        for (unsigned x = WIDTH; x < STRIDE; ++x)
            require(surface.pixels[y * STRIDE + x] == CANARY, "game wrote into row padding");
}

static void render(void)
{
    if (rotate_surfaces)
        surface.pixels = surface.pixels == screen[0] + GUARD ? screen[1] + GUARD : screen[0] + GUARD;
    p4_maker_layout_begin(&surface, GAME_ENTRY.title);
    require(p4_game_instance_render(&instance, &surface), "render returned an error");
    const unsigned overlap = p4_maker_layout_end();
    require(!(overlap & 1U), "game title overlaps the drawn Back control; move the title outside the top-left control area");
    require(!(overlap & 2U), "game title overlaps the drawn Start control; move the title outside the top-right control area");
    check_bounds();
}

static void save_frame(unsigned phase)
{
    char filename[32];
    snprintf(filename, sizeof(filename), "frame-%u.rgb565", phase);
    FILE *file = fopen(filename, "wb");
    require(file != NULL, "could not create checkpoint");
    for (unsigned y = 0; y < HEIGHT; ++y)
        require(fwrite(surface.pixels + y * STRIDE, sizeof(uint16_t), WIDTH, file) == WIDTH,
                "incomplete checkpoint");
    require(fclose(file) == 0, "could not finish checkpoint");
}

/* Read-only samples of actual native output. They are observations, never a
 * complexity threshold; static puzzles and changing scenes are both valid. */
static void record_motion(void)
{
    if (!motion_log) return;
    uint16_t thumbnail[192 * 120];
    uint32_t hash = UINT32_C(2166136261);
    unsigned changed = 0;
    for (unsigned y = 0; y < 120; ++y) {
        for (unsigned x = 0; x < 192; ++x) {
            const unsigned i = y * 192 + x;
            const uint16_t value = surface.pixels[y * 4 * STRIDE + x * 4];
            thumbnail[i] = value;
            if (motion_previous[i] != value) ++changed;
            hash = (hash ^ (uint32_t)value) * UINT32_C(16777619);
        }
    }
    memcpy(motion_previous, thumbnail, sizeof(thumbnail));
    ++motion_tick;
    unsigned sample = 0;
    if ((motion_tick - 1U) % motion_every == 0 && motion_sample < 48U) {
        sample = ++motion_sample;
        char filename[40];
        snprintf(filename, sizeof(filename), "motion-%u.rgb565", sample);
        FILE *file = fopen(filename, "wb");
        require(file != NULL, "missing motion capture");
        require(fwrite(thumbnail, sizeof(uint16_t), 192U * 120U, file) == 192U * 120U,
                "incomplete motion capture");
        require(fclose(file) == 0, "incomplete motion capture");
    }
    require(fprintf(motion_log, "%u,%u,%u,%u\n", motion_tick, hash, changed, sample) > 0,
            "incomplete motion observations");
}

static void add_touch(p4_physical_touch_t *touches, size_t *count, int x, int y)
{
    p4_physical_touch_t point = {
        .x = P4_INPUT_VIEWPORT_LEFT + (unsigned)x * P4_INPUT_VIEWPORT_WIDTH / 320U + 1U,
        .y = P4_INPUT_VIEWPORT_TOP + (unsigned)y * P4_INPUT_VIEWPORT_HEIGHT / 200U + 1U
    };
    for (size_t i = 0; i < *count; ++i)
        if (touches[i].x == point.x && touches[i].y == point.y) return;
    require(*count < P4_INPUT_MAX_TOUCHES, "replay requires more simultaneous fingers than the console supports");
    touches[(*count)++] = point;
}

static p4_game_result_t update(uint32_t buttons, int x, int y, int touch_only)
{
    /* Center points of the standard on-screen controls in the pinned P4 input mapper. */
    static const struct { uint32_t button; int x, y; } controls[] = {
        {P4_BUTTON_UP,46,144}, {P4_BUTTON_DOWN,46,187}, {P4_BUTTON_LEFT,20,169},
        {P4_BUTTON_RIGHT,70,169}, {P4_BUTTON_A,286,158}, {P4_BUTTON_B,240,176},
        {P4_BUTTON_START,294,12}, {P4_BUTTON_BACK,26,12}
    };
    p4_physical_touch_t touches[P4_INPUT_MAX_TOUCHES] = {0};
    size_t count = 0;
    if (x >= 0) add_touch(touches, &count, x, y);
    if (touch_only) {
        for (size_t i = 0; i < sizeof(controls) / sizeof(*controls); ++i)
            if (buttons & controls[i].button) add_touch(touches, &count, controls[i].x, controls[i].y);
        buttons = 0;
    }
    p4_game_input_t input;
    p4_game_input_mapper_update(&mapper, true, touches, count, buttons, &input);
    tick_tone_count = 0;
    recording_update = audio_log != NULL;
    p4_game_result_t result = p4_game_instance_update(&instance, &input, 16);
    recording_update = 0;
    int16_t pcm[256 * 2];
    require(p4_audio_mixer_render(&mixer, pcm, 256), "audio processing failed");
    unsigned tick_peak = 0;
    uint32_t fingerprint = UINT32_C(2166136261);
    for (size_t i = 0; i < sizeof(pcm)/sizeof(*pcm); ++i) {
        const unsigned level = (unsigned)abs((int)pcm[i]);
        if (level > tick_peak) tick_peak = level;
        if (audio_log) fingerprint = (fingerprint ^ (uint16_t)pcm[i]) * UINT32_C(16777619);
    }
    if (audio_wav) {
        uint8_t little_endian[sizeof(pcm)];
        for (size_t i = 0; i < sizeof(pcm)/sizeof(*pcm); ++i) {
            little_endian[i*2] = (uint8_t)(uint16_t)pcm[i];
            little_endian[i*2+1] = (uint8_t)((uint16_t)pcm[i] >> 8U);
        }
        require(wav_bytes <= 4U*1024U*1024U - 44U - sizeof(pcm), "QA audio exceeds bounded replay");
        require(fwrite(little_endian, 1, sizeof(little_endian), audio_wav) == sizeof(little_endian),
                "incomplete QA audio samples");
        wav_bytes += (uint32_t)sizeof(little_endian);
    }
    if (tick_peak > audio_peak) audio_peak = tick_peak;
    if (audio_log) {
        require(fprintf(audio_log, "%u,%u,%u,%u", motion_tick + 1U, tick_peak, fingerprint,
                        tick_tone_count) > 0, "incomplete audio observations");
        for (unsigned i = 0; i < tick_tone_count && i < TRACKED_TONES_PER_TICK; ++i) {
            const p4_tone_t *tone = &tick_tones[i];
            require(fprintf(audio_log, ",%u,%u,%u,%u", (unsigned)tone->frequency_hz,
                            (unsigned)tone->duration_ms, (unsigned)tone->volume_step,
                            (unsigned)tone->waveform) > 0, "incomplete tone observations");
        }
        require(fputc('\n', audio_log) != EOF, "incomplete audio tick");
    }
    p4_game_save_memory_process(&saves, P4_GAME_SAVE_MAX_SLOTS);
    return result;
}

int main(int argc, char **argv)
{
    require(argc == 2, "missing control trial");
    const int omit = atoi(argv[1]); /* -1 plays all phases; otherwise skip that phase's inputs. */
    const int quality_index = omit >= 100 ? omit - 100 : -1;
    require(quality_index < QUALITY_COUNT, "unsupported quality scenario");
    rotate_surfaces = omit == -4;
    for (unsigned n = 0; n < 2; ++n)
        for (size_t i = 0; i < sizeof(screen[n])/sizeof(screen[n][0]); ++i) screen[n][i] = CANARY;
    if (!rotate_surfaces)
        for (unsigned y = 0; y < HEIGHT; ++y)
            memset(surface.pixels + y * STRIDE, 0, WIDTH * sizeof(uint16_t));
    require(p4_game_descriptor_valid(&GAME_ENTRY) && strcmp(GAME_ENTRY.id, GAME_ID) == 0 &&
            GAME_ENTRY.launcher_id == GAME_LAUNCHER && (GAME_ENTRY.required_capabilities & P4_GAME_CAP_VIDEO_HIGH_RES),
            "compiled descriptor identity or native resolution mismatch");
    require(strcmp(GAME_ENTRY.title, GAME_TITLE) == 0, "make the C descriptor title match game.json");
    p4_audio_mixer_init(&mixer);
    p4_achievement_catalog_init(&achievements);
    require(p4_game_save_memory_init(&saves, GAME_ID, saves_memory, sizeof(saves_memory)), "save service unavailable");
    p4_game_services_t services = {
        .available_capabilities = P4_GAME_CAP_VIDEO | P4_GAME_CAP_VIDEO_HIGH_RES | P4_GAME_CAP_CONTROLS |
                                  P4_GAME_CAP_AUDIO_TONE | P4_GAME_CAP_AUDIO_STREAM | P4_GAME_CAP_SAVE,
        .game_id = GAME_ID, .audio_context = &mixer, .play_tone = observed_play_tone,
        .submit_pcm16_stereo = p4_audio_mixer_service_submit_pcm16_stereo,
        .stop_audio = p4_audio_mixer_service_stop, .achievement_context = &achievements,
        .unlock_achievement = p4_achievement_catalog_service_unlock, .save_context = &saves,
        .queue_save = p4_game_save_memory_queue, .read_save_status = p4_game_save_memory_read_status
    };
#ifdef COLD_SAVE_PLAN
    if (omit == -6) require(import_cold_save(&services), "could not restore this game's committed AUTO snapshot");
#endif
    void *state = calloc(1, GAME_ENTRY.state_bytes);
    require(state && p4_game_instance_start(&instance, &GAME_ENTRY, &services, state, GAME_ENTRY.state_bytes),
            "game did not start with the simulator's available services");
    p4_game_input_mapper_init(&mapper);
    render();
    save_frame(0);
    const step_t *steps = omit == -3 ? controller_plan : plan;
    size_t step_count = omit == -3 ? sizeof(controller_plan)/sizeof(*controller_plan) : sizeof(plan)/sizeof(*plan);
    if (quality_index >= 0) {
        steps = quality_plans[quality_index].steps;
        step_count = quality_plans[quality_index].count;
    }
#ifdef COLD_SAVE_PLAN
    if (omit == -5 || omit == -6 || omit == -7) {
        steps = omit == -5 ? cold_earn : cold_inspect;
        step_count = omit == -5 ? COLD_EARN_COUNT : COLD_INSPECT_COUNT;
    }
#endif
    if (omit == -1 || quality_index >= 0) {
        unsigned total = 0;
        for (size_t i = 0; i < step_count; ++i) total += (unsigned)steps[i].frames;
        motion_every = (total + 47U) / 48U;
        if (!motion_every) motion_every = 1;
        motion_log = fopen("motion.csv", "w");
        audio_log = fopen("audio.csv", "w");
        require(motion_log && audio_log, "missing motion or audio observations");
        const char *capture_audio = getenv("P4_MAKER_CAPTURE_AUDIO");
        if (capture_audio && strcmp(capture_audio, "1") == 0) {
            audio_wav = fopen("audio.wav", "wb");
            require(audio_wav != NULL, "cannot create QA audio");
            wav_header();
        }
    }
    for (size_t i = 0; i < step_count; ++i) {
        const step_t *step = &steps[i];
        const int skip = omit == step->phase;
        for (int n = 0; n < step->frames; ++n) {
            require(update(skip ? 0 : step->buttons, skip ? -1 : step->x, skip ? -1 : step->y, omit == -2)
                    == P4_GAME_CONTINUE, "game stopped or returned an update error before the normal Back action");
            render();
            record_motion();
        }
        if (step->checkpoint) save_frame(quality_index >= 0 ? (unsigned)step->checkpoint : (unsigned)step->phase + 1);
    }
#ifdef COLD_SAVE_PLAN
    if (omit == -6 || omit == -7) save_frame(1);
#endif
    if (motion_log) {
        require(fclose(motion_log) == 0, "incomplete motion observations");
        require(fclose(audio_log) == 0, "incomplete audio observations");
        motion_log = NULL;
        audio_log = NULL;
    }
    if (audio_wav) {
        wav_header();
        require(fclose(audio_wav) == 0, "cannot finish QA audio");
        audio_wav = NULL;
    }
    uint32_t layout_counts[3];
    p4_maker_layout_counts(layout_counts);
    FILE *layout = fopen("layout-evidence", "wb");
    require(layout != NULL, "missing title layout evidence");
    for (unsigned i = 0; i < 3; ++i)
        for (unsigned byte = 0; byte < 4; ++byte)
            require(fputc((int)((layout_counts[i] >> (byte * 8U)) & 255U), layout) != EOF,
                    "incomplete title layout evidence");
    require(fclose(layout) == 0, "incomplete title layout evidence");
    FILE *level = fopen("audio-peak", "wb");
    require(level && fputc((int)(audio_peak & 255), level) != EOF && fputc((int)(audio_peak >> 8), level) != EOF &&
            fclose(level) == 0, "missing audio evidence");
    require(update(P4_BUTTON_BACK, -1, -1, omit == -2) == P4_GAME_EXIT_TO_LAUNCHER, "Back did not return to the launcher");
    p4_game_instance_stop(&instance);
#ifdef COLD_SAVE_PLAN
    if (omit == -5) require(export_cold_save(),
        "Cold launch: no committed AUTO snapshot. Earn the promised progress with ordinary inputs and queue it to AUTO.");
#endif
    check_bounds();
    free(state);
    FILE *record = fopen("finished", "w");
    require(record != NULL && fputs("back and stop passed\n", record) >= 0 && fclose(record) == 0,
            "missing shutdown evidence");
    return 0;
}
