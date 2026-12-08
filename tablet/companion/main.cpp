// rmpp-companion: optional tablet-side screen for the PC bridge (reMarkable Paper Pro, and the
// reMarkable 1 and 2 from the same source, built with their own SDKs).
//
// Runs only while the PC app keeps it open: xochitl is stopped by run.sh and restarted when
// this exits. Draws calibration crosshairs, a status line, the active-area outline and an
// ink preview that is never saved. Renders through reMarkable's documented Qt Quick
// "epaper" backend (developer.remarkable.com/documentation/qt_epaper).
//
// Control: one command per line on stdin (from the PC over SSH):
//   rot N            content rotation in 90-degree clockwise steps (3 = landscape, left side up)
//   mode targets|ink|blank
//   next N           highlight crosshair N (1..9, reading order); 0 = none
//   status TEXT      status line
//   area U0 V0 U1 V1 active-area outline in view fractions
//   clear            wipe the ink
//   snap W X Y X Y.. replace the current/last stroke with a clean shape (digitizer fractions)
//   panel left|right|both|off [FRAC]   side panels with shortcut buttons, FRAC of the view width each
//   panelopen L [R]  which panels are unfolded (left, right)
//   panelshow P M T  per kind (shortcut panels, mask, tracing): always|hover. hover: a folded panel's button shows only
//                    while the pen hovers along that edge
//   fingersonly P M T  per kind, 0|1: only fingers press that panel and its button, the pen draws through
//   state pen 0|1 snap 0|1        button states owned by the PC
//   toast TEXT       short message: in the open shortcut panel, else a pill at the bottom edge
//   asleep 0|1       (from main.cpp itself) the PC has been silent for 10 min on Wi-Fi: "Waiting for the PC"
//   unlatch          show all hold keys released (the PC released them)
//   light PCT        front light level for the bar under the panel (-1 hides it)
// Back to the PC, on stdout: "ACT:<action>" for panel buttons and finger gestures
// (undo, redo, smaller, bigger, brush, eraser, zoomin, zoomout, fit, down/up KEY, pen 0|1, snap 0|1).
//   quit
//   alive            Wi-Fi sessions only, every 20 s: the PC is still there (see Rest below)
//   linger N         a silent PC is waited for N seconds (Follow the cable: it will come back on Wi-Fi)
//   handover         the PC is about to come back over the other link: stay up to 20 s without it
//   attached, eof    from the session relay below: a new SSH session took over; the old one closed
// Exits on stdin EOF or 5 s without "ping" (PC gone), the power button, SIGTERM/SIGHUP/SIGINT.
//
// Two ways to run. Plain (commands on stdin), as above. And split, which is what run.sh does: the
// screen runs apart from any SSH session with `--fifo PATH` (commands from that FIFO, output to the
// log file), and each SSH session runs `rmpp-companion --session LOCKDIR LOG` to join them. That
// lets the session move between Wi-Fi and the cable while the screen stays up.

#include <QGuiApplication>
#include <QFontDatabase>
#include <QQmlContext>
#include <QQmlApplicationEngine>
#include <QQuickWindow>
#include <QScreen>
#include <QMetaEnum>
#include <QQuickItem>
#include <QElapsedTimer>
#include <QSocketNotifier>
#include <QTimer>
#include <QDir>
#include <QDateTime>
#include <QRegularExpression>
#include <QFile>
#include <QVariant>

#include <cerrno>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <dlfcn.h>
#include <fcntl.h>
#include <linux/input.h>
#include <poll.h>
#include <string>
#include <sys/inotify.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <unistd.h>

#include "name_font.h"

// QML console output: "ACT:..." lines are actions for the PC and go to stdout on their own line;
// everything else goes to stderr as before ("LOG:" marks our own diagnostics).
// Front light from the light bar under the panel: set here at once, so dragging along the bar
// doesn't wait for the PC, which is told afterwards ("ACT:lightset PCT") to keep the setting.
static const char *FRONTLIGHT = "/sys/class/backlight/rm_frontlight";
static void set_light(int pct) {
    char path[96];
    snprintf(path, sizeof path, "%s/max_brightness", FRONTLIGHT);
    FILE *f = fopen(path, "r");
    int top = 0;
    if (f) { if (fscanf(f, "%d", &top) != 1) top = 0; fclose(f); }
    if (top <= 0) return;
    snprintf(path, sizeof path, "%s/brightness", FRONTLIGHT);
    if ((f = fopen(path, "w"))) { fprintf(f, "%d\n", (top * pct + 50) / 100); fclose(f); }
    // bl_power: 0 = lit, 4 = powered down. Brightness alone does nothing while it is powered down.
    snprintf(path, sizeof path, "%s/bl_power", FRONTLIGHT);
    if ((f = fopen(path, "w"))) { fprintf(f, "%d\n", pct > 0 ? 0 : 4); fclose(f); }
}

static void on_message(QtMsgType, const QMessageLogContext &, const QString &msg) {
    QByteArray m = msg.toUtf8();
    // Our own lines begin with their marker. A marker further in (a QML error quoting a label,
    // say) is ordinary text, never an action for the PC.
    if (m.startsWith("LIGHT:")) {
        int pct = atoi(m.constData() + 6);
        pct = pct < 0 ? 0 : pct > 100 ? 100 : pct;
        set_light(pct);
        fprintf(stdout, "ACT:lightset %d\n", pct);
        fflush(stdout);
        return;
    }
    if (m.startsWith("ACT:")) { fprintf(stdout, "%s\n", m.constData()); fflush(stdout); return; }
    if (m.startsWith("LOG:")) { fprintf(stderr, "companion: %s\n", m.constData() + 4); return; }
    fprintf(stderr, "%s\n", m.constData());
}

// Wi-Fi sessions: the PC says "alive" every 20 s, because no silence ends such a session. When
// that stops (PC asleep, crashed, out of range) the tablet keeps the screen, but:
//   after 45 s    the screen says "Wi-Fi connection lost", until the PC is heard again;
//   after 1 min   a "quiet" mark in run.sh's lock folder lets a new session take over;
//   after 10 min  it rests: front light off and Wi-Fi power saving back on, until the PC is
//                 heard again. Nothing is restarted, and the power button still ends the session.
static const char *QUIET_MARK = "/tmp/rmpp-companion.lock/quiet";
struct Rest {
    bool beats = false, quiet = false, asleep = false, lost = false;
    int bl_power = -1;
    QElapsedTimer pc;
};
static int read_int(const char *path) {
    FILE *f = fopen(path, "r");
    int v = -1;
    if (f) { if (fscanf(f, "%d", &v) != 1) v = -1; fclose(f); }
    return v;
}
// The cable's network on the tablet: usb0, and a second one (usb1) for the other kind of PC driver
// (seen on a Paper Pro with firmware 3.30). 1 = a cable carries a link, 0 = none does, -1 = can't tell.
static int cable_state() {
    int seen = -1;
    for (int i = 0; i < 4; i++) {
        char p[64];
        snprintf(p, sizeof p, "/sys/class/net/usb%d/carrier", i);
        int v = read_int(p);
        if (v == 1) return 1;
        if (v == 0) seen = 0;
    }
    return seen;
}

// The tablet's battery (Ted, 2026-12-08): the first power supply of type "Battery" under
// /sys/class/power_supply (its name differs between models). The PC is told "ACT:battery PCT STATUS"
// when either changes, and every 5 minutes so a PC that joined later knows it too. The screen says
// "Tablet battery low" when the level falls to 15% and again at 5% while not charging.
struct Battery { QString dir; int pct = -1; QString status; qint64 sentAt = 0; int warned = 100; };
static QString sysfs_text(const QString &path) {
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly)) return QString();
    return QString::fromUtf8(f.readAll()).trimmed();
}
static void battery_check(Battery *b, QObject *root) {
    if (b->dir.isEmpty()) {
        QDir d("/sys/class/power_supply");
        for (const QString &n : d.entryList(QDir::Dirs | QDir::NoDotAndDotDot, QDir::Name))
            if (sysfs_text(d.filePath(n) + "/type") == "Battery" && !sysfs_text(d.filePath(n) + "/capacity").isEmpty()) {
                b->dir = d.filePath(n);
                fprintf(stderr, "companion: battery: %s\n", b->dir.toUtf8().constData());
                break;
            }
        if (b->dir.isEmpty()) return;
    }
    bool ok = false;
    int pct = sysfs_text(b->dir + "/capacity").toInt(&ok);
    if (!ok || pct < 0 || pct > 100) return;
    QString st = sysfs_text(b->dir + "/status").toLower().replace(' ', '-');
    if (st.isEmpty() || st.contains(QRegularExpression("[^a-z-]"))) st = "unknown";
    qint64 now = QDateTime::currentMSecsSinceEpoch();
    if (pct != b->pct || st != b->status || now - b->sentAt > 300000) {
        fprintf(stdout, "ACT:battery %d %s\n", pct, st.toUtf8().constData());
        fflush(stdout);
        b->sentAt = now;
    }
    b->pct = pct; b->status = st;
    bool charging = st == "charging" || st == "full";
    if (charging || pct > 20) { b->warned = 100; return; }
    int level = pct <= 5 ? 5 : pct <= 15 ? 15 : 100;
    if (level < b->warned) {
        b->warned = level;
        QMetaObject::invokeMethod(root, "command", Q_ARG(QVariant, QString("say Tablet battery low (%1%)").arg(pct)));
    }
}

// The session moving between Wi-Fi and the cable (Ted, 2026-12-06: no restart of the notebook app
// in between). "open" in run.sh's lock folder tells a new session it may join this screen.
static const char *OPEN_MARK = "/tmp/rmpp-companion.lock/open";
struct Link {
    int linger = 0;        // seconds a silent PC is waited for ("linger N"); 0 = the usual 5 s and out
    bool armed = false;    // "handover": the PC said it is coming back over the other link
    bool open = false;     // the mark is set
    bool waiting = false;  // the screen says so
};
static void link_open(Link *l) {
    if (l->open) return;
    l->open = true;
    FILE *f = fopen(OPEN_MARK, "w");
    if (f) fclose(f);
}
static void link_clear(Link *l, QObject *root) {
    if (l->open) unlink(OPEN_MARK);
    if (l->waiting) QMetaObject::invokeMethod(root, "command", Q_ARG(QVariant, QString("linkwait")));
    l->armed = l->open = l->waiting = false;
}

// ---------------------------------------------------------------------------- session relay
// `rmpp-companion --session LOCKDIR LOG [--attach] [--patient]`: what one SSH session from the PC
// runs. The PC's lines go into the FIFO LOCKDIR/in, the log's new lines go back to the PC.
//   --attach   the screen is already up: start at the end of the log and tell it ("attached")
//   --patient  Wi-Fi: the PC sends no pings, so the screen gets its ping every second from here,
//              and no stretch of silence on a stalled link ends the session
// The relay ends when the PC closes its side (then the screen is told "eof"), when another session
// takes its place (LOCKDIR/session names that one), or when the screen is gone. No Qt in here.
static long long now_ms() {
    timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000LL + t.tv_nsec / 1000000;
}
static int session_owner(const char *lock) {
    char p[200];
    snprintf(p, sizeof p, "%s/session", lock);
    return read_int(p);
}
static bool put_all(int fd, const char *d, size_t n) {   // non-blocking fd: short waits while it is full
    int tries = 0;
    while (n) {
        ssize_t w = write(fd, d, n);
        if (w > 0) { d += w; n -= size_t(w); tries = 0; continue; }
        if (w < 0 && (errno == EAGAIN || errno == EINTR) && ++tries < 300) { usleep(10000); continue; }
        return false;
    }
    return true;
}
static int session_main(int argc, char **argv) {
    const char *lock = nullptr, *log = nullptr;
    bool attach = false, patient = false;
    for (int i = 2; i < argc; i++) {
        if (!strcmp(argv[i], "--attach")) attach = true;
        else if (!strcmp(argv[i], "--patient")) patient = true;
        else if (!lock) lock = argv[i];
        else if (!log) log = argv[i];
    }
    if (!lock || !log) { fprintf(stderr, "usage: rmpp-companion --session LOCKDIR LOG [--attach] [--patient]\n"); return 2; }
    std::signal(SIGPIPE, SIG_IGN);
    char path[256];
    // The session before this one may still sit there (its PC side vanished without a word: a
    // pulled cable closes nothing). It is ended first, so only one relay feeds the screen.
    int me = getpid(), old = session_owner(lock);
    if (old > 1 && old != me) {
        char comm[64] = "";
        snprintf(path, sizeof path, "/proc/%d/comm", old);
        if (FILE *f = fopen(path, "r")) { if (!fgets(comm, sizeof comm, f)) comm[0] = 0; fclose(f); }
        if (!strncmp(comm, "rmpp-companion", 14)) kill(old, SIGTERM);
    }
    snprintf(path, sizeof path, "%s/session", lock);
    if (FILE *f = fopen(path, "w")) { fprintf(f, "%d\n", me); fclose(f); }
    snprintf(path, sizeof path, "%s/in", lock);
    mkfifo(path, 0600);   // whoever comes first makes it
    int in = open(path, O_RDWR | O_NONBLOCK | O_CLOEXEC);   // read-write: opening never waits for the other end
    if (in < 0) { printf("companion: session: can't open %s\n", path); return 2; }
    int lf = -1;
    for (int i = 0; i < 100 && (lf = open(log, O_RDONLY | O_CLOEXEC)) < 0; i++) usleep(50000);
    if (lf < 0) { printf("companion: session: can't open %s\n", log); return 2; }
    fcntl(1, F_SETFL, fcntl(1, F_GETFL) | O_NONBLOCK);   // a stalled link must not stall the pings
    std::string out, held, scan;
    if (attach) {
        lseek(lf, 0, SEEK_END);
        out = "companion: attached to the running screen\n";
        put_all(in, "attached\n", 9);
    }
    int ino = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
    if (ino >= 0 && inotify_add_watch(ino, log, IN_MODIFY) < 0) { close(ino); ino = -1; }
    static const char END[] = "companion: screen returned to xochitl";
    long long fed = now_ms(), checked = now_ms(), ended_at = 0;
    bool ended = false;
    char b[8192];
    for (;;) {
        pollfd p[3] = {{0, POLLIN, 0}, {ino, POLLIN, 0}, {out.empty() ? -1 : 1, POLLOUT, 0}};
        poll(p, 3, ino < 0 ? 20 : 250);
        // PC -> screen, whole lines only, so a ping never lands inside one
        if (p[0].revents & (POLLIN | POLLHUP | POLLERR)) {
            ssize_t n = read(0, b, sizeof b);
            if (n > 0) {
                held.append(b, size_t(n));
                size_t nl = held.rfind('\n');
                if (nl == std::string::npos && held.size() > 65536) nl = held.size() - 1;   // no line is this long
                if (nl != std::string::npos) {
                    if (!put_all(in, held.data(), nl + 1)) return 1;
                    held.erase(0, nl + 1);
                    fed = now_ms();
                }
            } else if (n == 0 || (errno != EAGAIN && errno != EINTR)) {
                // The PC closed its side. The screen decides what that means (it stays for a
                // hand-over); a relay that has been replaced says nothing.
                if (session_owner(lock) == me) put_all(in, "eof\n", 4);
                return 0;
            }
        }
        if (patient && now_ms() - fed >= 1000) { put_all(in, "ping\n", 5); fed = now_ms(); }
        // screen -> PC
        if (ino >= 0) while (read(ino, b, sizeof b) > 0) {}
        ssize_t n;
        while (!ended && out.size() < 65536 && (n = read(lf, b, sizeof b)) > 0) {
            out.append(b, size_t(n));
            scan.append(b, size_t(n));
            if (scan.find(END) != std::string::npos) { ended = true; ended_at = now_ms(); }
            if (scan.size() > 128) scan.erase(0, scan.size() - 64);
        }
        if (!out.empty()) {
            ssize_t w = write(1, out.data(), out.size());
            if (w > 0) out.erase(0, size_t(w));
            else if (w < 0 && errno != EAGAIN && errno != EINTR) return 1;   // nobody reads any more
        }
        if (ended && (out.empty() || now_ms() - ended_at > 2000)) return 0;
        if (now_ms() - checked >= 1000) {
            checked = now_ms();
            struct stat st;
            if (stat(lock, &st) != 0) return 0;                 // the screen is gone
            int owner = session_owner(lock);
            if (owner > 1 && owner != me) return 0;             // another session took this one's place
        }
    }
}

static void rest_set(Rest *r, QObject *root, bool asleep) {
    char path[96];
    snprintf(path, sizeof path, "%s/bl_power", FRONTLIGHT);
    FILE *f;
    if (asleep) {
        r->bl_power = read_int(path);
        if ((f = fopen(path, "w"))) { fprintf(f, "4\n"); fclose(f); }
    } else if (r->bl_power >= 0 && (f = fopen(path, "w"))) { fprintf(f, "%d\n", r->bl_power); fclose(f); }
    if (system(asleep ? "iw dev wlan0 set power_save on 2>/dev/null" : "iw dev wlan0 set power_save off 2>/dev/null") != 0) {}
    r->asleep = asleep;
    fprintf(stderr, asleep ? "companion: no word from the PC for 10 min, resting\n" : "companion: the PC is back\n");
    QMetaObject::invokeMethod(root, "command", Q_ARG(QVariant, QString(asleep ? "asleep 1" : "asleep 0")));
}
static void rest_heard(Rest *r, QObject *root) {
    r->pc.restart();
    if (r->quiet) { r->quiet = false; unlink(QUIET_MARK); }
    if (r->asleep) rest_set(r, root, false);
    if (r->lost) {
        r->lost = false;
        QMetaObject::invokeMethod(root, "command", Q_ARG(QVariant, QString("linklost 0")));
        // the same Wi-Fi session is back; a session that joined says how it is connected itself
        if (r->beats) QMetaObject::invokeMethod(root, "command", Q_ARG(QVariant, QString("say Wi-Fi connected")));
    }
}
static void rest_check(Rest *r, QObject *root) {
    if (!r->beats) return;
    qint64 ms = r->pc.elapsed();
    if (!r->lost && ms > 45 * 1000) {   // two heartbeats missed
        r->lost = true;
        fprintf(stderr, "companion: no word from the PC for 45 s\n");
        QMetaObject::invokeMethod(root, "command", Q_ARG(QVariant, QString("linklost 1")));
    }
    if (!r->quiet && ms > 60 * 1000) {
        r->quiet = true;
        FILE *f = fopen(QUIET_MARK, "w");
        if (f) fclose(f);
        fprintf(stderr, "companion: no word from the PC for 1 min\n");
    }
    if (!r->asleep && ms > 10 * 60 * 1000) rest_set(r, root, true);
}

// The firmware this runs on, for the log: the fast pen mode below leans on a class reMarkable does
// not document, so a failure after a tablet update should be traceable to the version.
static void log_firmware() {
    char line[256] = "", ver[128] = "?";
    if (FILE *f = fopen("/etc/os-release", "r")) {
        while (fgets(line, sizeof line, f))
            if (!strncmp(line, "IMG_VERSION=", 12)) {
                const char *v = line + 12 + (line[12] == '"');   // the value is quoted
                snprintf(ver, sizeof ver, "%s", v);
                break;
            }
        fclose(f);
    }
    ver[strcspn(ver, "\"\r\n")] = 0;
    char machine[128] = "?";
    if (FILE *f = fopen("/sys/devices/soc0/machine", "r")) {
        if (!fgets(machine, sizeof machine, f)) snprintf(machine, sizeof machine, "?");
        fclose(f);
    }
    machine[strcspn(machine, "\r\n")] = 0;
    fprintf(stderr, "companion: firmware %s on %s\n", ver, machine);
}

static int sigpipe[2];
static void on_signal(int) { char c = 1; (void)!write(sigpipe[1], &c, 1); }

static int open_input(const char *needle, char *path_out, size_t n) {
    for (int i = 0; i < 16; i++) {
        char path[64], name[128] = "";
        snprintf(path, sizeof path, "/dev/input/event%d", i);
        int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
        if (fd < 0) continue;
        ioctl(fd, EVIOCGNAME(sizeof name), name);
        if (strstr(name, needle)) {
            snprintf(path_out, n, "%s", path);
            return fd;
        }
        close(fd);
    }
    return -1;
}

extern const char *COMPANION_QML;

// Fast pen refresh. reMarkable's epaper scene-graph plugin (libqsgepaper.so, shipped in the
// official SDK) contains EPScreenModeItem: a QQuickItem whose `mode` property (enum keys Pen,
// Mono, Animation, UI, Content, Sleep) picks the e-ink update mode for the area it covers;
// xochitl uses it for low-latency ink. It is not registered with QML and not documented, so it
// is created here through its exported constructor and checked through Qt's meta-object system
// before use. Anything unexpected and the app simply keeps the default (slower) mode.
// COMPANION_NO_PENMODE=1 turns it off.
// A start that dies inside this function leaves TRYING behind, and every later start skips the
// fast mode (the slower default mode works without it) until the tablet restarts and /tmp is new.
static const char *TRYING = "/tmp/rmpp-companion/penmode.trying";
static QQuickItem *try_pen_mode_item(QQuickItem *parent);
static QQuickItem *make_pen_mode_item(QQuickItem *parent) {
    if (getenv("COMPANION_NO_PENMODE")) return nullptr;
    if (access(TRYING, F_OK) == 0) {
        fprintf(stderr, "companion: pen mode skipped: the last start crashed in it\n");
        return nullptr;
    }
    if (FILE *f = fopen(TRYING, "w")) fclose(f);
    QQuickItem *item = try_pen_mode_item(parent);
    if (!item) unlink(TRYING);   // refused in an orderly way: nothing to remember
    // Still here two seconds on, with frames drawn in the new mode: it works on this firmware.
    else QTimer::singleShot(2000, item, [] { unlink(TRYING); });
    return item;
}
static QQuickItem *try_pen_mode_item(QQuickItem *parent) {
    void *lib = dlopen("/usr/lib/plugins/scenegraph/libqsgepaper.so", RTLD_NOW | RTLD_NOLOAD);
    if (!lib) { fprintf(stderr, "companion: pen mode: epaper plugin not loaded\n"); return nullptr; }
    using Ctor = void (*)(void *, QQuickItem *);
    auto ctor = reinterpret_cast<Ctor>(dlsym(lib, "_ZN16EPScreenModeItemC1EP10QQuickItem"));
    if (!ctor) { fprintf(stderr, "companion: pen mode: EPScreenModeItem not found\n"); return nullptr; }
    // The class size is not public; this is far larger than a QQuickItem subclass needs.
    void *mem = ::operator new(4096);
    memset(mem, 0, 4096);
    ctor(mem, parent);
    auto *item = static_cast<QQuickItem *>(mem);
    const QMetaObject *mo = item->metaObject();
    int pi = mo->indexOfProperty("mode");
    if (strcmp(mo->className(), "EPScreenModeItem") != 0 || pi < 0 || !mo->property(pi).isEnumType()) {
        fprintf(stderr, "companion: pen mode: unexpected class %s, not used\n", mo->className());
        item->setVisible(false);
        return nullptr;
    }
    bool ok = false;
    int pen = mo->property(pi).enumerator().keyToValue("Pen", &ok);
    if (!ok) { fprintf(stderr, "companion: pen mode: no Pen mode\n"); item->setVisible(false); return nullptr; }
    item->setProperty("mode", pen);
    auto fit = [item, parent] { item->setPosition(QPointF(0, 0)); item->setSize(parent->size()); };
    fit();
    QObject::connect(parent, &QQuickItem::widthChanged, item, fit);
    QObject::connect(parent, &QQuickItem::heightChanged, item, fit);
    fprintf(stderr, "companion: pen mode on (mode %d = %s)\n", item->property("mode").toInt(),
            mo->property(pi).enumerator().valueToKey(item->property("mode").toInt()));
    return item;
}

// More EPScreenModeItems for single areas (the colour stickers), made the same way once the pen
// mode item has proved the class works on this firmware. QML places and sizes them.
static QQuickItem *make_area_mode_item(QQuickItem *parent, const char *key) {
    void *lib = dlopen("/usr/lib/plugins/scenegraph/libqsgepaper.so", RTLD_NOW | RTLD_NOLOAD);
    if (!lib) return nullptr;
    using Ctor = void (*)(void *, QQuickItem *);
    auto ctor = reinterpret_cast<Ctor>(dlsym(lib, "_ZN16EPScreenModeItemC1EP10QQuickItem"));
    if (!ctor) return nullptr;
    void *mem = ::operator new(4096);
    memset(mem, 0, 4096);
    ctor(mem, parent);
    auto *item = static_cast<QQuickItem *>(mem);
    const QMetaObject *mo = item->metaObject();
    int pi = mo->indexOfProperty("mode");
    if (strcmp(mo->className(), "EPScreenModeItem") != 0 || pi < 0 || !mo->property(pi).isEnumType()) {
        item->setVisible(false);
        return nullptr;
    }
    bool ok = false;
    int v = mo->property(pi).enumerator().keyToValue(key, &ok);
    if (!ok) { item->setVisible(false); return nullptr; }
    item->setProperty("mode", v);
    item->setPosition(QPointF(0, 0));
    item->setSize(QSizeF(0, 0));
    return item;
}

int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "--session")) return session_main(argc, argv);
    // --fifo PATH: commands come from that FIFO instead of stdin (run.sh --hold). Opened for
    // reading and writing, so it never reports EOF when a session's relay goes away.
    int cmd_fd = 0;
    for (int i = 1; i + 1 < argc; i++)
        if (!strcmp(argv[i], "--fifo")) {
            mkfifo(argv[i + 1], 0600);
            cmd_fd = open(argv[i + 1], O_RDWR | O_NONBLOCK | O_CLOEXEC);
            if (cmd_fd < 0) { fprintf(stderr, "companion: can't open %s\n", argv[i + 1]); return 2; }
        }
    // stdout/stderr go through a pipe to the PC; keep the e-paper engine's own prints in order
    // with ours instead of arriving in a block at exit.
    setvbuf(stdout, nullptr, _IOLBF, 0);
    setvbuf(stderr, nullptr, _IONBF, 0);
    qInstallMessageHandler(on_message);
    log_firmware();
    QGuiApplication app(argc, argv);
    if (pipe(sigpipe) == 0) {
        for (int s : {SIGTERM, SIGHUP, SIGINT}) std::signal(s, on_signal);
        auto *sn = new QSocketNotifier(sigpipe[0], QSocketNotifier::Read, &app);
        QObject::connect(sn, &QSocketNotifier::activated, &app, [] { QGuiApplication::quit(); });
    }
    std::signal(SIGPIPE, SIG_IGN);
    // an orderly exit (quit, EOF, a signal) inside those two seconds is not a failed start
    QObject::connect(&app, &QCoreApplication::aboutToQuit, &app, [] { unlink(TRYING); });

    QQmlApplicationEngine engine;
    // the app's name on the panel, in EB Garamond (OFL) as on the PC; only its ten letters are embedded
    QString nameFamily;
    int fid = QFontDatabase::addApplicationFontFromData(
        QByteArray::fromRawData(reinterpret_cast<const char *>(kNameFont), sizeof kNameFont));
    if (fid >= 0 && !QFontDatabase::applicationFontFamilies(fid).isEmpty())
        nameFamily = QFontDatabase::applicationFontFamilies(fid).first();
    else
        fprintf(stderr, "companion: name font didn't load\n");
    engine.rootContext()->setContextProperty("nameFamily", nameFamily);
    engine.loadData(QByteArray(COMPANION_QML));
    if (engine.rootObjects().isEmpty()) {
        fprintf(stderr, "companion: QML failed to load\n");
        return 2;
    }
    QObject *root = engine.rootObjects().first();
    if (auto *w = qobject_cast<QQuickWindow *>(root)) {
        QScreen *scr = QGuiApplication::primaryScreen();
        QRect g = scr ? scr->geometry() : QRect();
        fprintf(stderr, "companion: screen %dx%d dpr %.2f, scenegraph %s\n", g.width(), g.height(),
                scr ? scr->devicePixelRatio() : 0.0, qPrintable(QQuickWindow::sceneGraphBackend()));
        if (w->width() <= 0 || w->height() <= 0) {
            // Paper Pro panel, portrait; used only if the platform reports no screen size (the rM1 / rM2
            // report theirs, 1404 x 1872).
            if (g.width() <= 0 || g.height() <= 0) g = QRect(0, 0, 1620, 2160);
            w->setGeometry(g);
        }
        w->show();
        fprintf(stderr, "companion: window %dx%d, visible %d\n", w->width(), w->height(), int(w->isVisible()));
        // Proof that the scene graph actually reached the panel (logged once).
        QObject::connect(w, &QQuickWindow::frameSwapped, w, [w] {
            static int n = 0;
            if (n++ != 0) return;
            fprintf(stderr, "companion: first frame drawn (%dx%d)\n", w->width(), w->height());
            // The epaper plugin is certainly loaded by now; add the pen-mode area (GUI thread).
            QMetaObject::invokeMethod(w, [w] {
                if (auto *ink = w->findChild<QQuickItem *>("ink")) {
                    // Hand the item and its mode numbers to QML, which switches to Content mode
                    // briefly when the paper, tracing image or mask change (Pen mode only
                    // flushes on pen activity).
                    if (QQuickItem *pm = make_pen_mode_item(ink)) {
                        QMetaEnum e = pm->metaObject()->property(pm->metaObject()->indexOfProperty("mode")).enumerator();
                        for (auto [key, prop] : {std::pair{"Pen", "modePen"}, {"UI", "modeUI"}, {"Animation", "modeAnim"}, {"Content", "modeContent"}, {"Mono", "modeMono"}}) {
                            bool ok = false;
                            int v = e.keyToValue(key, &ok);
                            w->setProperty(prop, ok ? v : -1);
                        }
                        w->setProperty("penModeItem", QVariant::fromValue<QObject *>(pm));
                        // Colour stickers (Ted, 2026-12-07): in Hybrid the screen runs in Mono, which
                        // redraws a colour picture washed out after the Content pass showed it well. One
                        // Content-mode area per sticker keeps them in Content mode.
                        QVariantList areas;
                        for (int i = 0; i < 2; i++)
                            if (QQuickItem *a = make_area_mode_item(ink, "Content")) areas << QVariant::fromValue<QObject *>(a);
                        fprintf(stderr, "companion: sticker areas: %d\n", int(areas.size()));
                        w->setProperty("stickerModeItems", areas);
                    }
                } else fprintf(stderr, "companion: pen mode: ink item missing\n");
            }, Qt::QueuedConnection);
        }, Qt::DirectConnection);
    }

    // Pen: read in parallel with the PC stream (no grab). Digitizer -> panel pixels. The Paper
    // Pro's Elan digitizer runs with the panel; the rM1 / rM2 Wacom one is turned 270 degrees
    // (its X runs up the long side from the bottom, its Y to the right).
    char pen_path[64] = "";
    int pen_fd = open_input("marker", pen_path, sizeof pen_path);
    bool wacom = false;
    if (pen_fd < 0) wacom = (pen_fd = open_input("Wacom", pen_path, sizeof pen_path)) >= 0;
    input_absinfo ax{}, ay{}, ap{};
    if (pen_fd >= 0) {
        ioctl(pen_fd, EVIOCGABS(ABS_X), &ax);
        ioctl(pen_fd, EVIOCGABS(ABS_Y), &ay);
        ioctl(pen_fd, EVIOCGABS(ABS_PRESSURE), &ap);
        fprintf(stderr, "companion: pen %s X %d..%d Y %d..%d%s\n", pen_path, ax.minimum, ax.maximum,
                ay.minimum, ay.maximum, wacom ? " (turned 270)" : "");
    } else {
        fprintf(stderr, "companion: no pen device found\n");
    }
    const bool flip_x = getenv("COMPANION_FLIP_X"), flip_y = getenv("COMPANION_FLIP_Y");
    struct Pen { int x = 0, y = 0, p = 0; bool pen = false, rubber = false, touch = false; } pen;
    if (pen_fd >= 0) {
        auto *pn = new QSocketNotifier(pen_fd, QSocketNotifier::Read, &app);
        QObject::connect(pn, &QSocketNotifier::activated, &app, [&, root] {
            input_event evs[64];
            ssize_t r;
            while ((r = read(pen_fd, evs, sizeof evs)) > 0) {
                for (int i = 0; i < r / (ssize_t)sizeof(input_event); i++) {
                    const input_event &e = evs[i];
                    if (e.type == EV_ABS) {
                        if (e.code == ABS_X) pen.x = e.value;
                        else if (e.code == ABS_Y) pen.y = e.value;
                        else if (e.code == ABS_PRESSURE) pen.p = e.value;
                    } else if (e.type == EV_KEY) {
                        if (e.code == BTN_TOOL_PEN) pen.pen = e.value;
                        else if (e.code == BTN_TOOL_RUBBER) pen.rubber = e.value;
                        else if (e.code == BTN_TOUCH) pen.touch = e.value;
                    } else if (e.type == EV_SYN && e.code == SYN_REPORT) {
                        auto *win = qobject_cast<QQuickWindow *>(root);
                        double W = win ? win->width() : 1620, H = win ? win->height() : 2160;
                        double fx = double(pen.x - ax.minimum) / std::max(1, ax.maximum - ax.minimum);
                        double fy = double(pen.y - ay.minimum) / std::max(1, ay.maximum - ay.minimum);
                        if (wacom) { double t = fx; fx = fy; fy = 1 - t; }
                        if (flip_x) fx = 1 - fx;
                        if (flip_y) fy = 1 - fy;
                        double pr = double(pen.p) / std::max(1, ap.maximum);
                        QMetaObject::invokeMethod(root, "pen", Q_ARG(QVariant, fx * W), Q_ARG(QVariant, fy * H),
                                                  Q_ARG(QVariant, pr), Q_ARG(QVariant, pen.touch && pen.p > 0),
                                                  Q_ARG(QVariant, pen.rubber), Q_ARG(QVariant, pen.pen || pen.rubber));
                    }
                }
            }
        });
    }

    // Power button quits (hand the screen back).
    char pwr_path[64];
    int pwr_fd = open_input("powerkey", pwr_path, sizeof pwr_path);  // Paper Pro, rM2 ("snvs-powerkey")
    if (pwr_fd < 0) pwr_fd = open_input("gpio-keys", pwr_path, sizeof pwr_path);  // rM1: its buttons and power
    if (pwr_fd >= 0) {
        auto *wn = new QSocketNotifier(pwr_fd, QSocketNotifier::Read, &app);
        QObject::connect(wn, &QSocketNotifier::activated, &app, [pwr_fd] {
            input_event e;
            while (read(pwr_fd, &e, sizeof e) == sizeof e)
                if (e.type == EV_KEY && e.code == KEY_POWER && e.value == 1) QGuiApplication::quit();
        });
    }

    // Commands from the PC; EOF means the PC side is gone, so give the screen back.
    fcntl(cmd_fd, F_SETFL, fcntl(cmd_fd, F_GETFL) | O_NONBLOCK);
    auto *in = new QSocketNotifier(cmd_fd, QSocketNotifier::Read, &app);
    QByteArray *buf = new QByteArray;
    // The PC sends "ping" every second. A pulled cable or sleeping PC never produces EOF here,
    // so silence for 5 s also gives the screen (and the pen) back to xochitl.
    auto *heard = new QElapsedTimer;
    heard->start();
    auto *watchdog = new QTimer(&app);
    // The screen says why before it goes back to the notebook app (Ted): the cable's network on the
    // tablet without a carrier is a pulled cable; anything else is a PC that stopped answering.
    // With "linger" (Follow the cable) a silent PC is waited for instead: the screen stays, says
    // "Cable disconnected", and a session arriving over Wi-Fi may join it (the "open" mark).
    auto *link = new Link;
    unlink(OPEN_MARK);
    QObject::connect(watchdog, &QTimer::timeout, &app, [heard, root, watchdog, link] {
        qint64 ms = heard->elapsed();
        if (link->linger > 0 && !link->armed) {
            if (ms > 1500) link_open(link);   // one ping missed: a session arriving over Wi-Fi may join
            if (ms > 5000 && !link->waiting) {
                link->waiting = true;
                bool out = cable_state() == 0;
                fprintf(stderr, "companion: no keepalive from the PC for 5 s (%s), waiting up to %d s for it\n",
                        out ? "cable out" : "cable state unknown or in", link->linger);
                QMetaObject::invokeMethod(root, "command", Q_ARG(QVariant, QString(out ? "linkwait Cable disconnected" : "linkwait Waiting for the PC")));
            }
        }
        qint64 limit = link->armed ? 20000 : link->linger > 0 ? link->linger * 1000 : 5000;
        if (ms > limit) {
            watchdog->stop();
            bool cable_out = cable_state() == 0 && !link->waiting && !link->armed;
            fprintf(stderr, "companion: no keepalive from the PC for %d s (%s), exiting\n", int(limit / 1000),
                    cable_state() == 0 ? "cable out" : "cable state unknown or in");
            unlink(OPEN_MARK);
            QMetaObject::invokeMethod(root, "command", Q_ARG(QVariant, QString("linkwait")));
            QMetaObject::invokeMethod(root, "command", Q_ARG(QVariant, QString(cable_out ? "say Cable disconnected" : "say Connection to the PC lost")));
            QTimer::singleShot(1500, [] { QGuiApplication::quit(); });
        }
    });
    watchdog->start(1000);
    auto *rest = new Rest;
    rest->pc.start();
    auto *restTimer = new QTimer(&app);
    QObject::connect(restTimer, &QTimer::timeout, &app, [rest, root] { rest_check(rest, root); });
    restTimer->start(5000);
    auto *battery = new Battery;
    auto *batteryTimer = new QTimer(&app);
    QObject::connect(batteryTimer, &QTimer::timeout, &app, [battery, root] { battery_check(battery, root); });
    batteryTimer->start(30000);
    QTimer::singleShot(3000, &app, [battery, root] { battery_check(battery, root); });   // once the PC listens
    QObject::connect(in, &QSocketNotifier::activated, &app, [buf, root, in, heard, rest, link, cmd_fd] {
        char tmp[4096];
        ssize_t r;
        bool eof = false;
        while (true) {
            r = read(cmd_fd, tmp, sizeof tmp);
            if (r > 0) { buf->append(tmp, r); continue; }
            if (r == 0) eof = true;
            break;
        }
        int nl;
        while ((nl = buf->indexOf('\n')) >= 0) {
            QString line = QString::fromUtf8(buf->left(nl)).trimmed();
            buf->remove(0, nl + 1);
            if (line == "quit") { QGuiApplication::quit(); return; }
            if (line == "eof") {
                // A session's SSH side closed without "quit". Usually that is the PC gone, and the
                // screen goes back at once. During a hand-over, or with Follow the cable, it is the
                // old link ending: carry on, and the watchdog above decides how long to wait.
                if (link->armed || link->linger > 0) { fprintf(stderr, "companion: the session closed; waiting for the next one\n"); continue; }
                fprintf(stderr, "companion: the session closed, exiting\n");
                QGuiApplication::quit();
                return;
            }
            heard->restart();
            if (line == "ping") {   // on Wi-Fi these come from the session relay, not from the PC
                if ((link->open || link->waiting) && !link->armed) link_clear(link, root);   // the same session is back
                continue;
            }
            if (line.isEmpty()) continue;
            if (line == "handover") {
                link->armed = true;
                link_open(link);
                fprintf(stderr, "companion: the PC is moving to the other link\n");
                continue;
            }
            if (line == "attached") {
                link_clear(link, root);
                rest->beats = false;   // a Wi-Fi session says "alive" again at once; a cable one never does
                rest_heard(rest, root);
                fprintf(stderr, "companion: a new session joined this screen\n");
                continue;
            }
            if (line.startsWith("linger ")) {
                int n = line.mid(7).toInt();
                link->linger = n < 0 ? 0 : n > 120 ? 120 : n;
                if (!link->linger && !link->armed) link_clear(link, root);
                continue;
            }
            rest_heard(rest, root);
            if (line == "alive") { rest->beats = true; continue; }
            QMetaObject::invokeMethod(root, "command", Q_ARG(QVariant, line));
        }
        if (eof) { in->setEnabled(false); QGuiApplication::quit(); }
    });

    fprintf(stderr, "companion: ready\n");
    int rc = app.exec();
    fprintf(stderr, "companion: exiting (%d)\n", rc);
    return rc;
}
