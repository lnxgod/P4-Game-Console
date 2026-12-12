set(share "${CMAKE_CURRENT_LIST_DIR}/../../..")
set(event "${share}/weekend-event")
set(switcher "${share}/core2-switcher")
set(game "${event}/s3/main")
idf_component_register(SRCS "guest.cpp" "${switcher}/game/main/board.cpp" "${game}/game.cpp"
    INCLUDE_DIRS "${share}/core2-faces/support" "${switcher}/common" "${game}"
        "${share}/tutorials/foundations/arcade-shooter/files/src"
        "${share}/tutorials/foundations/track-racer/files/src"
    REQUIRES M5Unified esp_timer app_update)
set(worlds "${CMAKE_CURRENT_BINARY_DIR}/weekend-worlds.cpp")
set(prepare "${event}/s3/prepare_worlds.py")
add_custom_command(OUTPUT "${worlds}"
    COMMAND "${PYTHON}" "${prepare}" --art-dir "${event}/art" --output "${worlds}"
    DEPENDS "${prepare}" "${event}/art/patrol-ocean.webp" "${event}/art/patrol-garden.webp"
            "${event}/art/rally-space.webp" "${event}/art/rally-garden.webp"
    VERBATIM)
target_sources(${COMPONENT_LIB} PRIVATE "${worlds}")
