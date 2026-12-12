/* SPDX-License-Identifier: MIT */
/* Inspect the actual cross-compiled cartridge with the pinned Console OS parser. */
#include <stdio.h>
#include <stdlib.h>
#include "p4/game_package.h"

int main(int argc, char **argv)
{
    if (argc != 2) return EXIT_FAILURE;
    FILE *cart = fopen(argv[1], "rb");
    if (!cart) return EXIT_FAILURE;
    static uint8_t bytes[P4_GAME_PACKAGE_MAX_BYTES + 1];
    size_t length = fread(bytes, 1, sizeof(bytes), cart);
    int io_error = ferror(cart);
    if (fclose(cart) != 0 || io_error) return EXIT_FAILURE;
    p4_game_package_info_t info;
    p4_game_package_result_t result = p4_game_package_parse(bytes, length, &info);
    if (result != P4_GAME_PACKAGE_VALID) {
        fprintf(stderr, "Console OS cartridge check failed: %s\n", p4_game_package_result_name(result));
        return EXIT_FAILURE;
    }
    printf("Console OS cartridge check passed for %s (%zu bytes).\n", info.id, length);
    return EXIT_SUCCESS;
}
