#include <QtTest>

#include <QJsonArray>
#include <QJsonObject>

#include "WorkerClient.h"

namespace {

QJsonObject language(const QString &code, const QString &label)
{
    QJsonObject object;
    object.insert(QStringLiteral("code"), code);
    object.insert(QStringLiteral("label"), label);
    return object;
}

QJsonObject capabilitiesResult()
{
    QJsonObject asr;
    asr.insert(QStringLiteral("status"), QStringLiteral("available"));
    asr.insert(QStringLiteral("defaultLanguage"), QStringLiteral("auto"));
    asr.insert(QStringLiteral("languages"),
               QJsonArray{language(QStringLiteral("auto"), QStringLiteral("自动检测")),
                          language(QStringLiteral("zh"), QStringLiteral("中文（普通话）")),
                          language(QStringLiteral("en"), QStringLiteral("英语"))});

    QJsonObject translation;
    translation.insert(QStringLiteral("status"), QStringLiteral("available"));
    translation.insert(QStringLiteral("defaultTargetLanguage"), QStringLiteral("auto"));
    translation.insert(QStringLiteral("targetLanguages"),
                       QJsonArray{language(QStringLiteral("auto"), QStringLiteral("自动（中↔英）")),
                                  language(QStringLiteral("zh"), QStringLiteral("中文（普通话）")),
                                  language(QStringLiteral("en"), QStringLiteral("英语"))});

    QJsonObject engines;
    engines.insert(QStringLiteral("asr"), asr);
    engines.insert(QStringLiteral("translation"), translation);
    QJsonObject result;
    result.insert(QStringLiteral("engines"), engines);
    return result;
}

QJsonObject device(int index, const QString &name, bool isDefault)
{
    QJsonObject object;
    object.insert(QStringLiteral("index"), index);
    object.insert(QStringLiteral("name"), name);
    object.insert(QStringLiteral("isDefault"), isDefault);
    object.insert(QStringLiteral("sampleRate"), 48000);
    object.insert(QStringLiteral("channels"), 2);
    return object;
}

QJsonObject devicesResult(int defaultIndex = 39)
{
    QJsonObject result;
    result.insert(QStringLiteral("devices"),
                  QJsonArray{device(39, QStringLiteral("Headphones"), true),
                             device(38, QStringLiteral("Other output"), false)});
    result.insert(QStringLiteral("defaultIndex"), defaultIndex);
    return result;
}

QJsonObject model(const QString &name)
{
    QJsonObject object;
    object.insert(QStringLiteral("name"), name);
    object.insert(QStringLiteral("sizeBytes"), 1900000000.0);
    object.insert(QStringLiteral("modifiedAt"), QStringLiteral("2026-01-01T00:00:00Z"));
    return object;
}

QJsonObject modelsResult(bool available = true)
{
    QJsonObject result;
    result.insert(QStringLiteral("available"), available);
    result.insert(QStringLiteral("url"), QStringLiteral("http://127.0.0.1:11434"));
    if (available) {
        result.insert(QStringLiteral("models"),
                      QJsonArray{model(QStringLiteral("llama3.2:3b")),
                                 model(QStringLiteral("gemma3:12b"))});
    } else {
        result.insert(QStringLiteral("models"), QJsonArray());
        QJsonObject error;
        error.insert(QStringLiteral("code"), QStringLiteral("translation_unavailable"));
        error.insert(QStringLiteral("message"), QStringLiteral("ollama is down"));
        result.insert(QStringLiteral("error"), error);
    }
    return result;
}

QJsonObject sessionState(const QString &state)
{
    QJsonObject object;
    object.insert(QStringLiteral("sessionId"), QStringLiteral("s1"));
    object.insert(QStringLiteral("state"), state);
    return object;
}

} // namespace

class FakeWorkerClient : public WorkerClient
{
public:
    struct Call {
        QString id;
        QString method;
        QJsonObject params;
        int timeoutMs = 0;
    };

    QList<Call> calls;
    int nextId = 1;

    QString request(const QString &method, const QJsonObject &params = {},
                    int timeoutMs = 10000) override
    {
        Call call;
        call.id = QString::number(nextId++);
        call.method = method;
        call.params = params;
        call.timeoutMs = timeoutMs;
        calls.append(call);
        return call.id;
    }

    Call takeCall(const QString &method)
    {
        for (int i = 0; i < calls.size(); ++i) {
            if (calls.at(i).method == method)
                return calls.takeAt(i);
        }
        return {};
    }
};

class TestWorkerClientRealtime : public QObject
{
    Q_OBJECT

private slots:
    void optionsLoadWithDefaults();
    void startSessionBuildsParamsAndUpdatesCaptions();
    void translationFailureAndMissingModelDoNotStopSession();
    void requestFailureAllowsRetryAndSessionErrorIsReported();
    void refreshDevicesPreservesSelectionAndStaleEventsAreIgnored();
    void translationModelsUnavailableIsExposed();
};

void TestWorkerClientRealtime::optionsLoadWithDefaults()
{
    FakeWorkerClient worker;
    QSignalSpy captionsSpy(&worker, &WorkerClient::captionsChanged);

    worker.ready();
    const auto caps = worker.takeCall(QStringLiteral("capabilities"));
    const auto devices = worker.takeCall(QStringLiteral("audio.listDevices"));
    const auto models = worker.takeCall(QStringLiteral("translation.listModels"));
    QVERIFY(!caps.id.isEmpty());
    QVERIFY(!devices.id.isEmpty());
    QVERIFY(!models.id.isEmpty());
    QCOMPARE(caps.timeoutMs, 10000);
    QCOMPARE(models.timeoutMs, 15000);

    worker.responseReceived(caps.id, caps.method, capabilitiesResult());
    worker.responseReceived(devices.id, devices.method, devicesResult());
    worker.responseReceived(models.id, models.method, modelsResult());

    QCOMPARE(worker.devices().size(), 2);
    QCOMPARE(worker.selectedDeviceRow(), 0);
    QCOMPARE(worker.devices().at(0).toMap().value(QStringLiteral("name")).toString(),
             QStringLiteral("Headphones"));
    QCOMPARE(worker.languages().size(), 3);
    QCOMPARE(worker.languages().at(worker.selectedLanguageRow()).toMap()
                 .value(QStringLiteral("code")).toString(),
             QStringLiteral("auto"));
    QCOMPARE(worker.translationTargets().size(), 3);
    QCOMPARE(worker.translationTargets().at(worker.selectedTranslationTargetRow()).toMap()
                 .value(QStringLiteral("code")).toString(),
             QStringLiteral("auto"));
    QCOMPARE(worker.translationModels().size(), 2);
    QVERIFY(worker.translationModelsAvailable());
    QVERIFY(worker.translationModelsError().isEmpty());
    QCOMPARE(worker.selectedTranslationModelRow(), -1);
    QCOMPARE(worker.sessionState(), QStringLiteral("idle"));
    QVERIFY(worker.canStart());
    QVERIFY(!worker.canStop());
    QVERIFY(!worker.isRunning());
    QCOMPARE(worker.partialText(), QString());
    QVERIFY(worker.captions().isEmpty());
    QVERIFY(captionsSpy.isValid());
}

void TestWorkerClientRealtime::startSessionBuildsParamsAndUpdatesCaptions()
{
    FakeWorkerClient worker;
    worker.ready();
    worker.responseReceived(worker.takeCall(QStringLiteral("capabilities")).id,
                            QStringLiteral("capabilities"), capabilitiesResult());
    worker.responseReceived(worker.takeCall(QStringLiteral("audio.listDevices")).id,
                            QStringLiteral("audio.listDevices"), devicesResult());
    worker.responseReceived(worker.takeCall(QStringLiteral("translation.listModels")).id,
                            QStringLiteral("translation.listModels"), modelsResult());

    worker.setTranslationEnabled(true);
    worker.setSelectedLanguageRow(1);
    worker.setSelectedTranslationTargetRow(0);
    worker.setSelectedTranslationModelRow(0);
    QVERIFY(worker.startSession());
    const auto start = worker.takeCall(QStringLiteral("session.start"));
    QVERIFY(!start.id.isEmpty());
    QCOMPARE(start.params.value(QStringLiteral("deviceIndex")).toInt(), 39);
    QCOMPARE(start.params.value(QStringLiteral("deviceName")).toString(),
             QStringLiteral("Headphones"));
    QCOMPARE(start.params.value(QStringLiteral("language")).toString(), QStringLiteral("zh"));
    const QJsonObject translation = start.params.value(QStringLiteral("translation")).toObject();
    QVERIFY(translation.value(QStringLiteral("enabled")).toBool());
    QCOMPARE(translation.value(QStringLiteral("engine")).toString(), QStringLiteral("ollama"));
    QCOMPARE(translation.value(QStringLiteral("model")).toString(), QStringLiteral("llama3.2:3b"));
    QCOMPARE(translation.value(QStringLiteral("targetLanguage")).toString(), QStringLiteral("auto"));
    QCOMPARE(worker.sessionState(), QStringLiteral("starting"));
    QVERIFY(worker.canStop());
    QVERIFY(!worker.canStart());

    worker.responseReceived(start.id, start.method,
                            QJsonObject{{QStringLiteral("accepted"), true},
                                        {QStringLiteral("sessionId"), QStringLiteral("s1")}});
    worker.eventReceived(QStringLiteral("session.state"), sessionState(QStringLiteral("starting")));
    worker.eventReceived(QStringLiteral("session.state"), sessionState(QStringLiteral("listening")));
    QCOMPARE(worker.sessionState(), QStringLiteral("listening"));
    QVERIFY(worker.isRunning());

    worker.eventReceived(
        QStringLiteral("subtitle.partial"),
        QJsonObject{{QStringLiteral("sessionId"), QStringLiteral("s1")},
                    {QStringLiteral("utteranceId"), QStringLiteral("u1")},
                    {QStringLiteral("revision"), 1},
                    {QStringLiteral("text"), QStringLiteral("大家")}});
    QCOMPARE(worker.partialText(), QStringLiteral("大家"));

    worker.eventReceived(
        QStringLiteral("subtitle.final"),
        QJsonObject{{QStringLiteral("sessionId"), QStringLiteral("s1")},
                    {QStringLiteral("utteranceId"), QStringLiteral("u1")},
                    {QStringLiteral("text"), QStringLiteral("大家好")},
                    {QStringLiteral("language"), QStringLiteral("zh")}});
    QCOMPARE(worker.partialText(), QString());
    QCOMPARE(worker.captions().size(), 1);
    {
        const QVariantMap caption = worker.captions().at(0).toMap();
        QCOMPARE(caption.value(QStringLiteral("utteranceId")).toString(), QStringLiteral("u1"));
        QCOMPARE(caption.value(QStringLiteral("text")).toString(), QStringLiteral("大家好"));
        QCOMPARE(caption.value(QStringLiteral("language")).toString(), QStringLiteral("zh"));
        QCOMPARE(caption.value(QStringLiteral("translated")).toBool(), false);
        QVERIFY(caption.value(QStringLiteral("translation")).toString().isEmpty());
    }

    worker.eventReceived(
        QStringLiteral("translation.final"),
        QJsonObject{{QStringLiteral("sessionId"), QStringLiteral("s1")},
                    {QStringLiteral("utteranceId"), QStringLiteral("u1")},
                    {QStringLiteral("sourceLanguage"), QStringLiteral("zh")},
                    {QStringLiteral("targetLanguage"), QStringLiteral("en")},
                    {QStringLiteral("text"), QStringLiteral("Hello everyone")},
                    {QStringLiteral("cached"), false},
                    {QStringLiteral("latencyMs"), 42}});
    {
        const QVariantMap caption = worker.captions().at(0).toMap();
        QCOMPARE(caption.value(QStringLiteral("translated")).toBool(), true);
        QCOMPARE(caption.value(QStringLiteral("translation")).toString(),
                 QStringLiteral("Hello everyone"));
        QCOMPARE(caption.value(QStringLiteral("targetLanguage")).toString(), QStringLiteral("en"));
        QCOMPARE(caption.value(QStringLiteral("latencyMs")).toInt(), 42);
    }

    worker.eventReceived(
        QStringLiteral("subtitle.final"),
        QJsonObject{{QStringLiteral("sessionId"), QStringLiteral("s1")},
                    {QStringLiteral("utteranceId"), QStringLiteral("u2")},
                    {QStringLiteral("text"), QStringLiteral("第二句")},
                    {QStringLiteral("language"), QStringLiteral("zh")}});
    worker.eventReceived(
        QStringLiteral("translation.error"),
        QJsonObject{{QStringLiteral("sessionId"), QStringLiteral("s1")},
                    {QStringLiteral("utteranceId"), QStringLiteral("u2")},
                    {QStringLiteral("code"), QStringLiteral("translation_model_not_found")},
                    {QStringLiteral("message"), QStringLiteral("missing")},
                    {QStringLiteral("retryable"), false}});
    QCOMPARE(worker.captions().size(), 2);
    QCOMPARE(worker.captions().at(1).toMap().value(QStringLiteral("translationError")).toString(),
             QStringLiteral("missing"));
    QCOMPARE(worker.captions().at(1).toMap().value(QStringLiteral("translationErrorCode")).toString(),
             QStringLiteral("translation_model_not_found"));
    QCOMPARE(worker.translationErrorCode(), QStringLiteral("translation_model_not_found"));
    QCOMPARE(worker.translationErrorMessage(), QStringLiteral("missing"));
    QCOMPARE(worker.sessionState(), QStringLiteral("listening"));

    worker.stopSession();
    const auto stop = worker.takeCall(QStringLiteral("session.stop"));
    QVERIFY(!stop.id.isEmpty());
    QCOMPARE(worker.sessionState(), QStringLiteral("stopping"));
    QVERIFY(!worker.canStop());
    QVERIFY(!worker.canStart());
    worker.eventReceived(QStringLiteral("session.state"), sessionState(QStringLiteral("stopped")));
    QCOMPARE(worker.sessionState(), QStringLiteral("idle"));
    QVERIFY(worker.canStart());
    QVERIFY(!worker.isRunning());
    QCOMPARE(worker.captions().size(), 2);
    worker.responseReceived(stop.id, stop.method,
                            QJsonObject{{QStringLiteral("stopped"), true},
                                        {QStringLiteral("wasRunning"), true}});
    QCOMPARE(worker.sessionState(), QStringLiteral("idle"));
}

void TestWorkerClientRealtime::translationFailureAndMissingModelDoNotStopSession()
{
    FakeWorkerClient worker;
    worker.ready();
    worker.responseReceived(worker.takeCall(QStringLiteral("capabilities")).id,
                            QStringLiteral("capabilities"), capabilitiesResult());
    worker.responseReceived(worker.takeCall(QStringLiteral("audio.listDevices")).id,
                            QStringLiteral("audio.listDevices"), devicesResult());
    worker.responseReceived(worker.takeCall(QStringLiteral("translation.listModels")).id,
                            QStringLiteral("translation.listModels"), modelsResult());

    worker.setTranslationEnabled(true);
    QVERIFY(worker.startSession());
    const auto start = worker.takeCall(QStringLiteral("session.start"));
    QCOMPARE(start.params.value(QStringLiteral("translation")).toObject()
                 .value(QStringLiteral("model")).toString(),
             QString());
    worker.responseReceived(start.id, start.method,
                            QJsonObject{{QStringLiteral("accepted"), true},
                                        {QStringLiteral("sessionId"), QStringLiteral("s1")}});
    worker.eventReceived(QStringLiteral("session.state"), sessionState(QStringLiteral("listening")));
    worker.eventReceived(
        QStringLiteral("translation.error"),
        QJsonObject{{QStringLiteral("sessionId"), QStringLiteral("s1")},
                    {QStringLiteral("utteranceId"), QJsonValue::Null},
                    {QStringLiteral("code"), QStringLiteral("translation_model_required")},
                    {QStringLiteral("message"), QStringLiteral("no translation model selected")}});
    QCOMPARE(worker.sessionState(), QStringLiteral("listening"));
    QCOMPARE(worker.translationErrorCode(), QStringLiteral("translation_model_required"));
    worker.eventReceived(
        QStringLiteral("subtitle.final"),
        QJsonObject{{QStringLiteral("sessionId"), QStringLiteral("s1")},
                    {QStringLiteral("utteranceId"), QStringLiteral("u1")},
                    {QStringLiteral("text"), QStringLiteral("hello")},
                    {QStringLiteral("language"), QStringLiteral("en")}});
    QCOMPARE(worker.captions().size(), 1);
    QCOMPARE(worker.captions().at(0).toMap().value(QStringLiteral("translated")).toBool(), false);

    worker.eventReceived(
        QStringLiteral("subtitle.final"),
        QJsonObject{{QStringLiteral("sessionId"), QStringLiteral("s1")},
                    {QStringLiteral("utteranceId"), QStringLiteral("u2")},
                    {QStringLiteral("text"), QStringLiteral("world")},
                    {QStringLiteral("language"), QStringLiteral("en")}});
    worker.eventReceived(
        QStringLiteral("translation.error"),
        QJsonObject{{QStringLiteral("sessionId"), QStringLiteral("s1")},
                    {QStringLiteral("utteranceId"), QStringLiteral("u2")},
                    {QStringLiteral("code"), QStringLiteral("translation_unavailable")},
                    {QStringLiteral("message"), QStringLiteral("ollama down")}});
    QCOMPARE(worker.captions().size(), 2);
    QCOMPARE(worker.captions().at(1).toMap().value(QStringLiteral("translationError")).toString(),
             QStringLiteral("ollama down"));
    QCOMPARE(worker.translationErrorCode(), QStringLiteral("translation_unavailable"));
    worker.stopSession();
    worker.eventReceived(QStringLiteral("session.state"), sessionState(QStringLiteral("stopped")));
    QCOMPARE(worker.sessionState(), QStringLiteral("idle"));
}

void TestWorkerClientRealtime::requestFailureAllowsRetryAndSessionErrorIsReported()
{
    FakeWorkerClient worker;
    worker.ready();
    worker.responseReceived(worker.takeCall(QStringLiteral("capabilities")).id,
                            QStringLiteral("capabilities"), capabilitiesResult());
    worker.responseReceived(worker.takeCall(QStringLiteral("audio.listDevices")).id,
                            QStringLiteral("audio.listDevices"), devicesResult());
    worker.responseReceived(worker.takeCall(QStringLiteral("translation.listModels")).id,
                            QStringLiteral("translation.listModels"), modelsResult());

    QVERIFY(worker.startSession());
    const auto firstStart = worker.takeCall(QStringLiteral("session.start"));
    QVERIFY(!firstStart.params.contains(QStringLiteral("translation")));
    worker.requestFailed(firstStart.id, QStringLiteral("session_busy"),
                         QStringLiteral("a realtime session is already running (s0)"));
    QCOMPARE(worker.sessionState(), QStringLiteral("error"));
    QCOMPARE(worker.sessionErrorCode(), QStringLiteral("session_busy"));
    QVERIFY(worker.sessionErrorMessage().contains(QStringLiteral("already running")));
    QVERIFY(worker.canStart());
    QVERIFY(!worker.canStop());

    QVERIFY(worker.startSession());
    const auto secondStart = worker.takeCall(QStringLiteral("session.start"));
    QVERIFY(worker.sessionErrorCode().isEmpty());
    worker.responseReceived(secondStart.id, secondStart.method,
                            QJsonObject{{QStringLiteral("accepted"), true},
                                        {QStringLiteral("sessionId"), QStringLiteral("s1")}});
    worker.eventReceived(QStringLiteral("session.state"), sessionState(QStringLiteral("listening")));
    QJsonObject error;
    error.insert(QStringLiteral("code"), QStringLiteral("model_unavailable"));
    error.insert(QStringLiteral("message"), QStringLiteral("model files missing"));
    QJsonObject errorState = sessionState(QStringLiteral("error"));
    errorState.insert(QStringLiteral("error"), error);
    worker.eventReceived(QStringLiteral("session.state"), errorState);
    QCOMPARE(worker.sessionState(), QStringLiteral("error"));
    QCOMPARE(worker.sessionErrorCode(), QStringLiteral("model_unavailable"));
    QCOMPARE(worker.sessionErrorMessage(), QStringLiteral("model files missing"));
    QVERIFY(worker.canStart());
    QVERIFY(!worker.isRunning());
}

void TestWorkerClientRealtime::refreshDevicesPreservesSelectionAndStaleEventsAreIgnored()
{
    FakeWorkerClient worker;
    worker.ready();
    worker.responseReceived(worker.takeCall(QStringLiteral("capabilities")).id,
                            QStringLiteral("capabilities"), capabilitiesResult());
    worker.responseReceived(worker.takeCall(QStringLiteral("audio.listDevices")).id,
                            QStringLiteral("audio.listDevices"), devicesResult());
    worker.responseReceived(worker.takeCall(QStringLiteral("translation.listModels")).id,
                            QStringLiteral("translation.listModels"), modelsResult());
    worker.setSelectedDeviceRow(1);
    QCOMPARE(worker.selectedDeviceRow(), 1);

    worker.refreshDevices();
    const auto call = worker.takeCall(QStringLiteral("audio.listDevices"));
    QJsonObject reordered;
    reordered.insert(QStringLiteral("devices"),
                     QJsonArray{device(38, QStringLiteral("Other output"), false),
                                device(39, QStringLiteral("Headphones"), true)});
    reordered.insert(QStringLiteral("defaultIndex"), 39);
    worker.responseReceived(call.id, call.method, reordered);
    QCOMPARE(worker.selectedDeviceRow(), 0);
    QCOMPARE(worker.devices().at(0).toMap().value(QStringLiteral("index")).toInt(), 38);

    QVERIFY(worker.startSession());
    const auto start = worker.takeCall(QStringLiteral("session.start"));
    worker.responseReceived(start.id, start.method,
                            QJsonObject{{QStringLiteral("accepted"), true},
                                        {QStringLiteral("sessionId"), QStringLiteral("s1")}});
    worker.eventReceived(QStringLiteral("session.state"), sessionState(QStringLiteral("listening")));
    worker.stopSession();
    worker.takeCall(QStringLiteral("session.stop"));
    worker.eventReceived(QStringLiteral("session.state"), sessionState(QStringLiteral("stopped")));

    worker.eventReceived(
        QStringLiteral("subtitle.final"),
        QJsonObject{{QStringLiteral("sessionId"), QStringLiteral("s1")},
                    {QStringLiteral("utteranceId"), QStringLiteral("u1")},
                    {QStringLiteral("text"), QStringLiteral("late")}});
    QVERIFY(worker.captions().isEmpty());
    QCOMPARE(worker.sessionState(), QStringLiteral("idle"));
}

void TestWorkerClientRealtime::translationModelsUnavailableIsExposed()
{
    FakeWorkerClient worker;
    worker.ready();
    worker.responseReceived(worker.takeCall(QStringLiteral("capabilities")).id,
                            QStringLiteral("capabilities"), capabilitiesResult());
    worker.responseReceived(worker.takeCall(QStringLiteral("audio.listDevices")).id,
                            QStringLiteral("audio.listDevices"), devicesResult());
    worker.responseReceived(worker.takeCall(QStringLiteral("translation.listModels")).id,
                            QStringLiteral("translation.listModels"), modelsResult(false));
    QVERIFY(!worker.translationModelsAvailable());
    QVERIFY(worker.translationModels().isEmpty());
    QCOMPARE(worker.translationModelsError(), QStringLiteral("ollama is down"));
    QCOMPARE(worker.selectedTranslationModelRow(), -1);
    QVERIFY(worker.canStart());
}

QTEST_GUILESS_MAIN(TestWorkerClientRealtime)

#include "tst_workerclient_realtime.moc"
