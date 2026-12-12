set(share "${CMAKE_CURRENT_LIST_DIR}/../..")
set(event "${share}/weekend-event")
set(game "${event}/s3/main")
idf_component_register(SRCS "board.cpp" "library.cpp" "menu.cpp" "${game}/game.cpp"
    INCLUDE_DIRS "." "../common" "${share}/core2-faces/support" "${game}"
        "${share}/tutorials/foundations/arcade-shooter/files/src"
        "${share}/tutorials/foundations/track-racer/files/src"
    REQUIRES M5Unified esp_timer app_update nvs_flash esp_driver_uart mbedtls esp_partition bootloader_support)

set(worlds "${CMAKE_CURRENT_BINARY_DIR}/weekend-worlds.cpp")
set(prepare "${event}/s3/prepare_worlds.py")
add_custom_command(OUTPUT "${worlds}"
    COMMAND "${PYTHON}" "${prepare}" --art-dir "${event}/art" --output "${worlds}"
    DEPENDS "${prepare}" "${event}/art/patrol-ocean.webp" "${event}/art/patrol-garden.webp"
            "${event}/art/rally-space.webp" "${event}/art/rally-garden.webp"
    VERBATIM)
target_sources(${COMPONENT_LIB} PRIVATE "${worlds}")
