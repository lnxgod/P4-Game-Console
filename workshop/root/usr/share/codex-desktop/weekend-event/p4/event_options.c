#include "choices.h"
#include <stddef.h>
_Static_assert(offsetof(weekend_profile_t, seed) == 76, "unexpected cartridge layout");
_Static_assert(sizeof(weekend_profile_t) == 84, "unexpected cartridge layout");
const weekend_profile_t weekend_profile = {
    "WEEKEND-P4!", "org.p4console.weekend.base", "Weekend Base", 0x1f583673U, 0U
};
