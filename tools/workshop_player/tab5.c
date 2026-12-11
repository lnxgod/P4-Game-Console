// SPDX-License-Identifier: MIT
// Small RV32 guest for the v1 cartridge ABI. Only run inside the player container.
#include "p4/cartridge.h"

static long call(long n, long a, long b, long c, long d, long e, long f) {
    register long a0 asm("a0") = a, a1 asm("a1") = b, a2 asm("a2") = c;
    register long a3 asm("a3") = d, a4 asm("a4") = e, a5 asm("a5") = f;
    register long a7 asm("a7") = n;
    asm volatile("ecall" : "+r"(a0) : "r"(a7),"r"(a1),"r"(a2),"r"(a3),"r"(a4),"r"(a5) : "memory");
    return a0;
}

__attribute__((noreturn)) static void quit(int code) {
    call(93, code,0,0,0,0,0);
    __builtin_unreachable();
}

static void io(int fd, void *ptr, size_t size) {
    char *p = ptr;
    while (size) {
        long n = call(fd == 1 ? 64 : 63, fd, (long)p, size,0,0,0);
        if (n == -4) continue;
        if (n <= 0) quit(fd ? 18 : 0);
        p += n;
        size -= n;
    }
}

// The SDK packaging allowlist contains just these six imports.
void *memcpy(void *dst, const void *src, size_t n) {
    for (size_t i=0; i<n; i++) ((unsigned char*)dst)[i] = ((const unsigned char*)src)[i];
    return dst;
}
void *memset(void *dst, int value, size_t n) {
    for (size_t i=0; i<n; i++) ((unsigned char*)dst)[i] = value;
    return dst;
}
int memcmp(const void *a, const void *b, size_t n) {
    const unsigned char *x=a, *y=b;
    while (n--) { int delta = *x++ - *y++; if (delta) return delta; }
    return 0;
}
int strcmp(const char *a, const char *b) {
    while (*a && *a == *b) { a++; b++; }
    return (unsigned char)*a - (unsigned char)*b;
}
void *calloc(size_t n, size_t size) {
    if (!n || !size || n > (4U<<20)/size) return NULL;
    long p = call(222,0,n*size+16,3,0x22,-1,0);
    if ((unsigned long)p >= (unsigned long)-4095) return NULL;
    *(size_t*)p = n*size+16;
    return (void*)(p+16);
}
void free(void *p) {
    if (p) { long base = (long)p - 16; call(215,base,*(size_t*)base,0,0,0,0); }
}

static uint16_t pixels[768*480];
static uint8_t resource[8*1024*1024];
static struct { uint16_t count, frames; } audio;
static uint16_t tones[16][4];
static int16_t pcm[2048*2];
static uint8_t held;
static uint32_t sequence;

static bool poll(void *ctx, p4_game_input_t *input, uint32_t *elapsed) {
    (void)ctx;
    struct { uint8_t buttons, touch; uint16_t x, y, ms; } sample;
    io(0,&sample,sizeof sample);
    *elapsed = sample.ms;
    *input = (p4_game_input_t){ .held=sample.buttons, .pressed=sample.buttons & ~held,
        .released=held & ~sample.buttons, .touch_valid=sample.touch, .touch_count=sample.touch,
        .touches={{sample.x, sample.y}} };
    held = sample.buttons;
    sequence++;
    return true;
}

static bool motion(void *ctx, p4_game_motion_t *out) {
    (void)ctx;
    *out = (p4_game_motion_t){ .sequence=sequence, .valid=true,
        .accel_mg={ ((!!(held&8))-(!!(held&4)))*420, ((!!(held&2))-(!!(held&1)))*420, 1000 }};
    return true;
}

static bool play(void *ctx, const p4_tone_t *tone) {
    (void)ctx;
    if (!tone || audio.count >= 16) return false;
    uint16_t *p = tones[audio.count++];
    p[0]=tone->frequency_hz; p[1]=tone->duration_ms; p[2]=tone->volume_step; p[3]=tone->waveform;
    return true;
}
static bool submit(void *ctx, const int16_t *samples, size_t frames) {
    (void)ctx;
    if (!samples || frames>256 || frames+audio.frames>2048) return false;
    memcpy(pcm+2*audio.frames, samples, 4*frames);
    audio.frames += frames;
    return true;
}
static void stop(void *ctx) { (void)ctx; audio.count=audio.frames=0; }
static bool present(void *ctx) {
    io(1,&audio,sizeof audio);
    io(1,tones,8*audio.count);
    io(1,pcm,4*audio.frames);
    io(1,pixels,sizeof pixels);
    stop(ctx);
    return true;
}

void _start(void) {
    int fd = call(56,-100,(long)"/tmp/image",0,0,0,0);
    struct { uint32_t entry, size, resources; char id[48]; } image;
    if (fd < 0) quit(20);
    io(fd,&image,sizeof image);
    if (image.size>2*1024*1024 || image.entry>=image.size || image.resources>sizeof resource) quit(21);
    long base = call(222,0x10000000,image.size,7,0x22,-1,0);
    if (base!=0x10000000) quit(22);
    io(fd,(void*)base,image.size);
    io(fd,resource,image.resources);
    call(57,fd,0,0,0,0,0);
    p4_cartridge_host_v1_t host = {
        .magic=P4_CARTRIDGE_HOST_MAGIC, .api_version=1, .struct_bytes=sizeof host,
        .available_capabilities=P4_GAME_CAP_VIDEO | P4_GAME_CAP_CONTROLS | P4_GAME_CAP_VIDEO_HIGH_RES |
            P4_GAME_CAP_AUDIO_TONE | P4_GAME_CAP_AUDIO_STREAM | P4_GAME_CAP_MOTION |
            (image.resources ? P4_GAME_CAP_STORAGE : 0),
        .expected_game_id=image.id, .surface={pixels,768,768,480}, .poll_frame=poll, .present=present,
        .play_tone=play, .submit_pcm16_stereo=submit, .stop_audio=stop, .read_motion=motion,
        .resource_data=image.resources ? resource : NULL, .resource_bytes=image.resources,
        .resource_format_version=image.resources ? 1 : 0
    };
    char *args[] = { (char*)&host, NULL };
    int (*entry)(int, char**) = (void*)(base+image.entry);
    quit(entry(1,args));
}
