set(game_source "$ENV{CORE2_GAME_CPP}")
if(NOT EXISTS "${game_source}")
  message(FATAL_ERROR "Set CORE2_GAME_CPP to the Workshop game's main/game.cpp.")
endif()
idf_component_register(SRCS "board.cpp" "${game_source}"
  INCLUDE_DIRS "../../../core2-faces/support" "../../common"
  REQUIRES M5Unified esp_timer app_update)
