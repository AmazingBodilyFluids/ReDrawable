// Keyboard-on-e-ink feel test (not part of the app). A K1 keyboard (shortcut row, keys, touchpad
// strip) on the tablet screen. Keys fire when the finger lifts and type into a line on the tablet
// itself; nothing is sent to the PC. The Feedback row switches the e-paper update mode of the
// whole screen, so the same taps can be compared in UI, Animation, Content and Pen mode, and with
// key highlights off. Logs touch-to-frame times (app side only: the panel's own refresh comes on
// top). Exit with the Exit key, or it quits by itself after KT_MINUTES (default 15).
#include <QGuiApplication>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickWindow>
#include <QQuickItem>
#include <QMetaEnum>
#include <QScreen>
#include <QSocketNotifier>
#include <QTimer>
#include <QElapsedTimer>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <dlfcn.h>
#include <unistd.h>

extern const char *KT_QML;

static int sigpipe_fd[2];
static void on_signal(int) { char c = 1; (void)!write(sigpipe_fd[1], &c, 1); }
static QElapsedTimer clk;

static void on_message(QtMsgType, const QMessageLogContext &, const QString &msg) {
    fprintf(stderr, "%8lld %s\n", (long long)clk.elapsed(), msg.toUtf8().constData());
}

// Same as the companion's make_pen_mode_item (main.cpp): reMarkable's EPScreenModeItem from the
// epaper scene-graph plugin, created through its exported constructor and checked before use.
static QQuickItem *make_mode_item(QQuickItem *parent) {
    void *lib = dlopen("/usr/lib/plugins/scenegraph/libqsgepaper.so", RTLD_NOW | RTLD_NOLOAD);
    if (!lib) { fprintf(stderr, "kt: epaper plugin not loaded\n"); return nullptr; }
    using Ctor = void (*)(void *, QQuickItem *);
    auto ctor = reinterpret_cast<Ctor>(dlsym(lib, "_ZN16EPScreenModeItemC1EP10QQuickItem"));
    if (!ctor) { fprintf(stderr, "kt: EPScreenModeItem not found\n"); return nullptr; }
    void *mem = ::operator new(4096);
    memset(mem, 0, 4096);
    ctor(mem, parent);
    auto *item = static_cast<QQuickItem *>(mem);
    const QMetaObject *mo = item->metaObject();
    int pi = mo->indexOfProperty("mode");
    if (strcmp(mo->className(), "EPScreenModeItem") != 0 || pi < 0 || !mo->property(pi).isEnumType()) {
        fprintf(stderr, "kt: unexpected class %s\n", mo->className());
        item->setVisible(false);
        return nullptr;
    }
    auto fit = [item, parent] { item->setPosition(QPointF(0, 0)); item->setSize(parent->size()); };
    fit();
    QObject::connect(parent, &QQuickItem::widthChanged, item, fit);
    QObject::connect(parent, &QQuickItem::heightChanged, item, fit);
    return item;
}

int main(int argc, char **argv) {
    clk.start();
    setvbuf(stdout, nullptr, _IOLBF, 0);
    setvbuf(stderr, nullptr, _IONBF, 0);
    qInstallMessageHandler(on_message);
    QGuiApplication app(argc, argv);
    if (pipe(sigpipe_fd) == 0) {
        for (int s : {SIGTERM, SIGHUP, SIGINT}) std::signal(s, on_signal);
        auto *sn = new QSocketNotifier(sigpipe_fd[0], QSocketNotifier::Read, &app);
        QObject::connect(sn, &QSocketNotifier::activated, &app, [] { QGuiApplication::quit(); });
    }
    std::signal(SIGPIPE, SIG_IGN);
    int minutes = getenv("KT_MINUTES") ? atoi(getenv("KT_MINUTES")) : 15;
    QTimer::singleShot(minutes * 60000, &app, [] { fprintf(stderr, "kt: time is up\n"); QGuiApplication::quit(); });

    QQmlApplicationEngine engine;
    engine.rootContext()->setContextProperty("ktRot", getenv("KT_ROT") ? atoi(getenv("KT_ROT")) : 3);
    engine.loadData(QByteArray(KT_QML));
    if (engine.rootObjects().isEmpty()) { fprintf(stderr, "kt: QML failed to load\n"); return 2; }
    auto *w = qobject_cast<QQuickWindow *>(engine.rootObjects().first());
    if (!w) return 2;
    QScreen *scr = QGuiApplication::primaryScreen();
    QRect g = scr ? scr->geometry() : QRect();
    if (w->width() <= 0 || w->height() <= 0) {
        if (g.width() <= 0 || g.height() <= 0) g = QRect(0, 0, 1620, 2160);
        w->setGeometry(g);
    }
    w->show();
    fprintf(stderr, "kt: window %dx%d\n", w->width(), w->height());
    QObject::connect(w, &QQuickWindow::frameSwapped, w, [w] {
        static int n = 0;
        // every frame: QML logs the time from the last key event to this frame
        QMetaObject::invokeMethod(w, "swapped", Qt::QueuedConnection);
        if (n++ != 0) return;
        QMetaObject::invokeMethod(w, [w] {
            auto *area = w->findChild<QQuickItem *>("ink");
            if (!area) { fprintf(stderr, "kt: no ink item\n"); return; }
            QQuickItem *pm = make_mode_item(area);
            if (!pm) return;
            QMetaEnum e = pm->metaObject()->property(pm->metaObject()->indexOfProperty("mode")).enumerator();
            QStringList keys;
            for (int i = 0; i < e.keyCount(); i++) keys << QString("%1=%2").arg(e.key(i)).arg(e.value(i));
            fprintf(stderr, "kt: modes %s\n", qPrintable(keys.join(" ")));
            for (auto [key, prop] : {std::pair{"Pen", "modePen"}, {"UI", "modeUI"}, {"Animation", "modeAnim"}, {"Content", "modeContent"}, {"Mono", "modeMono"}}) {
                bool ok = false;
                int v = e.keyToValue(key, &ok);
                w->setProperty(prop, ok ? v : -1);
            }
            w->setProperty("modeItem", QVariant::fromValue<QObject *>(pm));
        }, Qt::QueuedConnection);
    }, Qt::DirectConnection);
    int rc = app.exec();
    fprintf(stderr, "kt: exit\n");
    return rc;
}
