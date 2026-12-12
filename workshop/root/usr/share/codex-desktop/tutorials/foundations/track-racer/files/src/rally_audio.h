/* Original Pocket Rally tone patches. Times are milliseconds from each race event. */
#pragma once
#include <stdint.h>
#include "p4/game.h"

typedef enum {
    SFX_NONE, SFX_START, SFX_GATE, SFX_PASS, SFX_BUMP, SFX_BOOST,
    SFX_PICKUP, SFX_BUBBLE, SFX_JELLY, SFX_HIT, SFX_FINISH, SFX_COUNT
} rally_sfx_t;

typedef struct {
    uint16_t at_ms, hz;
    uint8_t length_ms, level;
    p4_waveform_t waveform;
} rally_note_t;

typedef struct {
    uint8_t priority, count;
    uint16_t accent_hz;
    rally_note_t notes[4];
} rally_phrase_t;

#define TRI(at,hz,len,level) {at,hz,len,level,P4_WAVE_TRIANGLE}
#define PULSE(at,hz,len,level) {at,hz,len,level,P4_WAVE_SQUARE}
static const rally_phrase_t rally_phrases[SFX_COUNT] = {
    [SFX_START] = {2,3,208,{TRI(0,415,55,5), TRI(72,622,60,5), PULSE(150,830,82,3)}},
    [SFX_GATE] = {1,2,0,{TRI(0,660,45,3), TRI(65,880,60,3)}},
    [SFX_PASS] = {1,2,0,{PULSE(0,415,40,2), TRI(62,659,90,4)}},
    [SFX_BUMP] = {2,2,104,{PULSE(0,165,35,3), TRI(48,110,65,4)}},
    [SFX_BOOST] = {3,3,156,{PULSE(0,311,48,3), TRI(60,622,63,5), TRI(139,1245,97,4)}},
    [SFX_PICKUP] = {4,3,466,{TRI(0,932,55,5), TRI(68,1175,62,5), TRI(150,1397,100,4)}},
    /* The bubble climbs and pops. The jelly plops low and bounces back up. */
    [SFX_BUBBLE] = {5,3,215,{TRI(0,430,46,6), TRI(52,745,50,5), PULSE(112,1440,32,2)}},
    [SFX_JELLY] = {5,3,147,{TRI(0,392,43,5), PULSE(54,123,46,3), TRI(110,233,95,6)}},
    [SFX_HIT] = {6,3,196,{PULSE(0,587,39,4), TRI(48,294,63,6), TRI(130,466,63,4)}},
    [SFX_FINISH] = {7,4,349,{TRI(0,698,71,6), TRI(88,880,70,5),
                              PULSE(177,1047,70,3), TRI(288,1397,176,6)}}
};
#undef TRI
#undef PULSE

typedef struct {
    rally_sfx_t current;
    uint16_t age_ms, engine_wait_ms;
    uint8_t next_note;
    bool engine_stroke;
} rally_audio_t;

static void rally_emit_note(p4_game_context_t *ctx,const rally_note_t *note,unsigned late_ms) {
    if (late_ms < note->length_ms)
        (void)p4_game_play_tone(ctx,note->hz,(uint16_t)(note->length_ms-late_ms),
                                note->level,note->waveform);
}

static void rally_audio_play(p4_game_context_t *ctx,rally_audio_t *audio,rally_sfx_t effect) {
    const rally_phrase_t *next = &rally_phrases[effect];
    if (next->priority < rally_phrases[audio->current].priority) {
        /* A checkpoint or pickup can still be heard during the longer hit sound. */
        rally_emit_note(ctx,&next->notes[0],0U);
        return;
    }
    audio->current = effect;
    audio->age_ms = 0;
    audio->next_note = 1;
    audio->engine_wait_ms = 0;
    rally_emit_note(ctx,&next->notes[0],0U);
    if (next->accent_hz != 0)
        (void)p4_game_play_tone(ctx,next->accent_hz,37,3,P4_WAVE_TRIANGLE);
}

static void rally_audio_quiet(p4_game_context_t *ctx,rally_audio_t *audio) {
    p4_game_stop_audio(ctx);
    *audio = (rally_audio_t){0};
}

static void rally_audio_frame(p4_game_context_t *ctx,rally_audio_t *audio,uint32_t elapsed_ms,int speed) {
    if (elapsed_ms > P4_GAME_MAX_FRAME_DELTA_MS) elapsed_ms = P4_GAME_MAX_FRAME_DELTA_MS;
    if (audio->current != SFX_NONE) {
        const rally_phrase_t *phrase = &rally_phrases[audio->current];
        audio->age_ms += (uint16_t)elapsed_ms;
        /* A late frame plays only the currently audible note at its remaining length. */
        const rally_note_t *due = NULL;
        while (audio->next_note < phrase->count &&
               phrase->notes[audio->next_note].at_ms <= audio->age_ms)
            due = &phrase->notes[audio->next_note++];
        if (due) rally_emit_note(ctx,due,audio->age_ms-due->at_ms);
        const rally_note_t *last = &phrase->notes[phrase->count-1U];
        if (audio->age_ms < last->at_ms + last->length_ms) return;
        audio->current = SFX_NONE;
    }
    if (speed <= 0) return;
    if (audio->engine_wait_ms > elapsed_ms) {
        audio->engine_wait_ms -= (uint16_t)elapsed_ms;
        return;
    }
    /* A quiet two-stroke motor leaves space for the next pickup or attack. */
    unsigned rev = speed > 360 ? 360U : (unsigned)speed;
    unsigned period = 164U - rev/6U;
    unsigned pitch = 62U + rev/2U + (audio->engine_stroke ? 5U : 0U);
    (void)p4_game_play_tone(ctx,(uint16_t)pitch,(uint16_t)(period-17U),1,P4_WAVE_TRIANGLE);
    audio->engine_stroke = !audio->engine_stroke;
    audio->engine_wait_ms = (uint16_t)period;
}
