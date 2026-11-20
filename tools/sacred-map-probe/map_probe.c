#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <stdarg.h>
#include <string.h>

#define QUEST_BEGIN_VA 0x00AABF18u
#define QUEST_END_VA   0x00AABF1Cu
#define QUEST_STRIDE   0x124u
#define JOURNAL_BEGIN_VA 0x00AAD3A4u
#define JOURNAL_END_VA   0x00AAD3A8u
#define JOURNAL_STRIDE   0x174u

static volatile LONG g_running = 0;
static volatile LONG g_sequence = 0;
static HANDLE g_thread = NULL;
static CRITICAL_SECTION g_log_lock;

typedef struct FogPattern {
    int record;
    int anchor;
    unsigned char bytes[132];
} FogPattern;

static const FogPattern g_patterns[] = {
    {330, 32, {0x00,0x00,0x00,0x00,0x00,0x00,0x03,0x00,0x00,0x80,0x07,0x00,0x00,0xC0,0x8F,0x03,0x00,0xC0,0xFF,0x07,0x00,0x80,0xFF,0x0F,0x00,0xC0,0xFF,0x0F,0x00,0xE0,0xFF,0x0F,0x06,0xE0,0xFF,0x3F,0x3F,0xE0,0xFF,0x7F,0x7F,0xE0,0xFF,0x7F,0xFF,0xE0,0xFF,0x7F,0xFF,0xF0,0xFF,0x7F,0xFF,0xF6,0xFF,0x7F,0xFF,0xFF,0xFF,0x7F,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0x7F,0xFF,0xFF,0xFF,0x3E,0xFF,0xFF,0xFF,0x18,0xFF,0xFF,0xFF,0x00,0xFF,0xFF,0xFF,0x01,0xFF,0xFF,0xFF,0x01,0xF8,0xFF,0xFF,0x01,0xF8,0xFF,0xF1,0x00,0xF8,0xFF,0x61,0x00,0xF8,0xFF,0x03,0x00,0xF8,0xFF,0x03,0x00,0xF8,0xFF,0x07,0x00,0xF0,0xFF,0x07,0x00,0xE0,0xFF,0x0F,0x00}},
    {2362, 52, {0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x3F,0x00,0x00,0xC0,0xFF,0x1F,0x00,0xE0,0xFF,0x3F,0x00,0xF0,0xFF,0x7F,0x00,0xF0,0xFF,0xFF,0x00,0xF8,0xFF,0xFF,0x00,0xFC,0xFF,0xFF,0xF0,0xFF,0xFF,0xFF,0xFC,0xFF,0xFF,0xFF,0xFE,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF}},
    {2974, 0, {0xFF,0xFF,0x1F,0x00,0xFF,0xFF,0x0F,0x00,0xFF,0xFF,0x07,0x00,0xFF,0xFF,0x07,0x00,0xFF,0xFF,0x03,0x00,0xFF,0xFF,0x01,0x00,0xFF,0xFF,0x00,0x00,0xFF,0x7F,0x00,0x00,0xFF,0x3F,0x00,0x00,0xFF,0x1F,0x00,0x00,0xFF,0x1F,0x00,0x00,0xFF,0x1F,0x00,0x00,0xFF,0x1F,0x00,0x00,0xFF,0x1F,0x00,0x00,0xFF,0x0F,0x00,0x00,0xFF,0x0F,0x00,0x00,0xFF,0x07,0x00,0x00,0xFF,0x07,0x00,0x00,0xFF,0x01,0x00,0x00,0xFF,0x00,0x00,0x00,0x01,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x01,0x00,0x00,0x00,0x01,0x00,0x00,0x00,0x01,0x00,0x00,0x00,0x01,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00}},
    {3510, 0, {0x00,0x00,0x80,0xFF,0x00,0x00,0x80,0xFF,0x00,0x00,0x80,0xFF,0x00,0x00,0x80,0xFF,0x00,0x00,0x80,0xFF,0x00,0x00,0xC0,0xFF,0x00,0x00,0xC0,0xFF,0x00,0x00,0xE0,0xFF,0x00,0x00,0xE0,0xFF,0x00,0x00,0xE0,0xFF,0x00,0x00,0xE0,0xFF,0x00,0x00,0xC0,0xFF,0x00,0x00,0xC0,0xFF,0x00,0x00,0xC0,0xFF,0x00,0x00,0x80,0xFF,0x00,0x00,0x00,0xFF,0x00,0x00,0x00,0xFC,0x00,0x00,0x00,0xC0,0x00,0x00,0x00,0x80,0x00,0x00,0x00,0x80,0x00,0x00,0x00,0x80,0x00,0x00,0x00,0xC0,0x00,0x00,0x00,0xC0,0x00,0x00,0x00,0xE0,0x00,0x00,0x00,0xE0,0x00,0x00,0x00,0xF0,0x00,0x00,0x00,0xF0,0x00,0x00,0x00,0xF8,0x00,0x00,0x00,0xFC,0x00,0x00,0x00,0xFC,0x00,0x00,0x00,0xFE,0x00,0x00,0x00,0xFE}},
    {3986, 8, {0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0xFC,0x0F,0x00,0x00,0xFE,0x1F,0x00,0x00,0xFE,0x3F,0x00,0x00,0xFE,0x3F,0x00,0x00,0xFE,0x3F,0x00,0x00,0xFE,0x1F,0x00,0x00,0xFF,0x0F,0x00,0x80,0xFF,0x03,0x00,0x80,0xFF,0x01,0x00,0x80,0xFF,0x00,0x00,0x80,0x7F,0x00,0x00,0x00,0x3F,0x00,0x00,0x00,0xBF,0x7F,0x00,0x00,0xFF,0xFF,0x00,0x00,0xFF,0xFF,0x01,0x00,0xFF,0xFF,0x01,0x00,0xFF,0xFF,0x01,0x00,0xFF,0xFF,0x01,0x00,0xFE,0xFF,0x00,0x00,0xFC,0x7F,0x00,0x00,0x00,0x7F,0x00,0x00,0x00,0xFF,0x00,0x00,0x00,0x7F,0x00,0x00,0x00,0x7E,0x00,0x00,0x00,0x3C,0x00,0x00,0x00,0x18,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00}},
    {5560, 0, {0x00,0x00,0x00,0x00,0x80,0x3F,0x00,0x00,0xC0,0x7F,0x00,0x00,0xE0,0xFF,0x00,0x00,0xF0,0xFF,0x00,0x00,0xF0,0xFF,0x01,0x00,0xF8,0xFF,0x1F,0x00,0xF8,0xFF,0x1F,0x00,0xF8,0xFF,0x3F,0x00,0xF8,0xFF,0x3F,0x00,0xF0,0xFF,0x3F,0x00,0xF0,0xFF,0x3F,0x00,0xF0,0xFF,0x1F,0x00,0xE0,0xFF,0x0F,0x00,0xC0,0xFF,0x0F,0x00,0x80,0xFF,0x0F,0x00,0x80,0xFF,0x3F,0x00,0xC0,0xFF,0x3F,0x00,0xC0,0xFF,0x7F,0x00,0xC0,0xFF,0x7F,0x00,0xC0,0xFF,0x3F,0x00,0xC0,0xFF,0x3F,0x00,0xC0,0xFF,0x3F,0x00,0xC0,0xFF,0x1F,0x00,0x00,0xF7,0x07,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00}}
};

static void log_msg(const char* fmt, ...) {
    EnterCriticalSection(&g_log_lock);
    FILE* f = fopen("sacred_map_probe.log", "a");
    if (f) {
        SYSTEMTIME st;
        GetLocalTime(&st);
        fprintf(f, "[%02u:%02u:%02u.%03u] ", st.wHour, st.wMinute, st.wSecond, st.wMilliseconds);
        va_list args;
        va_start(args, fmt);
        vfprintf(f, fmt, args);
        va_end(args);
        fputc('\n', f);
        fclose(f);
    }
    LeaveCriticalSection(&g_log_lock);
}

static uintptr_t rebase_va(uintptr_t va) {
    return (uintptr_t)GetModuleHandleA(NULL) - 0x00400000u + va;
}

static uintptr_t get_hero(void) {
    uintptr_t om = 0, ctx = 0, arr = 0, arr_end = 0, hero = 0;
    uint32_t idx = 0;
    __try {
        om = *(uintptr_t*)rebase_va(0x00AD5C40u);
        ctx = *(uintptr_t*)rebase_va(0x0182EBE8u);
        if (!om || !ctx) return 0;
        idx = *(uint32_t*)(ctx + 0x14);
        arr = *(uintptr_t*)(om + 4);
        arr_end = *(uintptr_t*)(om + 8);
        if (!arr || idx == 0 || idx >= (uint32_t)((arr_end - arr) / 4)) return 0;
        hero = *(uintptr_t*)(arr + idx * 4);
    } __except (EXCEPTION_EXECUTE_HANDLER) { return 0; }
    return hero;
}

static void write_live_telemetry(uintptr_t hero) {
    char payload[512];
    int length = 0;
    DWORD written = 0;
    LONG sequence = InterlockedIncrement(&g_sequence);
    if (hero) {
        __try {
            int32_t x = *(int32_t*)(hero + 0x1C);
            int32_t y = *(int32_t*)(hero + 0x20);
            int32_t z = *(int32_t*)(hero + 0x24);
            length = snprintf(payload, sizeof(payload),
                "{\"protocol\":1,\"pid\":%lu,\"sequence\":%ld,"
                "\"hero_present\":true,\"x\":%ld,\"y\":%ld,\"z\":%ld}\n",
                (unsigned long)GetCurrentProcessId(), (long)sequence,
                (long)x, (long)y, (long)z);
        } __except (EXCEPTION_EXECUTE_HANDLER) {
            hero = 0;
        }
    }
    if (!hero) {
        length = snprintf(payload, sizeof(payload),
            "{\"protocol\":1,\"pid\":%lu,\"sequence\":%ld,"
            "\"hero_present\":false}\n",
            (unsigned long)GetCurrentProcessId(), (long)sequence);
    }
    if (length <= 0 || length >= (int)sizeof(payload)) return;

    HANDLE file = CreateFileA("sacred_map_live.json", GENERIC_WRITE,
                              FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                              CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE) return;
    if (WriteFile(file, payload, (DWORD)length, &written, NULL) && written == (DWORD)length) {
        FlushFileBuffers(file);
    }
    CloseHandle(file);
}

static void dump_position(uintptr_t hero) {
    static int32_t last_x = INT32_MIN, last_y = INT32_MIN;
    __try {
        int32_t x = *(int32_t*)(hero + 0x1C);
        int32_t y = *(int32_t*)(hero + 0x20);
        int32_t z = *(int32_t*)(hero + 0x24);
        if (x != last_x || y != last_y) {
            log_msg("POSITION hero=0x%08lX x=%ld y=%ld z=%ld sector_ptr=0x%08lX object_id=%lu",
                    (unsigned long)hero, (long)x, (long)y, (long)z,
                    (unsigned long)*(uintptr_t*)(hero + 0x14),
                    (unsigned long)*(uint32_t*)(hero + 0x0C));
            last_x = x;
            last_y = y;
        }
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        log_msg("POSITION read fault hero=0x%08lX", (unsigned long)hero);
    }
}

static int dump_objects(uintptr_t hero) {
    uintptr_t om = 0, begin = 0, end = 0;
    int32_t hero_x = 0, hero_y = 0;
    __try {
        om = *(uintptr_t*)rebase_va(0x00AD5C40u);
        if (!om) return 0;
        begin = *(uintptr_t*)(om + 4);
        end = *(uintptr_t*)(om + 8);
        hero_x = *(int32_t*)(hero + 0x1C);
        hero_y = *(int32_t*)(hero + 0x20);
    } __except (EXCEPTION_EXECUTE_HANDLER) { return 0; }
    if (!begin || end <= begin || (end - begin) % sizeof(uintptr_t)) return 0;

    size_t count = (end - begin) / sizeof(uintptr_t);
    if (count == 0 || count > 1000000) return 0;
    FILE* f = fopen("sacred_map_probe_objects.csv", "w");
    if (!f) return 0;
    fprintf(f, "slot,address,object_id,sector_address,x,y,z,delta_x,delta_y\n");

    size_t exported = 0;
    for (size_t i = 0; i < count; ++i) {
        __try {
            uintptr_t object = *(uintptr_t*)(begin + i * sizeof(uintptr_t));
            if (!object) continue;
            uint32_t object_id = *(uint32_t*)(object + 0x0C);
            uintptr_t sector = *(uintptr_t*)(object + 0x14);
            int32_t x = *(int32_t*)(object + 0x1C);
            int32_t y = *(int32_t*)(object + 0x20);
            int32_t z = *(int32_t*)(object + 0x24);
            if (x < -100000000 || x > 100000000 ||
                y < -100000000 || y > 100000000 ||
                z < -100000000 || z > 100000000) continue;
            fprintf(f, "%u,0x%08lX,%lu,0x%08lX,%ld,%ld,%ld,%ld,%ld\n",
                    (unsigned)i, (unsigned long)object, (unsigned long)object_id,
                    (unsigned long)sector, (long)x, (long)y, (long)z,
                    (long)(x - hero_x), (long)(y - hero_y));
            exported++;
        } __except (EXCEPTION_EXECUTE_HANDLER) { }
    }
    fclose(f);
    return exported > 0;
}

static int dump_quests(void) {
    static int diagnostics = 0;
    uintptr_t begin = 0, end = 0;
    __try {
        begin = *(uintptr_t*)rebase_va(QUEST_BEGIN_VA);
        end = *(uintptr_t*)rebase_va(QUEST_END_VA);
    } __except (EXCEPTION_EXECUTE_HANDLER) { return 0; }
    if (!begin || end <= begin || (end - begin) % QUEST_STRIDE) {
        if (diagnostics++ < 5) log_msg("QUESTS not ready begin=0x%08lX end=0x%08lX", (unsigned long)begin, (unsigned long)end);
        return 0;
    }
    size_t count = (end - begin) / QUEST_STRIDE;
    if (count < 100 || count > 2000) return 0;

    FILE* f = fopen("sacred_map_probe_quests.csv", "w");
    if (!f) return 0;
    fprintf(f, "index,qid,name,flags,setup,done,entered,trigger,on_enter,on_setup,on_exit,on_lose\n");
    __try {
        for (size_t i = 0; i < count; ++i) {
            unsigned char* e = (unsigned char*)(begin + i * QUEST_STRIDE);
            char name[65];
            memcpy(name, e + 4, 64);
            name[64] = 0;
            for (int k = 0; k < 64; ++k) if (name[k] == ',' || name[k] == '\r' || name[k] == '\n') name[k] = ' ';
            uint32_t flags = *(uint32_t*)(e + 0x120);
            fprintf(f, "%u,%ld,%s,%lu,%u,%u,%u,%ld,%ld,%ld,%ld,%ld\n",
                    (unsigned)i, (long)*(int32_t*)e, name, (unsigned long)flags,
                    !!(flags & 1), !!(flags & 2), !!(flags & 4),
                    (long)*(int32_t*)(e + 0x10C), (long)*(int32_t*)(e + 0x110),
                    (long)*(int32_t*)(e + 0x114), (long)*(int32_t*)(e + 0x118),
                    (long)*(int32_t*)(e + 0x11C));
        }
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        fclose(f);
        return 0;
    }
    fclose(f);
    log_msg("QUESTS exported count=%u begin=0x%08lX end=0x%08lX", (unsigned)count,
            (unsigned long)begin, (unsigned long)end);
    return 1;
}

static int dump_journal(void) {
    static int diagnostics = 0;
    uintptr_t begin = 0, end = 0;
    __try {
        begin = *(uintptr_t*)rebase_va(JOURNAL_BEGIN_VA);
        end = *(uintptr_t*)rebase_va(JOURNAL_END_VA);
    } __except (EXCEPTION_EXECUTE_HANDLER) { return 0; }
    if (!begin || end <= begin || (end - begin) % JOURNAL_STRIDE) {
        if (diagnostics++ < 5) log_msg("JOURNAL not ready begin=0x%08lX end=0x%08lX", (unsigned long)begin, (unsigned long)end);
        return 0;
    }
    size_t size = end - begin;
    size_t count = size / JOURNAL_STRIDE;
    if (count > 5000) return 0;
    FILE* f = fopen("sacred_map_probe_journal.bin", "wb");
    if (!f) return 0;
    __try { fwrite((void*)begin, 1, size, f); }
    __except (EXCEPTION_EXECUTE_HANDLER) { fclose(f); return 0; }
    fclose(f);
    log_msg("JOURNAL exported count=%u stride=0x174 begin=0x%08lX", (unsigned)count, (unsigned long)begin);
    return 1;
}

static int readable_page(DWORD p) {
    if (p & (PAGE_GUARD | PAGE_NOACCESS)) return 0;
    p &= 0xFF;
    return p == PAGE_READONLY || p == PAGE_READWRITE || p == PAGE_WRITECOPY ||
           p == PAGE_EXECUTE_READ || p == PAGE_EXECUTE_READWRITE || p == PAGE_EXECUTE_WRITECOPY;
}

static void dump_match(const FogPattern* pat, const unsigned char* hit, int ordinal) {
    char path[MAX_PATH];
    snprintf(path, sizeof(path), "sacred_map_probe_fog_r%d_%d.bin", pat->record, ordinal);
    FILE* f = fopen(path, "wb");
    if (f) {
        const unsigned char* start = hit >= (unsigned char*)0x800 ? hit - 0x800 : hit;
        __try { fwrite(start, 1, 0x1000, f); }
        __except (EXCEPTION_EXECUTE_HANDLER) { }
        fclose(f);
    }
    log_msg("FOG_MATCH record=%d address=0x%08lX dump=%s", pat->record, (unsigned long)hit, path);
}

static void scan_fog_patterns(void) {
    SYSTEM_INFO si;
    GetSystemInfo(&si);
    unsigned char* p = (unsigned char*)si.lpMinimumApplicationAddress;
    unsigned char* maxp = (unsigned char*)si.lpMaximumApplicationAddress;
    int total = 0;
    log_msg("FOG_SCAN begin patterns=%u", (unsigned)(sizeof(g_patterns) / sizeof(g_patterns[0])));
    while (p < maxp && InterlockedCompareExchange(&g_running, 1, 1)) {
        MEMORY_BASIC_INFORMATION mbi;
        if (!VirtualQuery(p, &mbi, sizeof(mbi))) break;
        unsigned char* base = (unsigned char*)mbi.BaseAddress;
        SIZE_T size = mbi.RegionSize;
        if (mbi.State == MEM_COMMIT && readable_page(mbi.Protect) && size >= 128) {
            __try {
                for (size_t pi = 0; pi < sizeof(g_patterns) / sizeof(g_patterns[0]); ++pi) {
                    const FogPattern* pat = &g_patterns[pi];
                    const unsigned char* anchor = pat->bytes + pat->anchor;
                    unsigned char* cur = base;
                    unsigned char* limit = base + size - 128;
                    int ordinal = 0;
                    while (cur <= limit) {
                        void* found = memchr(cur + pat->anchor, anchor[0], (size_t)(limit - cur + 1));
                        if (!found) break;
                        unsigned char* hit = (unsigned char*)found - pat->anchor;
                        if (hit >= base && hit <= limit && memcmp(hit + pat->anchor, anchor, 16) == 0 &&
                            memcmp(hit, pat->bytes, 128) == 0) {
                            dump_match(pat, hit, ordinal++);
                            total++;
                            if (ordinal >= 4) break;
                        }
                        cur = hit + 1;
                    }
                }
            } __except (EXCEPTION_EXECUTE_HANDLER) { }
        }
        if ((uintptr_t)base + size <= (uintptr_t)p) break;
        p = base + size;
    }
    log_msg("FOG_SCAN end matches=%d", total);
}

static DWORD WINAPI probe_thread(LPVOID unused) {
    (void)unused;
    log_msg("START module_base=0x%08lX pid=%lu", (unsigned long)GetModuleHandleA(NULL), (unsigned long)GetCurrentProcessId());
    uintptr_t hero = 0;
    int quests_done = 0, journal_done = 0;
    for (int wait = 0; InterlockedCompareExchange(&g_running, 1, 1); ++wait) {
        hero = get_hero();
        write_live_telemetry(hero);
        if (hero) {
            dump_position(hero);
            if (!quests_done) quests_done = dump_quests();
            if (!journal_done) journal_done = dump_journal();
            if (wait % 20 == 0) dump_objects(hero);
            /* O scan integral fica desativado durante a calibracao de posicao.
               Ele sera reativado apenas sobre a regiao de memoria confirmada. */
        }
        Sleep(250);
    }
    log_msg("STOP");
    return 0;
}

BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, LPVOID reserved) {
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(instance);
        InitializeCriticalSection(&g_log_lock);
        DeleteFileA("sacred_map_probe.log");
        DeleteFileA("sacred_map_probe_quests.csv");
        DeleteFileA("sacred_map_probe_journal.bin");
        DeleteFileA("sacred_map_probe_objects.csv");
        InterlockedExchange(&g_running, 1);
        g_thread = CreateThread(NULL, 0, probe_thread, NULL, 0, NULL);
    } else if (reason == DLL_PROCESS_DETACH) {
        InterlockedExchange(&g_running, 0);
        if (g_thread) {
            WaitForSingleObject(g_thread, 1500);
            CloseHandle(g_thread);
            g_thread = NULL;
        }
        DeleteCriticalSection(&g_log_lock);
    }
    return TRUE;
}
