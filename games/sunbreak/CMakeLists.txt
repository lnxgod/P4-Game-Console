# SPDX-License-Identifier: MIT

set(P4_SUNBREAK_SOURCES "src/sunbreak.c" "src/simulation.c")

if(COMMAND idf_component_register)
    idf_component_register(
        SRCS ${P4_SUNBREAK_SOURCES}
        REQUIRES p4_game_api
    )
    target_compile_features(${COMPONENT_LIB} PUBLIC c_std_11)
    target_compile_options(${COMPONENT_LIB} PRIVATE
        -Wall -Wextra -Wshadow -Werror
    )
else()
    cmake_minimum_required(VERSION 3.16)
    project(p4_sunbreak VERSION 0.1.0 LANGUAGES C)
    add_subdirectory(
        "${CMAKE_CURRENT_LIST_DIR}/../../components/p4_game_api"
        "${CMAKE_CURRENT_BINARY_DIR}/p4_game_api"
    )
    add_library(sunbreak STATIC ${P4_SUNBREAK_SOURCES})
    target_link_libraries(sunbreak PUBLIC p4_game_api)
    target_compile_features(sunbreak PUBLIC c_std_11)
    if(CMAKE_C_COMPILER_ID MATCHES "Clang|GNU")
        target_compile_options(sunbreak PRIVATE
            -Wall -Wextra -Wpedantic -Wshadow -Werror
        )
    endif()
    include(CTest)
    if(BUILD_TESTING)
        add_executable(sunbreak_host_test tests/host_smoke.c)
        target_link_libraries(sunbreak_host_test PRIVATE sunbreak p4_game_api)
        add_test(NAME sunbreak_host_test COMMAND sunbreak_host_test)
    endif()
endif()
