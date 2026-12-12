/* Host regression checks for the sound actually produced by the cartridge's tone service. */
#pragma once
#include <assert.h>
#include <stdint.h>
#include "p4/audio.h"

static void audio_rules(p4_game_context_t *game) {
    p4_audio_mixer_t mixer;
    p4_audio_mixer_init(&mixer);
    p4_game_services_t services = {
        .available_capabilities = P4_GAME_CAP_AUDIO_TONE, .audio_context = &mixer,
        .play_tone = p4_audio_mixer_service_play_tone, .stop_audio = p4_audio_mixer_service_stop
    };
    p4_game_context_t ctx = *game;
    ctx.services = &services;
    rally_audio_t audio = {0};
    uint32_t signatures[SFX_COUNT] = {0};
    int16_t pcm[256 * P4_GAME_AUDIO_CHANNEL_COUNT];
    for (int id = SFX_START; id < SFX_COUNT; ++id) {
        rally_audio_quiet(&ctx,&audio);
        uint32_t before = mixer.tones_started;
        rally_audio_play(&ctx,&audio,(rally_sfx_t)id);
        uint32_t hash = UINT32_C(2166136261);
        unsigned audible = 0;
        for (unsigned frame = 0; frame < 32U; ++frame) {
            assert(p4_audio_mixer_render(&mixer,pcm,256));
            for (unsigned i = 0; i < 256U; ++i) {
                assert(pcm[i*2U] == pcm[i*2U+1U]);
                if (pcm[i*2U]) ++audible;
                hash = (hash^(uint16_t)pcm[i*2U])*UINT32_C(16777619);
            }
            rally_audio_frame(&ctx,&audio,16U,0);
        }
        assert(audio.current == SFX_NONE && audible > 1000U);
        const rally_phrase_t *phrase = &rally_phrases[id];
        assert(mixer.tones_started-before == (uint32_t)phrase->count+(phrase->accent_hz != 0));
        for (int prev = SFX_START; prev < id; ++prev) assert(signatures[prev] != hash);
        signatures[id] = hash;
    }
    rally_audio_quiet(&ctx,&audio);
    rally_audio_frame(&ctx,&audio,16U,95);
    unsigned idle_pitch = mixer.voices[0].frequency_hz;
    rally_audio_quiet(&ctx,&audio);
    rally_audio_frame(&ctx,&audio,16U,350);
    assert(idle_pitch > 0 && mixer.voices[0].frequency_hz > idle_pitch);
    rally_audio_play(&ctx,&audio,SFX_BUBBLE);
    rally_audio_play(&ctx,&audio,SFX_HIT);
    rally_audio_play(&ctx,&audio,SFX_GATE);
    assert(audio.current == SFX_HIT);
    for (unsigned i=0;i<8U;++i) assert(p4_audio_mixer_render(&mixer,pcm,200));
    rally_audio_frame(&ctx,&audio,100U,350);
    assert(audio.next_note == 2U);
    rally_audio_play(&ctx,&audio,SFX_FINISH);
    rally_audio_quiet(&ctx,&audio);
    rally_audio_frame(&ctx,&audio,100U,0);
    assert(p4_audio_mixer_render(&mixer,pcm,256));
    for (size_t i=0; i<sizeof(pcm)/sizeof(pcm[0]); ++i) assert(pcm[i]==0);
    assert(mixer.clipped_samples == 0 && mixer.voices_replaced == 0);
}
