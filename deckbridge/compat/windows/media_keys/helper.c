/* Observe media and volume keys injected inside the Stream Deck Wine prefix.
 *
 * Wine delivers SendInput keyboard events only to Wine windows; native Linux
 * players never see them. A WH_KEYBOARD_LL hook observes the injected
 * VK_MEDIA_* and VK_VOLUME_* key-down events (LLKHF_INJECTED) and forwards a fixed command to
 * the DeckBridge daemon. Events are never swallowed, so Windows applications in
 * the prefix keep their behavior. The helper waits for StreamDeck.exe and exits
 * with it; it accepts no arguments and executes nothing.
 */
#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <windows.h>
#include <tlhelp32.h>
#include <stdlib.h>
#include <string.h>

#define MAGIC "DBM1"
#define QUEUE_SIZE 16
#define WAIT_FOR_APP_MS 180000
#define IO_TIMEOUT_MS 3000

static CRITICAL_SECTION lock;
static HANDLE ready;
static unsigned short queue[QUEUE_SIZE];
static unsigned head, count;

static unsigned short command_for(DWORD vk)
{
    switch (vk) {
    case VK_MEDIA_PLAY_PAUSE: return 1;
    case VK_MEDIA_NEXT_TRACK: return 2;
    case VK_MEDIA_PREV_TRACK: return 3;
    case VK_MEDIA_STOP: return 4;
    case VK_VOLUME_MUTE: return 5;
    case VK_VOLUME_DOWN: return 6;
    case VK_VOLUME_UP: return 7;
    default: return 0;
    }
}

static LRESULT CALLBACK keyboard(int code, WPARAM message, LPARAM data)
{
    if (code == HC_ACTION && (message == WM_KEYDOWN || message == WM_SYSKEYDOWN)) {
        const KBDLLHOOKSTRUCT *key = (const KBDLLHOOKSTRUCT *)data;
        unsigned short command = command_for(key->vkCode);
        if (command && (key->flags & LLKHF_INJECTED)) {
            /* Never block the input thread: enqueue, or drop when the queue is full. */
            EnterCriticalSection(&lock);
            if (count < QUEUE_SIZE) {
                queue[(head + count++) % QUEUE_SIZE] = command;
                SetEvent(ready);
            }
            LeaveCriticalSection(&lock);
        }
    }
    return CallNextHookEx(NULL, code, message, data);
}

static unsigned short port(void)
{
    char text[8], *end;
    DWORD length = GetEnvironmentVariableA("DECKBRIDGE_MEDIA_KEYS_PORT", text, sizeof(text));
    if (!length) return 1846;
    if (length >= sizeof(text)) return 0;
    unsigned long value = strtoul(text, &end, 10);
    return *end || !value || value > 65535 ? 0 : (unsigned short)value;
}

/* A closed peer (daemon restart) is readable with EOF before anything is sent, so
 * reconnecting here cannot duplicate a delivered command. */
static BOOL stale(SOCKET connection)
{
    fd_set readable;
    struct timeval now = {0, 0};
    char probe;
    FD_ZERO(&readable);
    FD_SET(connection, &readable);
    if (select(0, &readable, NULL, NULL, &now) != 1) return FALSE;
    return recv(connection, &probe, 1, MSG_PEEK) <= 0;
}

static BOOL exchange(SOCKET *connection, unsigned short command)
{
    char frame[8], reply[8];
    int done = 0;
    if (*connection != INVALID_SOCKET && stale(*connection)) {
        closesocket(*connection);
        *connection = INVALID_SOCKET;
    }
    if (*connection == INVALID_SOCKET) {
        struct sockaddr_in address = {0};
        DWORD timeout = IO_TIMEOUT_MS;
        unsigned short target = port();
        if (!target) return FALSE;
        *connection = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
        if (*connection == INVALID_SOCKET) return FALSE;
        setsockopt(*connection, SOL_SOCKET, SO_RCVTIMEO, (const char *)&timeout, sizeof(timeout));
        setsockopt(*connection, SOL_SOCKET, SO_SNDTIMEO, (const char *)&timeout, sizeof(timeout));
        address.sin_family = AF_INET;
        address.sin_port = htons(target);
        address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        if (connect(*connection, (struct sockaddr *)&address, sizeof(address)) == SOCKET_ERROR)
            return FALSE;
    }
    memcpy(frame, MAGIC, 4);
    frame[4] = (char)(command & 0xff);
    frame[5] = (char)(command >> 8);
    frame[6] = frame[7] = 0;
    if (send(*connection, frame, sizeof(frame), 0) != (int)sizeof(frame)) return FALSE;
    while (done < (int)sizeof(reply)) {
        int got = recv(*connection, reply + done, (int)sizeof(reply) - done, 0);
        if (got <= 0) return FALSE;
        done += got;
    }
    return memcmp(reply, MAGIC, 4) == 0;
}

static DWORD WINAPI forward(void *unused)
{
    SOCKET connection = INVALID_SOCKET;
    (void)unused;
    for (;;) {
        unsigned short command = 0;
        WaitForSingleObject(ready, INFINITE);
        EnterCriticalSection(&lock);
        if (count) {
            command = queue[head];
            head = (head + 1) % QUEUE_SIZE;
            if (--count) SetEvent(ready);
        }
        LeaveCriticalSection(&lock);
        /* One attempt per key press; a failed delivery is dropped, never replayed. */
        if (command && !exchange(&connection, command) && connection != INVALID_SOCKET) {
            closesocket(connection);
            connection = INVALID_SOCKET;
        }
    }
    return 0;
}

static HANDLE wait_for_app(void)
{
    DWORD start = GetTickCount();
    do {
        HANDLE snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
        if (snapshot != INVALID_HANDLE_VALUE) {
            PROCESSENTRY32W entry = {.dwSize = sizeof(entry)};
            for (BOOL more = Process32FirstW(snapshot, &entry); more;
                    more = Process32NextW(snapshot, &entry)) {
                if (!lstrcmpiW(entry.szExeFile, L"StreamDeck.exe")) {
                    HANDLE process = OpenProcess(SYNCHRONIZE, FALSE, entry.th32ProcessID);
                    if (process) {
                        CloseHandle(snapshot);
                        return process;
                    }
                }
            }
            CloseHandle(snapshot);
        }
        Sleep(500);
    } while (GetTickCount() - start < WAIT_FOR_APP_MS);
    return NULL;
}

int WINAPI WinMain(HINSTANCE instance, HINSTANCE previous, LPSTR arguments, int show)
{
    WSADATA wsa;
    HANDLE single, app, worker;
    HHOOK hook;
    MSG message;
    (void)previous; (void)arguments; (void)show;
    single = CreateMutexW(NULL, TRUE, L"Local\\DeckBridgeMediaKeys");
    if (!single || GetLastError() == ERROR_ALREADY_EXISTS) return 0;
    if (WSAStartup(MAKEWORD(2, 2), &wsa)) return 1;
    if (!(app = wait_for_app())) return 2;
    InitializeCriticalSection(&lock);
    if (!(ready = CreateEventW(NULL, FALSE, FALSE, NULL))) return 3;
    if (!(worker = CreateThread(NULL, 0, forward, NULL, 0, NULL))) return 3;
    CloseHandle(worker);
    if (!(hook = SetWindowsHookExW(WH_KEYBOARD_LL, keyboard, instance, 0))) return 4;
    for (;;) {
        DWORD result = MsgWaitForMultipleObjects(1, &app, FALSE, INFINITE, QS_ALLINPUT);
        if (result != WAIT_OBJECT_0 + 1) break; /* StreamDeck.exe ended, or a wait failed. */
        while (PeekMessageW(&message, NULL, 0, 0, PM_REMOVE)) {
            if (message.message == WM_QUIT) goto done;
            DispatchMessageW(&message);
        }
    }
done:
    UnhookWindowsHookEx(hook);
    return 0;
}
