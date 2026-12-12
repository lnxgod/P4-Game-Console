#include <stdio.h>
#include <assert.h>
#include <stdlib.h>
#include "../src/@SLUG@.c"
static void frame(p4_game_context_t *ctx,p4_game_input_t *input,unsigned dt){assert(game_update(ctx,input,dt)==P4_GAME_CONTINUE);}
static void start(p4_game_context_t *ctx,p4_game_input_t *input){input->pressed=P4_BUTTON_A;frame(ctx,input,16U);input->pressed=0U;}
static void crossing(tutorial_state_t *s,int offset,bool rock){s->drops[0]=(drop_t){.x=s->player+offset*256,.y=155*256-1,.active=true,.rock=rock};s->cooldown=999U;}
int main(void){
 tutorial_state_t s;p4_game_context_t ctx={.state=&s,.state_bytes=sizeof(s)};p4_game_input_t input={0};
 assert(game_start(&ctx));assert(s.phase==READY);start(&ctx,&input);assert(s.phase==PLAY);
 unsigned initial=s.clock;input.pressed=P4_BUTTON_START;frame(&ctx,&input,16U);assert(s.phase==PAUSED);
 input.pressed=0U;frame(&ctx,&input,5000U);assert(s.clock==initial);start(&ctx,&input);assert(s.phase==PLAY);
 if(TUTORIAL_LEVEL==2){
  crossing(&s,40,false);frame(&ctx,&input,16U);assert(s.score==0U);
  input.pressed=P4_BUTTON_A;frame(&ctx,&input,16U);input.pressed=0U;assert(s.power==2500U&&s.charge==6500U);
  crossing(&s,40,false);frame(&ctx,&input,16U);assert(s.score==1U);
  crossing(&s,0,true);frame(&ctx,&input,16U);assert(s.hearts==START_HEARTS-1U); /* Power does not protect from rocks. */
  int32_t old=s.player;input.held=P4_BUTTON_RIGHT;frame(&ctx,&input,16U);assert(s.player-old==16*24);input.held=0U;
  unsigned charge=s.charge;input.pressed=P4_BUTTON_A;frame(&ctx,&input,16U);input.pressed=0U;assert(s.charge==charge-16U); /* No cooldown reset by spamming. */
  s.cooldown=10000U;memset(s.drops,0,sizeof(s.drops));for(unsigned i=0U;i<140U;i++)frame(&ctx,&input,50U);assert(s.power==0U&&s.charge==0U);
  old=s.player;input.held=P4_BUTTON_RIGHT;frame(&ctx,&input,16U);assert(s.player-old==16*48);input.held=0U;
  for(unsigned i=s.score;i<12U;i++){crossing(&s,0,false);frame(&ctx,&input,16U);}assert(s.phase==WON&&s.score==12U);
 }else if(TUTORIAL_LEVEL==3){
  assert(s.level==1U&&s.keys==0U&&s.drops[0].active&&s.drops[1].active&&!s.drops[2].active);
  s.player=286*256;s.py=52*256;frame(&ctx,&input,16U);assert(s.phase==PLAY); /* Locked exit cannot skip the goal. */
  s.player=95*256;s.py=80*256;input.held=P4_BUTTON_RIGHT;int32_t before=s.player;frame(&ctx,&input,50U);assert(s.player==before);input.held=0U;
  for(unsigned i=0U;i<2U;i++){s.player=s.drops[i].x;s.py=s.drops[i].y;frame(&ctx,&input,16U);}assert(s.keys==2U);
  s.player=286*256;s.py=52*256;frame(&ctx,&input,16U);assert(s.phase==BETWEEN);
  start(&ctx,&input);assert(s.level==2U&&s.keys==0U&&s.drops[2].active);assert(blocked(2U,160*256,82*256));assert(!blocked(1U,160*256,82*256));
  for(unsigned i=0U;i<3U;i++){s.player=s.drops[i].x;s.py=s.drops[i].y;frame(&ctx,&input,16U);}assert(s.keys==3U&&s.score==5U);
  s.player=286*256;s.py=52*256;frame(&ctx,&input,16U);assert(s.phase==WON);
 }else{
  assert(s.wave==1U);s.cooldown=0U;frame(&ctx,&input,16U);assert(s.drops[0].vy>0&&s.drops[0].vx==0);
  s.wave_clock=11990U;frame(&ctx,&input,16U);assert(s.phase==BETWEEN&&s.score==1U);start(&ctx,&input);assert(s.wave==2U&&s.wave_clock==0U);
  s.cooldown=0U;frame(&ctx,&input,16U);assert(s.drops[0].vx>0&&s.drops[0].vy==0);s.cooldown=0U;frame(&ctx,&input,16U);assert(s.drops[1].vx<0);
  s.wave_clock=11990U;frame(&ctx,&input,16U);start(&ctx,&input);assert(s.wave==3U);
  s.player=290*256;s.cooldown=0U;frame(&ctx,&input,16U);assert(s.drops[0].vx>0&&s.drops[0].vy>0);int32_t vx=s.drops[0].vx;s.player=20*256;frame(&ctx,&input,16U);assert(s.drops[0].vx==vx); /* Aim is fixed, so a player can dodge it. */
  s.invulnerable=0U;unsigned hearts=s.hearts;hurt(&ctx,&s);hurt(&ctx,&s);assert(s.hearts==hearts-1U); /* Fair recovery window. */
  s.wave_clock=11990U;frame(&ctx,&input,16U);assert(s.phase==WON&&s.score==3U);
 }
 start(&ctx,&input);assert(s.phase==PLAY&&s.score==0U&&s.hearts==START_HEARTS&&s.level==1U&&s.wave==1U);
 input.held=P4_BUTTON_LEFT;for(unsigned i=0U;i<160U;i++)frame(&ctx,&input,50U);assert(s.player>=20*256);input.held=0U;
 input.touch_valid=true;input.touch_count=1U;input.touches[0]=(p4_game_point_t){319U,199U};
 for(unsigned i=0U;i<160U&&s.phase==PLAY;i++)frame(&ctx,&input,50U);assert(s.player<=300*256&&s.py<=166*256);input.touch_valid=false;input.touch_count=0U;
 if(TUTORIAL_LEVEL!=3){s.phase=PLAY;while(s.hearts>0U){s.invulnerable=0U;hurt(&ctx,&s);}assert(s.phase==LOST);start(&ctx,&input);assert(s.phase==PLAY&&s.hearts==START_HEARTS);}
 size_t count=776U*480U;uint16_t *memory=calloc(count+2U,sizeof(uint16_t));assert(memory);memory[0]=0x1234U;memory[count+1U]=0x5678U;
 p4_game_surface_t surface={.pixels=memory+1,.stride_pixels=776U,.width=768U,.height=480U};
 for(size_t y=0U;y<480U;y++)for(size_t x=768U;x<776U;x++)memory[1U+y*776U+x]=0x2222U;
 for(int phase=READY;phase<=LOST;phase++){s.phase=(phase_t)phase;assert(game_render(&ctx,&surface));assert(memory[0]==0x1234U&&memory[count+1U]==0x5678U);}
 for(size_t y=0U;y<480U;y++)for(size_t x=768U;x<776U;x++)assert(memory[1U+y*776U+x]==0x2222U);
 surface.width=320U;surface.height=200U;assert(!game_render(&ctx,&surface));free(memory);
 input.pressed=P4_BUTTON_BACK;assert(game_update(&ctx,&input,16U)==P4_GAME_EXIT_TO_LAUNCHER);
 printf("Tutorial %d passed: distinct gameplay progression, pause/retry, input bounds, real win/loss rules, native framebuffer guards.\n",TUTORIAL_LEVEL);return 0;
}
