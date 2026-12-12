#include "game.hpp"
#include <M5Unified.h>
#include "driver/usb_serial_jtag.h"
#include "esp_heap_caps.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs.h"
#include "nvs_flash.h"
#include <cstdio>
#include <cstring>

using namespace event_game;
namespace {
struct UsbInput {
    char line[80]{};
    unsigned used=0;
    bool discard=false;
};

void usb_reply(const char* text) {
    usb_serial_jtag_write_bytes(text,strlen(text),pdMS_TO_TICKS(25));
}
bool read_faces(uint8_t& buttons) {
    auto& bus=M5.In_I2C;
    if (!bus.start(0x08,true,100000)) return false;
    uint8_t raw=255;
    const bool read=bus.read(&raw,1,true);
    const bool stop=bus.stop();
    if (read && stop) buttons=core2::decode_faces(raw);
    return read && stop;
}
void draw(Game& game, core2::Canvas& canvas) {
    game.draw(canvas);
    M5.Display.pushImage(0,0,320,240,reinterpret_cast<lgfx::rgb565_t*>(canvas.pixels));
}
bool accept(const char* command,nvs_handle_t storage,Game& game,bool& loaded,core2::Canvas& canvas) {
    if (strcmp(command,"GCPING1")==0) {usb_reply("GCBOOTH1 S3\n");return false;}
    uint8_t bytes[card_bytes]; Card next;
    if (!decode_command(command,bytes) || !read_card(bytes,sizeof(bytes),next)) {
        usb_reply("GCERROR Invalid game\n");return false;
    }
    if (nvs_set_blob(storage,"card",bytes,sizeof(bytes))!=ESP_OK || nvs_commit(storage)!=ESP_OK) {
        usb_reply("GCERROR Save failed\n");return false;
    }
    game.select(next); loaded=true; draw(game,canvas);
    char reply[32];
    snprintf(reply,sizeof(reply),"GCREADY %08lX\n",static_cast<unsigned long>(crc32(bytes,28)));
    usb_reply(reply);
    return true;
}
bool receive(UsbInput& input,nvs_handle_t storage,Game& game,bool& loaded,core2::Canvas& canvas) {
    uint8_t block[128];
    int count=usb_serial_jtag_read_bytes(block,sizeof(block),0);
    bool changed=false;
    for (int i=0;i<count;++i) {
        auto ch=block[i];
        if (ch=='\n') {
            if (!input.discard && input.used) {
                input.line[input.used]=0;
                if (accept(input.line,storage,game,loaded,canvas)) changed=true;
            }
            input.used=0; input.discard=false;
        } else if (ch!='\r') {
            if (ch<32 || ch>126 || input.used>=sizeof(input.line)-1) input.discard=true;
            else if (!input.discard) input.line[input.used++]=static_cast<char>(ch);
        }
    }
    return changed;
}
void message(const char* title,const char* detail) {
    M5.Display.fillScreen(TFT_NAVY); M5.Display.setCursor(12,75);
    M5.Display.setTextSize(2); M5.Display.println(title); M5.Display.println();
    M5.Display.setTextSize(1); M5.Display.println(detail);
}
}
extern "C" void app_main() {
    auto config=M5.config();
    config.internal_mic=false; config.internal_imu=false; config.output_power=true;
    M5.begin(config);
    if (M5.getBoard()!=m5::board_t::board_M5StackCoreS3 &&
        M5.getBoard()!=m5::board_t::board_M5StackCoreS3SE) {
        message("Check the board","This event image is for an M5Stack CoreS3."); return;
    }
    // M5GFX selects the panel's landscape orientation in its CoreS3 profile.
    if (M5.Display.width()<M5.Display.height()) M5.Display.setRotation(M5.Display.getRotation()^1);
    M5.Display.setBrightness(140);
    auto* framebuffer=static_cast<uint16_t*>(heap_caps_malloc(320*240*sizeof(uint16_t),MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT));
    nvs_handle_t storage;
    if (!framebuffer || nvs_flash_init()!=ESP_OK || nvs_open("weekend",NVS_READWRITE,&storage)!=ESP_OK) {
        message("Station needs setup","Ask the event helper to check memory and storage.");return;
    }
    auto serial=USB_SERIAL_JTAG_DRIVER_CONFIG_DEFAULT();
    if (usb_serial_jtag_driver_install(&serial)!=ESP_OK) {
        message("USB needs setup","Ask the event helper to check the station firmware.");return;
    }
    core2::Canvas canvas{framebuffer};
    Game game;
    Card saved; uint8_t bytes[card_bytes]; size_t len=sizeof(bytes);
    bool loaded=nvs_get_blob(storage,"card",bytes,&len)==ESP_OK && read_card(bytes,len,saved);
    if (loaded) {game.select(saved);draw(game,canvas);}
    else message("Weekend Arcade","Choose a game on the booth screen, then send it here.");
    uint8_t previous=0, pending=0;
    int64_t last=esp_timer_get_time();
    UsbInput input; uint8_t pad_buttons=0;
    int64_t next_pad_scan=last;
    while (true) {
        const bool changed=receive(input,storage,game,loaded,canvas);
        M5.update();
        const int64_t now=esp_timer_get_time();
        if (now>=next_pad_scan) {
            pad_buttons=0;
            const bool found=read_faces(pad_buttons);
            next_pad_scan=now+(found?15000:500000);
        }
        uint8_t held=pad_buttons;
        for (unsigned i=0;i<M5.Touch.getCount();++i) {
            auto t=M5.Touch.getDetail(i);
            if (t.isPressed()) held|=touch_buttons(t.x,t.y);
        }
        if (changed) {previous=held;pending=0;last=now;}
        pending|=held & ~previous; previous=held;
        if (now-last>=33333) {
            int steps=std::clamp<int>((now-last)/33333,1,3);
            last+=33333*steps;
            if (now-last>100000) last=now;
            if (loaded) {
                unsigned tone=0;
                for (int i=0;i<steps;++i) {
                    const unsigned sound=game.update(held,i==0?pending:0);
                    if(sound) tone=sound;
                }
                if (tone) M5.Speaker.tone(tone,55);
                draw(game,canvas);
            }
            pending=0;
        }
        vTaskDelay(pdMS_TO_TICKS(5));
    }
}
