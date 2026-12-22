// Answers the libretro core's callbacks in C, so the emulator never calls back into Python.
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define JOYPAD 1

static unsigned pressed = 0;

int16_t shim_input_state(unsigned port, unsigned device, unsigned index, unsigned button) {
    return port == 0 && device == JOYPAD ? (pressed >> button) & 1 : 0;
}

void shim_video(const void *data, unsigned width, unsigned height, size_t pitch) {}
void shim_audio_sample(int16_t left, int16_t right) {}
size_t shim_audio_batch(const int16_t *data, size_t frames) { return frames; }
void shim_input_poll(void) {}

// The core's environment requests, answered here too: the core asks for audio/video enable (and variable updates) every frame.
#define GET_CAN_DUPE 3
#define GET_SYSTEM_DIRECTORY 9
#define SET_PIXEL_FORMAT 10
#define GET_SAVE_DIRECTORY 31
#define GET_AUDIO_VIDEO_ENABLE (47 | 0x10000)

static const char *directory = NULL;
int shim_outputs = 0;  // what the core puts out (set by emulator.py): bit 0 video, bit 1 audio, bit 3 not even making the sound; without bit 0 it skips drawing
int shim_pixel_format = 0;

void shim_set_directory(const char *path) { directory = path; }

bool shim_environment(unsigned command, void *data) {
    switch (command) {
    case GET_CAN_DUPE: *(bool *)data = true; return true;
    case GET_SYSTEM_DIRECTORY:
    case GET_SAVE_DIRECTORY: *(const char **)data = directory; return true;
    case GET_AUDIO_VIDEO_ENABLE: *(int *)data = shim_outputs; return true;
    case SET_PIXEL_FORMAT: shim_pixel_format = *(const int *)data; return true;
    default: return false;
    }
}

// Holds the buttons for `frames` frames, calling the core's retro_run each time.
void shim_run(void (*retro_run)(void), unsigned buttons, unsigned frames) {
    pressed = buttons;
    for (unsigned i = 0; i < frames; i++) retro_run();
}
