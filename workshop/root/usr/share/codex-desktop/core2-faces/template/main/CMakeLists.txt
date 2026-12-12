set(learner_game "$ENV{CORE2_GAME_CPP}")
if(NOT learner_game)
  set(learner_game "game.cpp")
endif()
set(switcher "${CMAKE_CURRENT_LIST_DIR}/../../../core2-switcher")
set(switcher_board "${switcher}/game/main/board.cpp")
idf_component_register(SRCS "${learner_game}" "$ENV{CORE2_SUPPORT}/board.cpp" "${switcher_board}"
                       INCLUDE_DIRS "$ENV{CORE2_SUPPORT}" "${switcher}/common"
                       REQUIRES M5Unified esp_timer app_update)
set_source_files_properties("${switcher_board}" PROPERTIES COMPILE_DEFINITIONS "app_main=core2_slot_main")
# An older restored snapshot can have file times preceding the object cache.
if(DEFINED ENV{CORE2_CODE_ID})
  target_compile_definitions(${COMPONENT_LIB} PRIVATE WORKSHOP_CODE_ID="$ENV{CORE2_CODE_ID}")
endif()
