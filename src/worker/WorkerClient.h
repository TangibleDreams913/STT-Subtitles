#pragma once

#include <QHash>
#include <QJsonObject>
#include <QObject>
#include <QProcess>
#include <QString>
#include <QVariantList>
#include <QVariantMap>

#include "JsonLineParser.h"

// Owns the Python sidecar process and speaks newline-delimited JSON with it.
//
// The client is intentionally generic: request() correlates responses by id and
// surfaces events, so feature specific APIs can be layered on in later steps.
class WorkerClient : public QObject
{
    Q_OBJECT
    Q_PROPERTY(QString sidecarState READ sidecarState NOTIFY sidecarStateChanged)
    Q_PROPERTY(QString lastPong READ lastPong NOTIFY lastPongChanged)
    Q_PROPERTY(QString lastError READ lastError NOTIFY lastErrorChanged)
    Q_PROPERTY(QString workerVersion READ workerVersion NOTIFY workerInfoChanged)
    Q_PROPERTY(int protocolVersion READ protocolVersion NOTIFY workerInfoChanged)

    Q_PROPERTY(QVariantList devices READ devices NOTIFY devicesChanged)
    Q_PROPERTY(int selectedDeviceRow READ selectedDeviceRow WRITE setSelectedDeviceRow NOTIFY selectedDeviceRowChanged)
    Q_PROPERTY(QVariantList languages READ languages NOTIFY languagesChanged)
    Q_PROPERTY(int selectedLanguageRow READ selectedLanguageRow WRITE setSelectedLanguageRow NOTIFY selectedLanguageRowChanged)
    Q_PROPERTY(QVariantList translationTargets READ translationTargets NOTIFY translationTargetsChanged)
    Q_PROPERTY(int selectedTranslationTargetRow READ selectedTranslationTargetRow WRITE setSelectedTranslationTargetRow NOTIFY selectedTranslationTargetRowChanged)
    Q_PROPERTY(bool translationEnabled READ translationEnabled WRITE setTranslationEnabled NOTIFY translationEnabledChanged)
    Q_PROPERTY(QVariantList translationModels READ translationModels NOTIFY translationModelsChanged)
    Q_PROPERTY(int selectedTranslationModelRow READ selectedTranslationModelRow WRITE setSelectedTranslationModelRow NOTIFY selectedTranslationModelRowChanged)
    Q_PROPERTY(bool translationModelsAvailable READ translationModelsAvailable NOTIFY translationModelsChanged)
    Q_PROPERTY(QString translationModelsError READ translationModelsError NOTIFY translationModelsChanged)
    Q_PROPERTY(QString sessionState READ sessionState NOTIFY sessionStateChanged)
    Q_PROPERTY(bool isRunning READ isRunning NOTIFY sessionStateChanged)
    Q_PROPERTY(bool canStart READ canStart NOTIFY availabilityChanged)
    Q_PROPERTY(bool canStop READ canStop NOTIFY availabilityChanged)
    Q_PROPERTY(QString partialText READ partialText NOTIFY partialTextChanged)
    Q_PROPERTY(QVariantList captions READ captions NOTIFY captionsChanged)
    Q_PROPERTY(QString sessionErrorCode READ sessionErrorCode NOTIFY sessionErrorChanged)
    Q_PROPERTY(QString sessionErrorMessage READ sessionErrorMessage NOTIFY sessionErrorChanged)
    Q_PROPERTY(QString translationErrorCode READ translationErrorCode NOTIFY translationErrorChanged)
    Q_PROPERTY(QString translationErrorMessage READ translationErrorMessage NOTIFY translationErrorChanged)

public:
    enum class State {
        Stopped,
        Starting,
        Ready,
        Failed,
    };
    Q_ENUM(State)

    explicit WorkerClient(QObject *parent = nullptr);
    ~WorkerClient() override;

    QString sidecarState() const;
    QString lastPong() const { return m_lastPong; }
    QString lastError() const { return m_lastError; }
    QString workerVersion() const { return m_workerVersion; }
    int protocolVersion() const { return m_protocolVersion; }
    bool isReady() const { return m_state == State::Ready; }

    QVariantList devices() const { return m_devices; }
    int selectedDeviceRow() const { return m_selectedDeviceRow; }
    QVariantList languages() const { return m_languages; }
    int selectedLanguageRow() const { return m_selectedLanguageRow; }
    QVariantList translationTargets() const { return m_translationTargets; }
    int selectedTranslationTargetRow() const { return m_selectedTranslationTargetRow; }
    bool translationEnabled() const { return m_translationEnabled; }
    QVariantList translationModels() const { return m_translationModels; }
    int selectedTranslationModelRow() const { return m_selectedTranslationModelRow; }
    bool translationModelsAvailable() const { return m_translationModelsAvailable; }
    QString translationModelsError() const { return m_translationModelsError; }
    QString sessionState() const { return m_sessionState; }
    bool isRunning() const;
    bool canStart() const;
    bool canStop() const;
    QString partialText() const { return m_partialText; }
    QVariantList captions() const { return m_captions; }
    QString sessionErrorCode() const { return m_sessionErrorCode; }
    QString sessionErrorMessage() const { return m_sessionErrorMessage; }
    QString translationErrorCode() const { return m_translationErrorCode; }
    QString translationErrorMessage() const { return m_translationErrorMessage; }

    void setSelectedDeviceRow(int row);
    void setSelectedLanguageRow(int row);
    void setSelectedTranslationTargetRow(int row);
    void setSelectedTranslationModelRow(int row);
    void setTranslationEnabled(bool enabled);

    // Starts the sidecar. A no-op while starting or ready.
    Q_INVOKABLE void start();
    // Sends shutdown, waits briefly for a clean exit and falls back to kill.
    // Safe to call when already stopped; intended for window close / app exit.
    Q_INVOKABLE void shutdown();
    // Sends the protocol "ping" request; emits pongReceived() on success.
    Q_INVOKABLE QString ping();

    Q_INVOKABLE void refreshOptions();
    Q_INVOKABLE void refreshDevices();
    Q_INVOKABLE void refreshTranslationModels();
    Q_INVOKABLE bool startSession();
    Q_INVOKABLE void stopSession();
    Q_INVOKABLE void clearCaptions();

    // Generic request/response API for later feature layers. Returns the request
    // id, or an empty string when the frame could not be sent. A timeoutMs of 0
    // disables the timeout (useful for long-running operations).
    virtual QString request(const QString &method, const QJsonObject &params = {},
                            int timeoutMs = 10000);

signals:
    void sidecarStateChanged();
    void lastPongChanged();
    void lastErrorChanged();
    void workerInfoChanged();

    void ready();
    void pongReceived();
    void responseReceived(const QString &requestId, const QString &method,
                          const QJsonObject &result);
    void requestFailed(const QString &requestId, const QString &code,
                       const QString &message);
    void eventReceived(const QString &name, const QJsonObject &data);
    void errorOccurred(const QString &message);
    void logLine(const QString &line);

    void devicesChanged();
    void selectedDeviceRowChanged();
    void languagesChanged();
    void selectedLanguageRowChanged();
    void translationTargetsChanged();
    void selectedTranslationTargetRowChanged();
    void translationEnabledChanged();
    void translationModelsChanged();
    void selectedTranslationModelRowChanged();
    void sessionStateChanged();
    void availabilityChanged();
    void partialTextChanged();
    void captionsChanged();
    void sessionErrorChanged();
    void translationErrorChanged();

private:
    void setState(State state);
    void setLastError(const QString &message);
    void onReadyReadStandardOutput();
    void onReadyReadStandardError();
    void onProcessFinished(int exitCode, QProcess::ExitStatus exitStatus);
    void onProcessError(QProcess::ProcessError error);
    void handleLine(const QByteArray &line);
    void handleEvent(const QJsonObject &envelope);
    void handleResponse(const QJsonObject &envelope);
    QString resolvePython(QString *sourceRoot) const;

    void onReady();
    void onSidecarStateChanged();
    void onResponseReceived(const QString &requestId, const QString &method,
                            const QJsonObject &result);
    void onRequestFailed(const QString &requestId, const QString &code,
                         const QString &message);
    void onEventReceived(const QString &name, const QJsonObject &data);
    void handleCapabilities(const QJsonObject &result);
    void handleDevices(const QJsonObject &result);
    void handleTranslationModels(const QJsonObject &result);
    void handleSessionEvent(const QString &name, const QJsonObject &data);

    void setSessionState(const QString &state);
    void setSessionError(const QString &code, const QString &message);
    void setTranslationError(const QString &code, const QString &message);
    void setPartialText(const QString &text);
    int findCaption(const QString &utteranceId) const;
    QString selectedDeviceName() const;
    QString selectedLanguageCode() const;
    QString selectedTargetLanguageCode() const;
    QString selectedTranslationModelName() const;

    QProcess *m_process = nullptr;
    JsonLineParser m_parser;
    QByteArray m_stderrBuffer;
    State m_state = State::Stopped;
    bool m_stopping = false;
    int m_nextId = 1;
    QString m_lastPong;
    QString m_lastError;
    QString m_workerVersion;
    int m_protocolVersion = 0;
    QHash<QString, QString> m_pending; // request id -> method

    QVariantList m_devices;
    int m_selectedDeviceRow = -1;
    QVariantList m_languages;
    int m_selectedLanguageRow = -1;
    QVariantList m_translationTargets;
    int m_selectedTranslationTargetRow = -1;
    bool m_translationEnabled = false;
    QVariantList m_translationModels;
    int m_selectedTranslationModelRow = -1;
    bool m_translationModelsAvailable = false;
    QString m_translationModelsError;
    QString m_sessionState = QStringLiteral("idle");
    QString m_sessionId;
    QVariantList m_captions;
    QString m_partialText;
    QString m_sessionErrorCode;
    QString m_sessionErrorMessage;
    QString m_translationErrorCode;
    QString m_translationErrorMessage;
    bool m_sidecarReady = false;
    QString m_capabilitiesRequestId;
    QString m_devicesRequestId;
    QString m_modelsRequestId;
    QString m_startRequestId;
    QString m_stopRequestId;
};
