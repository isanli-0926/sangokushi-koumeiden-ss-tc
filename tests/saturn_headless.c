/*
 * Headless libretro runner for Sega Saturn verification (yabause_libretro.dylib).
 * Boots a CUE disc image without GUI, executes scripted controller inputs, and
 * dumps exact VDP1/VDP2 framebuffer screenshots as PPM files for visual audit.
 *
 * Usage:
 *   saturn_headless <core.dylib> <disc.cue> <out_dir> <total_frames> [script...]
 *   where each script arg is:
 *     press:<start_frame>:<end_frame>:<btn>   (btn: start|a|b|c|up|down|left|right)
 *     snap:<frame>:<name>
 */

#include <dlfcn.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define RETRO_DEVICE_JOYPAD 1
#define RETRO_DEVICE_ID_JOYPAD_B      0
#define RETRO_DEVICE_ID_JOYPAD_Y      1
#define RETRO_DEVICE_ID_JOYPAD_SELECT 2
#define RETRO_DEVICE_ID_JOYPAD_START  3
#define RETRO_DEVICE_ID_JOYPAD_UP     4
#define RETRO_DEVICE_ID_JOYPAD_DOWN   5
#define RETRO_DEVICE_ID_JOYPAD_LEFT   6
#define RETRO_DEVICE_ID_JOYPAD_RIGHT  7
#define RETRO_DEVICE_ID_JOYPAD_A      8
#define RETRO_DEVICE_ID_JOYPAD_X      9

#define RETRO_PIXEL_FORMAT_0RGB1555 0
#define RETRO_PIXEL_FORMAT_XRGB8888 1
#define RETRO_PIXEL_FORMAT_RGB565   2

#define RETRO_ENVIRONMENT_SET_PIXEL_FORMAT 10
#define RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY 9
#define RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY 31
#define RETRO_ENVIRONMENT_GET_LOG_INTERFACE 27
#define RETRO_ENVIRONMENT_GET_VARIABLE 15
#define RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE 17
#define RETRO_ENVIRONMENT_SET_VARIABLES 16
#define RETRO_ENVIRONMENT_GET_CAN_DUPE 3
#define RETRO_ENVIRONMENT_SET_INPUT_DESCRIPTORS 31

struct retro_game_info {
    const char *path;
    const void *data;
    size_t      size;
    const char *meta;
};

struct retro_variable {
    const char *key;
    const char *value;
};

struct retro_log_callback {
    void (*log)(int level, const char *fmt, ...);
};

typedef struct {
    int f0, f1, btn;
} PressCmd;

typedef struct {
    int frame;
    char name[64];
} SnapCmd;

static int g_pixfmt = RETRO_PIXEL_FORMAT_0RGB1555;
static uint8_t *g_fb = NULL;
static unsigned g_w = 0, g_h = 0;
static int g_cur_frame = 0;
static PressCmd g_presses[64];
static int g_npress = 0;
static SnapCmd g_snaps[64];
static int g_nsnap = 0;
static const char *g_sysdir = "./build/retro_sys";
static const char *g_savedir = "./build/retro_save";

static void core_log(int level, const char *fmt, ...) {
    if (level >= 2) {
        va_list ap;
        va_start(ap, fmt);
        fprintf(stderr, "[core:%d] ", level);
        vfprintf(stderr, fmt, ap);
        va_end(ap);
    }
}

static bool env_cb(unsigned cmd, void *data) {
    switch (cmd) {
        case RETRO_ENVIRONMENT_SET_PIXEL_FORMAT:
            g_pixfmt = *(const int *)data;
            return true;
        case RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY:
            *(const char **)data = g_sysdir;
            return true;
        case 31: /* GET_SAVE_DIRECTORY */
            *(const char **)data = g_savedir;
            return true;
        case RETRO_ENVIRONMENT_GET_LOG_INTERFACE:
            ((struct retro_log_callback *)data)->log = core_log;
            return true;
        case RETRO_ENVIRONMENT_GET_CAN_DUPE:
            *(bool *)data = true;
            return true;
        case RETRO_ENVIRONMENT_GET_VARIABLE: {
            struct retro_variable *v = (struct retro_variable *)data;
            if (v && v->key && strcmp(v->key, "yabause_force_hle_bios") == 0) {
                v->value = "enabled";
                return true;
            }
            if (v && v->key && strcmp(v->key, "yabause_frameskip") == 0) {
                v->value = "disabled";
                return true;
            }
            return false;
        }
        case RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE:
            *(bool *)data = false;
            return true;
        default:
            return false;
    }
}

static void video_cb(const void *data, unsigned w, unsigned h, size_t pitch) {
    if (!data || w == 0 || h == 0) return;
    if (w != g_w || h != g_h) {
        free(g_fb);
        g_fb = (uint8_t *)malloc(w * h * 3);
        g_w = w; g_h = h;
    }
    const uint8_t *src = (const uint8_t *)data;
    for (unsigned y = 0; y < h; y++) {
        const uint8_t *row = src + y * pitch;
        uint8_t *dst = g_fb + y * w * 3;
        if (g_pixfmt == RETRO_PIXEL_FORMAT_XRGB8888) {
            const uint32_t *p = (const uint32_t *)row;
            for (unsigned x = 0; x < w; x++) {
                uint32_t v = p[x];
                dst[x*3+0] = (v >> 16) & 0xFF;
                dst[x*3+1] = (v >> 8) & 0xFF;
                dst[x*3+2] = v & 0xFF;
            }
        } else if (g_pixfmt == RETRO_PIXEL_FORMAT_RGB565) {
            const uint16_t *p = (const uint16_t *)row;
            for (unsigned x = 0; x < w; x++) {
                uint16_t v = p[x];
                dst[x*3+0] = ((v >> 11) & 0x1F) * 255 / 31;
                dst[x*3+1] = ((v >> 5) & 0x3F) * 255 / 63;
                dst[x*3+2] = (v & 0x1F) * 255 / 31;
            }
        } else {
            const uint16_t *p = (const uint16_t *)row;
            for (unsigned x = 0; x < w; x++) {
                uint16_t v = p[x];
                dst[x*3+0] = ((v >> 10) & 0x1F) * 255 / 31;
                dst[x*3+1] = ((v >> 5) & 0x1F) * 255 / 31;
                dst[x*3+2] = (v & 0x1F) * 255 / 31;
            }
        }
    }
}

static void audio_sample_cb(int16_t l, int16_t r) { (void)l; (void)r; }
static size_t audio_batch_cb(const int16_t *data, size_t frames) { (void)data; return frames; }
static void input_poll_cb(void) {}
static int16_t input_state_cb(unsigned port, unsigned dev, unsigned idx, unsigned id) {
    (void)idx;
    if (port != 0 || dev != RETRO_DEVICE_JOYPAD) return 0;
    for (int i = 0; i < g_npress; i++) {
        if (g_cur_frame >= g_presses[i].f0 && g_cur_frame <= g_presses[i].f1 && g_presses[i].btn == (int)id) {
            return 1;
        }
    }
    return 0;
}

static void save_ppm(const char *path) {
    if (!g_fb || !g_w || !g_h) return;
    FILE *f = fopen(path, "wb");
    if (!f) return;
    fprintf(f, "P6\n%u %u\n255\n", g_w, g_h);
    fwrite(g_fb, 1, g_w * g_h * 3, f);
    fclose(f);
    printf("[frame %4d] Saved %ux%u -> %s\n", g_cur_frame, g_w, g_h, path);
}

static int parse_btn(const char *s) {
    if (strcmp(s, "start") == 0) return RETRO_DEVICE_ID_JOYPAD_START;
    if (strcmp(s, "a") == 0) return RETRO_DEVICE_ID_JOYPAD_A;
    if (strcmp(s, "b") == 0) return RETRO_DEVICE_ID_JOYPAD_B;
    if (strcmp(s, "c") == 0) return RETRO_DEVICE_ID_JOYPAD_X;
    if (strcmp(s, "y") == 0) return RETRO_DEVICE_ID_JOYPAD_Y;
    if (strcmp(s, "x") == 0) return RETRO_DEVICE_ID_JOYPAD_X;
    if (strcmp(s, "l") == 0) return 10;
    if (strcmp(s, "r") == 0) return 11;
    if (strcmp(s, "l2") == 0) return 12;
    if (strcmp(s, "r2") == 0) return 13;
    if (strcmp(s, "up") == 0) return RETRO_DEVICE_ID_JOYPAD_UP;
    if (strcmp(s, "down") == 0) return RETRO_DEVICE_ID_JOYPAD_DOWN;
    if (strcmp(s, "left") == 0) return RETRO_DEVICE_ID_JOYPAD_LEFT;
    if (strcmp(s, "right") == 0) return RETRO_DEVICE_ID_JOYPAD_RIGHT;
    return -1;
}

int main(int argc, char **argv) {
    if (argc < 5) {
        fprintf(stderr, "Usage: %s <core.dylib> <disc.cue> <out_dir> <total_frames> [press:f0:f1:btn | snap:f:name]...\n", argv[0]);
        return 1;
    }
    const char *env_sys = getenv("RETROARCH_SYSTEM_DIR");
    const char *env_sav = getenv("RETROARCH_SAVE_DIR");
    if (env_sys && *env_sys) g_sysdir = env_sys;
    if (env_sav && *env_sav) g_savedir = env_sav;

    const char *core_path = argv[1];
    const char *cue_path  = argv[2];
    const char *out_dir   = argv[3];
    int total_frames = atoi(argv[4]);

    for (int i = 5; i < argc; i++) {
        if (strncmp(argv[i], "press:", 6) == 0 && g_npress < 64) {
            int f0, f1; char bname[32];
            if (sscanf(argv[i] + 6, "%d:%d:%31s", &f0, &f1, bname) == 3) {
                g_presses[g_npress++] = (PressCmd){f0, f1, parse_btn(bname)};
            }
        } else if (strncmp(argv[i], "snap:", 5) == 0 && g_nsnap < 64) {
            int fr; char sname[64];
            if (sscanf(argv[i] + 5, "%d:%63s", &fr, sname) == 2) {
                SnapCmd sc; sc.frame = fr; strncpy(sc.name, sname, 63); sc.name[63] = 0;
                g_snaps[g_nsnap++] = sc;
            }
        }
    }

    void *lib = dlopen(core_path, RTLD_NOW);
    if (!lib) { fprintf(stderr, "dlopen failed: %s\n", dlerror()); return 2; }

    void (*r_set_env)(bool (*)(unsigned, void *)) = dlsym(lib, "retro_set_environment");
    void (*r_set_vid)(void (*)(const void *, unsigned, unsigned, size_t)) = dlsym(lib, "retro_set_video_refresh");
    void (*r_set_aud)(void (*)(int16_t, int16_t)) = dlsym(lib, "retro_set_audio_sample");
    void (*r_set_audb)(size_t (*)(const int16_t *, size_t)) = dlsym(lib, "retro_set_audio_sample_batch");
    void (*r_set_poll)(void (*)(void)) = dlsym(lib, "retro_set_input_poll");
    void (*r_set_inp)(int16_t (*)(unsigned, unsigned, unsigned, unsigned)) = dlsym(lib, "retro_set_input_state");
    void (*r_init)(void) = dlsym(lib, "retro_init");
    bool (*r_load)(const struct retro_game_info *) = dlsym(lib, "retro_load_game");
    void (*r_run)(void) = dlsym(lib, "retro_run");
    void (*r_set_port)(unsigned, unsigned) = dlsym(lib, "retro_set_controller_port_device");
    void (*r_unload)(void) = dlsym(lib, "retro_unload_game");
    void (*r_deinit)(void) = dlsym(lib, "retro_deinit");

    r_set_env(env_cb);
    r_set_vid(video_cb);
    r_set_aud(audio_sample_cb);
    r_set_audb(audio_batch_cb);
    r_set_poll(input_poll_cb);
    r_set_inp(input_state_cb);
    r_init();

    struct retro_game_info gi = { cue_path, NULL, 0, NULL };
    if (!r_load(&gi)) {
        fprintf(stderr, "retro_load_game failed for %s\n", cue_path);
        return 3;
    }
    if (r_set_port) r_set_port(0, RETRO_DEVICE_JOYPAD);
    printf("Loaded Saturn disc %s via %s (running %d frames)...\n", cue_path, core_path, total_frames);

    for (g_cur_frame = 0; g_cur_frame <= total_frames; g_cur_frame++) {
        r_run();
        for (int s = 0; s < g_nsnap; s++) {
            if (g_snaps[s].frame == g_cur_frame) {
                char path[512];
                snprintf(path, sizeof(path), "%s/%s.ppm", out_dir, g_snaps[s].name);
                save_ppm(path);
            }
        }
    }

    r_unload();
    r_deinit();
    free(g_fb);
    dlclose(lib);
    printf("Headless Saturn run completed cleanly!\n");
    return 0;
}
