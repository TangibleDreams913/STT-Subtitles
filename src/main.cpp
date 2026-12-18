#include <QCoreApplication>
#include <QDir>
#include <QFileInfo>
#include <QGuiApplication>
#include <QImage>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickWindow>
#include <QTimer>

#include <cstdio>

#include "worker/WorkerClient.h"

namespace {

void writeLine(std::FILE *stream, const QString &line)
{
    const QByteArray bytes = line.toUtf8();
    std::fwrite(bytes.constData(), 1, static_cast<size_t>(bytes.size()), stream);
    std::fputc('\n', stream);
    std::fflush(stream);
}

// Headless smoke check: start QGuiApplication -> spawn sidecar -> ready -> ping ->
// pong -> graceful shutdown. The interactive QML shell is added in the next step.
int runSmoke(QGuiApplication &app, WorkerClient &worker)
{
    bool finished = false;
    bool succeeded = false;

    auto fail = [&](const QString &message, int code) {
        if (finished)
            return;
        finished = true;
        writeLine(stderr, QStringLiteral("SMOKE_FAIL ") + message);
        app.exit(code);
    };

    QTimer watchdog;
    watchdog.setSingleShot(true);
    QObject::connect(&watchdog, &QTimer::timeout, &app, [&]() {
        fail(QStringLiteral("timeout waiting for the sidecar handshake"), 2);
    });

    QObject::connect(&worker, &WorkerClient::logLine, &app, [](const QString &line) {
        writeLine(stderr, QStringLiteral("[worker] ") + line);
    });
    QObject::connect(&worker, &WorkerClient::errorOccurred, &app, [](const QString &message) {
        writeLine(stderr, QStringLiteral("[bridge] ") + message);
    });
    QObject::connect(&worker, &WorkerClient::sidecarStateChanged, &app, [&]() {
        const QString state = worker.sidecarState();
        if (state == QStringLiteral("ready")) {
            writeLine(stdout, QStringLiteral("[smoke] sidecar ready; sending ping"));
            worker.ping();
        } else if (state == QStringLiteral("failed")) {
            fail(QStringLiteral("state=failed: ") + worker.lastError(), 1);
        }
    });
    QObject::connect(&worker, &WorkerClient::requestFailed, &app,
                     [&](const QString &id, const QString &code, const QString &message) {
                         fail(QStringLiteral("request %1 failed (%2): %3")
                                  .arg(id, code, message),
                              1);
                     });
    QObject::connect(&worker, &WorkerClient::pongReceived, &app, [&]() {
        if (finished)
            return;
        finished = true;
        succeeded = true;
        watchdog.stop();
        writeLine(stdout, QStringLiteral("SMOKE_OK protocol=%1 worker=%2 %3")
                              .arg(worker.protocolVersion())
                              .arg(worker.workerVersion(), worker.lastPong()));
        worker.shutdown();
        app.exit(0);
    });

    watchdog.start(15000);
    worker.start();
    if (worker.sidecarState() == QStringLiteral("failed"))
        return 1;

    const int rc = app.exec();
    return succeeded ? 0 : rc;
}

} // namespace

int main(int argc, char *argv[])
{
    QGuiApplication app(argc, argv);
    QCoreApplication::setApplicationName(QStringLiteral("STT Subtitles"));
    QCoreApplication::setApplicationVersion(QStringLiteral("0.1.0"));
    QCoreApplication::setOrganizationName(QStringLiteral("STTSubtitles"));

    WorkerClient worker;
    if (app.arguments().contains(QStringLiteral("--smoke-test")))
        return runSmoke(app, worker);

    const QStringList arguments = app.arguments();
    QString screenshotPath;
    const int screenshotArg = arguments.indexOf(QStringLiteral("--screenshot"));
    if (screenshotArg >= 0) {
        if (screenshotArg + 1 >= arguments.size()) {
            writeLine(stderr, QStringLiteral("--screenshot requires an output path"));
            return 2;
        }
        screenshotPath = arguments.at(screenshotArg + 1);
    }

    QObject::connect(&worker, &WorkerClient::logLine, &app, [](const QString &line) {
        writeLine(stderr, QStringLiteral("[worker] ") + line);
    });
    QObject::connect(&worker, &WorkerClient::errorOccurred, &app, [](const QString &message) {
        writeLine(stderr, QStringLiteral("[bridge] ") + message);
    });

    QQmlApplicationEngine engine;
    engine.rootContext()->setContextProperty(QStringLiteral("worker"), &worker);
    QObject::connect(
        &engine, &QQmlApplicationEngine::objectCreationFailed, &app,
        []() { QCoreApplication::exit(-1); }, Qt::QueuedConnection);
    engine.loadFromModule(QStringLiteral("SttSubtitles"), QStringLiteral("Main"));
    if (engine.rootObjects().isEmpty()) {
        writeLine(stderr, QStringLiteral("Failed to load the QML shell"));
        return 1;
    }

    auto *window = qobject_cast<QQuickWindow *>(engine.rootObjects().constFirst());
    QObject::connect(&app, &QCoreApplication::aboutToQuit, &worker, &WorkerClient::shutdown);
    // The interactive shell verifies the full round-trip as soon as the sidecar
    // announces itself; the smoke path does the same via its own handler.
    QObject::connect(&worker, &WorkerClient::ready, &app, [&worker]() { worker.ping(); });
    worker.start();

    if (!screenshotPath.isEmpty() && window) {
        // Development helper: capture the neutral shell once the sidecar has had
        // time to connect, then close the window like a normal user would.
        QTimer::singleShot(1600, &app, [&app, &worker, window, screenshotPath]() {
            const QFileInfo info(screenshotPath);
            QDir().mkpath(info.absolutePath());
            const QImage image = window->grabWindow();
            if (image.isNull() || !image.save(info.absoluteFilePath())) {
                writeLine(stderr, QStringLiteral("Failed to save screenshot to ") + info.absoluteFilePath());
                app.exit(3);
                return;
            }
            writeLine(stdout, QStringLiteral("SCREENSHOT_OK sidecar=%1 path=%2")
                                   .arg(worker.sidecarState(), QDir::toNativeSeparators(info.absoluteFilePath())));
            window->close();
        });
    }

    return app.exec();
}
