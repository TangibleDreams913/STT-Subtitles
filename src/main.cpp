#include <QCoreApplication>
#include <QDir>
#include <QFileInfo>
#include <QGuiApplication>
#include <QImage>
#include <QJsonArray>
#include <QJsonObject>
#include <QJsonValue>
#include <QQmlApplicationEngine>
#include <QQmlContext>
#include <QQuickWindow>
#include <QQuickStyle>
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

// Development-only headless realtime probe (Phase C): exercises the C++ bridge
// with the production sidecar's audio/session/subtitle events. Audio playback
// is driven separately (e.g. experiments/play_fixture.py) and this probe is
// restricted to the user's headphones loopback endpoint.
int runRealtimeProbe(QGuiApplication &app, WorkerClient &worker, const QStringList &arguments)
{
    const QString allowedDevice = QStringLiteral("扬声器 (2- Realtek(R) Audio)");

    auto argumentValue = [&](const QString &flag, const QString &fallback) -> QString {
        const int index = arguments.indexOf(flag);
        if (index >= 0 && index + 1 < arguments.size())
            return arguments.at(index + 1);
        return fallback;
    };
    const QString language = argumentValue(QStringLiteral("--language"), QStringLiteral("zh"));
    bool secondsOk = false;
    int seconds = argumentValue(QStringLiteral("--seconds"), QStringLiteral("12")).toInt(&secondsOk);
    if (!secondsOk || seconds <= 0 || seconds > 3600) {
        writeLine(stderr, QStringLiteral("--seconds must be an integer between 1 and 3600"));
        return 2;
    }

    bool finished = false;
    bool succeeded = false;
    QString sessionId;
    QString deviceListRequestId;
    QString sessionStartRequestId;
    QString stopRequestId;
    int finalCount = 0;
    int partialCount = 0;

    auto fail = [&](const QString &message, int code) {
        if (finished)
            return;
        finished = true;
        writeLine(stderr, QStringLiteral("REALTIME_PROBE_FAIL ") + message);
        worker.shutdown();
        app.exit(code);
    };

    QTimer watchdog;
    watchdog.setSingleShot(true);
    QObject::connect(&watchdog, &QTimer::timeout, &app, [&]() {
        fail(QStringLiteral("overall timeout"), 2);
    });

    QTimer stopTimer;
    stopTimer.setSingleShot(true);
    QObject::connect(&stopTimer, &QTimer::timeout, &app, [&]() {
        if (finished)
            return;
        writeLine(stdout, QStringLiteral("[probe] stopping session"));
        stopRequestId = worker.request(QStringLiteral("session.stop"), QJsonObject(), 15000);
        if (stopRequestId.isEmpty())
            fail(QStringLiteral("could not send session.stop"), 1);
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
            writeLine(stdout, QStringLiteral("[probe] sidecar ready; listing devices"));
            deviceListRequestId = worker.request(QStringLiteral("audio.listDevices"), QJsonObject(), 10000);
            if (deviceListRequestId.isEmpty())
                fail(QStringLiteral("could not request audio.listDevices"), 1);
        } else if (state == QStringLiteral("failed")) {
            fail(QStringLiteral("state=failed: ") + worker.lastError(), 1);
        }
    });
    QObject::connect(&worker, &WorkerClient::requestFailed, &app,
                     [&](const QString &id, const QString &code, const QString &message) {
                         Q_UNUSED(id);
                         fail(QStringLiteral("request failed (%1): %2").arg(code, message), 1);
                     });
    QObject::connect(&worker, &WorkerClient::responseReceived, &app,
                     [&](const QString &id, const QString &method, const QJsonObject &result) {
                         Q_UNUSED(id);
                         if (method == QStringLiteral("audio.listDevices")) {
                             const QJsonArray devices = result.value(QStringLiteral("devices")).toArray();
                             QJsonObject chosen;
                             for (const QJsonValue &value : devices) {
                                 const QJsonObject device = value.toObject();
                                 if (device.value(QStringLiteral("name")).toString() == allowedDevice) {
                                     chosen = device;
                                     break;
                                 }
                             }
                             if (chosen.isEmpty()) {
                                 fail(QStringLiteral("allowed headphones loopback endpoint not found"), 1);
                                 return;
                             }
                             writeLine(stdout, QStringLiteral("[probe] using device [%1] %2")
                                                    .arg(chosen.value(QStringLiteral("index")).toInt())
                                                    .arg(allowedDevice));
                             QJsonObject params;
                             params.insert(QStringLiteral("deviceIndex"), chosen.value(QStringLiteral("index")).toInt());
                             params.insert(QStringLiteral("deviceName"), allowedDevice);
                             params.insert(QStringLiteral("language"), language);
                             sessionStartRequestId = worker.request(QStringLiteral("session.start"), params, 10000);
                             if (sessionStartRequestId.isEmpty())
                                 fail(QStringLiteral("could not send session.start"), 1);
                         } else if (method == QStringLiteral("session.start")) {
                             sessionId = result.value(QStringLiteral("sessionId")).toString();
                             writeLine(stdout, QStringLiteral("[probe] session.start sessionId=%1").arg(sessionId));
                         } else if (method == QStringLiteral("session.stop")) {
                             if (finished)
                                 return;
                             finished = true;
                             succeeded = true;
                             watchdog.stop();
                             writeLine(stdout, QStringLiteral("REALTIME_PROBE_OK finals=%1 partials=%2")
                                                    .arg(finalCount)
                                                    .arg(partialCount));
                             worker.shutdown();
                             app.exit(0);
                         }
                     });
    QObject::connect(&worker, &WorkerClient::eventReceived, &app,
                     [&](const QString &name, const QJsonObject &data) {
                         if (name == QStringLiteral("session.state")) {
                             const QString state = data.value(QStringLiteral("state")).toString();
                             writeLine(stdout, QStringLiteral("[probe] state=%1").arg(state));
                             if (state == QStringLiteral("listening")) {
                                 writeLine(stdout, QStringLiteral("[probe] listening asrDevice=%1 language=%2")
                                                        .arg(data.value(QStringLiteral("asrDevice")).toString(),
                                                             data.value(QStringLiteral("language")).toString()));
                                 stopTimer.start(seconds * 1000);
                             } else if (state == QStringLiteral("error")) {
                                 const QJsonObject error = data.value(QStringLiteral("error")).toObject();
                                 fail(QStringLiteral("session error %1: %2")
                                          .arg(error.value(QStringLiteral("code")).toString(),
                                               error.value(QStringLiteral("message")).toString()),
                                      1);
                             }
                         } else if (name == QStringLiteral("subtitle.partial")) {
                             ++partialCount;
                             writeLine(stdout, QStringLiteral("[partial u=%1 r=%2] %3")
                                                    .arg(data.value(QStringLiteral("utteranceId")).toString())
                                                    .arg(data.value(QStringLiteral("revision")).toInt())
                                                    .arg(data.value(QStringLiteral("text")).toString()));
                         } else if (name == QStringLiteral("subtitle.final")) {
                             ++finalCount;
                             writeLine(stdout, QStringLiteral("[final u=%1] %2")
                                                    .arg(data.value(QStringLiteral("utteranceId")).toString(),
                                                         data.value(QStringLiteral("text")).toString()));
                         }
                     });

    watchdog.start((seconds + 120) * 1000);
    worker.start();
    if (worker.sidecarState() == QStringLiteral("failed"))
        return 1;
    const int rc = app.exec();
    return succeeded ? 0 : rc;
}

} // namespace

int main(int argc, char *argv[])
{
    // SidebarButton customises Button's background/contentItem; the Windows
    // native Controls style does not allow that. Use the non-native Basic style.
    QQuickStyle::setStyle(QStringLiteral("Basic"));
    QGuiApplication app(argc, argv);
    QCoreApplication::setApplicationName(QStringLiteral("STT Subtitles"));
    QCoreApplication::setApplicationVersion(QStringLiteral("0.1.0"));
    QCoreApplication::setOrganizationName(QStringLiteral("STTSubtitles"));

    WorkerClient worker;
    if (app.arguments().contains(QStringLiteral("--smoke-test")))
        return runSmoke(app, worker);
    if (app.arguments().contains(QStringLiteral("--realtime-probe")))
        return runRealtimeProbe(app, worker, app.arguments());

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
