// The Workshop template also links the Games runtime with app_main renamed
// to core2_slot_main. Share the display and timing code in both boot modes.
extern "C" void core2_slot_main();

extern "C" void app_main() {
    core2_slot_main();
}
