#pragma once

#include <QHash>
#include <QJsonObject>
#include <QObject>
#include <QProcess>
#include <QString>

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

    // Starts the sidecar. A no-op while starting or ready.
    Q_INVOKABLE void start();
    // Sends shutdown, waits briefly for a clean exit and falls back to kill.
    // Safe to call when already stopped; intended for window close / app exit.
    Q_INVOKABLE void shutdown();
    // Sends the protocol "ping" request; emits pongReceived() on success.
    Q_INVOKABLE QString ping();

    // Generic request/response API for later feature layers. Returns the request
    // id, or an empty string when the frame could not be sent. A timeoutMs of 0
    // disables the timeout (useful for long-running operations).
    QString request(const QString &method, const QJsonObject &params = {},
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
};
