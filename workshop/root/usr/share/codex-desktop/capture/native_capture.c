/* Public Game API replay. No SDL, device, storage, model, or progress writes. */
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "p4/game.h"
#include "p4/input.h"
#include "replay.h"
extern const p4_game_descriptor_t CAPTURE_ENTRY;
#define GUARD_WORDS 32U
#define PADDING 8U
#define CANARY 0xa55aU
static uint16_t *memory, *pixels;
static size_t width, height, stride;
static p4_game_instance_t instance;
static int die(const char *message) { fprintf(stderr,"Capture failed: %s\n",message); return 1; }
static int guards(void) {
    for(size_t n=0;n<GUARD_WORDS;n++)
        if(memory[n]!=CANARY || memory[GUARD_WORDS+stride*height+n]!=CANARY) return 0;
    for(size_t y=0;y<height;y++) for(size_t x=width;x<stride;x++)
        if(pixels[y*stride+x]!=CANARY) return 0;
    return 1;
}
static int render(void) {
    p4_game_surface_t surface={.pixels=pixels,.width=(uint16_t)width,.height=(uint16_t)height,.stride_pixels=stride};
    if(!p4_game_instance_render(&instance,&surface)) return die("native render returned false");
    if(!guards()) return die("framebuffer bounds or row-stride guard changed");
    return 0;
}
static int capture(unsigned index) {
    char name[40];snprintf(name,sizeof(name),"frame-%02u.rgb565",index);
    FILE *file=fopen(name,"wb");if(!file)return die("frame output could not be opened");
    for(size_t y=0;y<height;y++) for(size_t x=0;x<width;x++) {
        uint16_t value=pixels[y*stride+x];unsigned char bytes[2]={(unsigned char)value,(unsigned char)(value>>8)};
        if(fwrite(bytes,1,2,file)!=2){fclose(file);return die("frame output could not be written");}
    }
    if(fclose(file))return die("frame output could not be closed");return 0;
}
int main(void) {
    const p4_game_descriptor_t *game=&CAPTURE_ENTRY;
    const uint32_t available=P4_GAME_CAP_VIDEO|P4_GAME_CAP_CONTROLS|P4_GAME_CAP_VIDEO_HIGH_RES;
    if(!p4_game_descriptor_valid(game))return die("invalid Game API descriptor");
    if(game->required_capabilities & ~available)return die("game requires services unavailable in headless capture (audio, storage, saves or device services); use the interactive runner for those");
    const int high=((game->required_capabilities|game->optional_capabilities)&P4_GAME_CAP_VIDEO_HIGH_RES)!=0;
    width=high?P4_GAME_SURFACE_HIGH_RES_WIDTH:P4_GAME_SURFACE_WIDTH;
    height=high?P4_GAME_SURFACE_HIGH_RES_HEIGHT:P4_GAME_SURFACE_HEIGHT;stride=width+PADDING;
    memory=malloc((GUARD_WORDS+stride*height+GUARD_WORDS)*sizeof(uint16_t));
    void *state=calloc(1,game->state_bytes);if(!memory||!state){free(memory);free(state);return die("allocation failed");}
    pixels=memory+GUARD_WORDS;
    for(size_t n=0;n<GUARD_WORDS+stride*height+GUARD_WORDS;n++) memory[n]=CANARY;
    for(size_t y=0;y<height;y++) memset(pixels+y*stride,0,width*sizeof(uint16_t));
    p4_game_services_t services={.available_capabilities=available,.game_id=game->id};
    int rc=0,exited=0;unsigned captured=0,frames=0;
    if(!p4_game_instance_start(&instance,game,&services,state,game->state_bytes)){rc=die("native start failed");goto finish;}
    if((rc=render()))goto finish;
    p4_game_input_mapper_t mapper;p4_game_input_mapper_init(&mapper);
    for(size_t step=0;step<REPLAY_COUNT;step++) {
        const replay_step_t *item=&REPLAY[step];
        for(unsigned n=0;n<item->frames;n++) {
            p4_physical_touch_t touch={0};
            if(item->x>=0){
                touch.x=(uint16_t)(P4_INPUT_VIEWPORT_LEFT+(unsigned)item->x*P4_INPUT_VIEWPORT_WIDTH/P4_GAME_SURFACE_WIDTH+1U);
                touch.y=(uint16_t)(P4_INPUT_VIEWPORT_TOP+(unsigned)item->y*P4_INPUT_VIEWPORT_HEIGHT/P4_GAME_SURFACE_HEIGHT+1U);
            }
            p4_game_input_t input={0};p4_game_input_mapper_update(&mapper,true,&touch,item->x>=0?1U:0U,item->buttons,&input);
            p4_game_result_t result=p4_game_instance_update(&instance,&input,item->dt);frames++;
            if(!guards()){rc=die("framebuffer guard changed during update");goto finish;}
            if(result==P4_GAME_EXIT_TO_LAUNCHER){exited=1;goto finish;}
            if(result!=P4_GAME_CONTINUE){rc=die("native update failed");goto finish;}
            if((rc=render()))goto finish;
        }
        if(item->capture){if((rc=capture(captured)))goto finish;captured++;}
    }
finish:
    p4_game_instance_stop(&instance);
    if(!rc && memory && !guards())rc=die("framebuffer guard changed during stop");
    free(state);free(memory);
    if(!rc)printf("P4_CAPTURE_RESULT {\"width\":%zu,\"height\":%zu,\"frames\":%u,\"elapsedMs\":%" PRIu64 ",\"captured\":%u,\"gameExited\":%s,\"requiredCapabilities\":%u,\"optionalCapabilities\":%u,\"availableCapabilities\":%u}\n",width,height,frames,instance.context.elapsed_ms,captured,exited?"true":"false",game->required_capabilities,game->optional_capabilities,available);
    return rc;
}
