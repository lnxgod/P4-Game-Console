#include "core2_game.hpp"
#include <SDL3/SDL.h>
#include <array>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <string>

using namespace core2;
using Frame=std::array<uint16_t,width*height>;

static uint8_t button(SDL_Scancode code) {
    switch(code) {
        case SDL_SCANCODE_UP: return Up;
        case SDL_SCANCODE_DOWN: return Down;
        case SDL_SCANCODE_LEFT: return Left;
        case SDL_SCANCODE_RIGHT: return Right;
        case SDL_SCANCODE_Z: case SDL_SCANCODE_SPACE: return A;
        case SDL_SCANCODE_X: return B;
        case SDL_SCANCODE_RETURN: return Start;
        case SDL_SCANCODE_TAB: return Select;
        default: return 0;
    }
}

static int self_test() {
    // Exercise every raw pad pin, multiple simultaneous buttons, and release.
    constexpr uint8_t logical[]={Up,Down,Left,Right,A,B,Select,Start};
    for (unsigned raw=0;raw<=255;++raw) {
        uint8_t expected=0;
        for (unsigned bit=0;bit<8;++bit)
            if ((raw & (1u<<bit))==0) expected|=logical[bit];
        if (decode_faces(raw)!=expected) return 1;
    }
    if (!game_check()) return 1;
    std::array<uint16_t,width*height+2> frame{};
    frame.front()=frame.back()=0xface;
    Canvas c{frame.data()+1};
    game_reset(); game_draw(c);
    if(frame.front()!=0xface || frame.back()!=0xface) return 1;
    auto range=std::minmax_element(frame.begin()+1,frame.end()-1);
    if(*range.first==*range.second) return 1;
    std::puts("PASS controller mapping, game rules, bounded 320x240 drawing");
    return 0;
}

static int capture(const char* script,const char* destination) {
    std::ifstream input(script);
    if(!input) return 2;
    Frame pixels{};
    Canvas c{pixels.data()};
    game_reset();
    unsigned count=0,total=0,frames,dt_ms,mask,snapshot;
    uint8_t previous=0;
    while(input>>frames>>dt_ms>>mask>>snapshot) {
        if((frames==0 && (mask || !snapshot)) || frames>6000 || dt_ms<1 || dt_ms>1000 || mask>255 ||
           snapshot>1 || count>=64 || total+frames>10000) return 2;
        for(unsigned i=0;i<frames;++i) {
            game_update({static_cast<uint8_t>(mask),static_cast<uint8_t>(mask & ~previous),dt_ms});
            previous=mask;
        }
        total+=frames;
        if(snapshot) {
            game_draw(c);
            char name[32];
            std::snprintf(name,sizeof(name),"/frame-%02u.rgb565",count++);
            std::ofstream out(std::string(destination)+name,std::ios::binary);
            for(uint16_t color:pixels) {
                out.put(static_cast<char>(color & 255)); out.put(static_cast<char>(color>>8));
            }
            out.close();
            if(!out) return 2;
        }
    }
    return input.eof() && count ? 0 : 2;
}

static void beep(SDL_AudioStream* stream,unsigned hz) {
    if(!stream || !hz) return;
    std::array<float,2205> samples{};
    for(size_t i=0;i<samples.size();++i)
        samples[i]=static_cast<float>(0.14*(1.-double(i)/samples.size())*
                                      std::sin(6.2831853*hz*i/44100.));
    SDL_PutAudioStreamData(stream,samples.data(),static_cast<int>(samples.size()*sizeof(float)));
}

static int play() {
    if(!SDL_Init(SDL_INIT_VIDEO)) return 1;
    SDL_Window* window=SDL_CreateWindow(game_title(),640,480,SDL_WINDOW_RESIZABLE);
    SDL_Renderer* renderer=window?SDL_CreateRenderer(window,nullptr):nullptr;
    SDL_Texture* texture=renderer?SDL_CreateTexture(renderer,SDL_PIXELFORMAT_RGB565,
                                                   SDL_TEXTUREACCESS_STREAMING,width,height):nullptr;
    if(!texture) { std::fprintf(stderr,"%s\n",SDL_GetError()); SDL_Quit(); return 1; }
    SDL_SetTextureScaleMode(texture,SDL_SCALEMODE_NEAREST);
    SDL_SetRenderLogicalPresentation(renderer,width,height,SDL_LOGICAL_PRESENTATION_LETTERBOX);
    SDL_AudioStream* stream=nullptr;
    if(SDL_InitSubSystem(SDL_INIT_AUDIO)) {
        const SDL_AudioSpec spec{SDL_AUDIO_F32,1,44100};
        stream=SDL_OpenAudioDeviceStream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK,&spec,nullptr,nullptr);
        if(stream) SDL_ResumeAudioStreamDevice(stream);
    }
    Frame pixels{};
    Canvas c{pixels.data()};
    uint64_t last=SDL_GetTicks();
    uint8_t held=0;
    game_reset();
    bool running=true;
    while(running) {
        uint8_t pressed=0;
        SDL_Event event;
        while(SDL_PollEvent(&event)) {
            if(event.type==SDL_EVENT_QUIT) running=false;
            if(event.type==SDL_EVENT_WINDOW_FOCUS_LOST) held=0;
            if(event.type==SDL_EVENT_KEY_DOWN && !event.key.repeat) {
                if(event.key.scancode==SDL_SCANCODE_ESCAPE) running=false;
                const uint8_t key=button(event.key.scancode);
                pressed|=static_cast<uint8_t>(key & ~held);
                held|=key;
            } else if(event.type==SDL_EVENT_KEY_UP) {
                held&=static_cast<uint8_t>(~button(event.key.scancode));
            }
        }
        const uint64_t now=SDL_GetTicks();
        const unsigned dt=std::clamp<uint64_t>(now-last,1,100);
        last=now;
        beep(stream,game_update({held,pressed,dt}));
        game_draw(c);
        if(!SDL_UpdateTexture(texture,nullptr,pixels.data(),width*2) ||
           !SDL_RenderClear(renderer) || !SDL_RenderTexture(renderer,texture,nullptr,nullptr) ||
           !SDL_RenderPresent(renderer)) {running=false;}
        SDL_Delay(16);
    }
    if(stream) SDL_DestroyAudioStream(stream);
    SDL_DestroyTexture(texture); SDL_DestroyRenderer(renderer); SDL_DestroyWindow(window); SDL_Quit();
    return 0;
}
int main(int argc,char** argv) {
    if(argc==2 && std::string(argv[1])=="--self-test") return self_test();
    if(argc==4 && std::string(argv[1])=="--capture") return capture(argv[2],argv[3]);
    return argc==1 ? play() : 2;
}
