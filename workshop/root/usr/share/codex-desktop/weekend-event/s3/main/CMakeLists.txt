set(shared "${CMAKE_CURRENT_LIST_DIR}/../../..")
idf_component_register(SRCS "board.cpp" "game.cpp"
    INCLUDE_DIRS "." "${shared}/core2-faces/support"
        "${shared}/tutorials/foundations/track-racer/files/src"
        "${shared}/tutorials/foundations/arcade-shooter/files/src"
    REQUIRES M5Unified esp_timer nvs_flash esp_driver_usb_serial_jtag)

set(worlds "${CMAKE_CURRENT_BINARY_DIR}/weekend-worlds.cpp")
set(prepare_worlds "${CMAKE_CURRENT_LIST_DIR}/../prepare_worlds.py")
set(art_dir "${CMAKE_CURRENT_LIST_DIR}/../../art")
add_custom_command(OUTPUT "${worlds}"
    COMMAND "${PYTHON}" "${prepare_worlds}" --art-dir "${art_dir}" --output "${worlds}"
    DEPENDS "${prepare_worlds}" "${art_dir}/patrol-ocean.webp" "${art_dir}/patrol-garden.webp"
            "${art_dir}/rally-space.webp" "${art_dir}/rally-garden.webp"
    VERBATIM)
target_sources(${COMPONENT_LIB} PRIVATE "${worlds}")
