#include "WorkerClient.h"

#include <QCoreApplication>
#include <QDir>
#include <QFileInfo>
#include <QJsonDocument>
#include <QJsonParseError>
#include <QJsonValue>
#include <QProcessEnvironment>
#include <QStringList>
#include <QTimer>

namespace {
constexpr int kProtocolVersion = 1;
}

WorkerClient::WorkerClient(QObject *parent)
    : QObject(parent)
    , m_process(new QProcess(this))
{
    connect(m_process, &QProcess::readyReadStandardOutput,
            this, &WorkerClient::onReadyReadStandardOutput);
    connect(m_process, &QProcess::readyReadStandardError,
            this, &WorkerClient::onReadyReadStandardError);
    connect(m_process, &QProcess::finished, this,
            [this](int exitCode, QProcess::ExitStatus exitStatus) {
                onProcessFinished(exitCode, exitStatus);
            });
    connect(m_process, &QProcess::errorOccurred, this,
            [this](QProcess::ProcessError error) { onProcessError(error); });
}

WorkerClient::~WorkerClient()
{
    if (m_process && m_process->state() != QProcess::NotRunning)
        shutdown();
}

QString WorkerClient::sidecarState() const
{
    switch (m_state) {
    case State::Stopped:
        return QStringLiteral("stopped");
    case State::Starting:
        return QStringLiteral("starting");
    case State::Ready:
        return QStringLiteral("ready");
    case State::Failed:
        return QStringLiteral("failed");
    }
    return QStringLiteral("stopped");
}

void WorkerClient::setState(State state)
{
    if (m_state == state)
        return;
    m_state = state;
    emit sidecarStateChanged();
}

void WorkerClient::setLastError(const QString &message)
{
    if (m_lastError == message)
        return;
    m_lastError = message;
    emit lastErrorChanged();
}

QString WorkerClient::resolvePython(QString *sourceRoot) const
{
    QStringList candidates;
    const QString overridePath = qEnvironmentVariable("STT_WORKER_PYTHON").trimmed();
    if (!overridePath.isEmpty()) {
        candidates.append(QDir::cleanPath(overridePath));
    } else {
        QDir dir(QCoreApplication::applicationDirPath());
        for (int depth = 0; depth < 6; ++depth) {
            candidates.append(dir.filePath(QStringLiteral(".venv/Scripts/python.exe")));
            candidates.append(dir.filePath(QStringLiteral("python/python.exe")));
            if (!dir.cdUp())
                break;
        }
    }

    for (const QString &candidate : candidates) {
        const QFileInfo info(candidate);
        if (!info.isFile())
            continue;

        if (sourceRoot) {
            QDir rootDir(info.absolutePath());
            if (rootDir.cdUp() && rootDir.cdUp()
                && rootDir.exists(QStringLiteral("backend/stt_worker/__main__.py"))) {
                *sourceRoot = rootDir.absolutePath();
            }
        }
        return info.absoluteFilePath();
    }
    return {};
}

void WorkerClient::start()
{
    if (m_state == State::Starting || m_state == State::Ready)
        return;
    if (m_process->state() != QProcess::NotRunning)
        return;

    m_parser.reset();
    m_stderrBuffer.clear();
    m_pending.clear();
    m_stopping = false;
    setLastError(QString());
    if (!m_lastPong.isEmpty()) {
        m_lastPong.clear();
        emit lastPongChanged();
    }
    if (m_protocolVersion != 0 || !m_workerVersion.isEmpty()) {
        m_protocolVersion = 0;
        m_workerVersion.clear();
        emit workerInfoChanged();
    }

    QString sourceRoot;
    const QString python = resolvePython(&sourceRoot);
    if (python.isEmpty()) {
        const QString message = QStringLiteral(
            "Python sidecar interpreter not found. Set STT_WORKER_PYTHON or run 'uv sync' to create .venv.");
        setLastError(message);
        setState(State::Failed);
        emit errorOccurred(message);
        return;
    }

    QProcessEnvironment env = QProcessEnvironment::systemEnvironment();
    env.insert(QStringLiteral("PYTHONUTF8"), QStringLiteral("1"));
    env.insert(QStringLiteral("PYTHONIOENCODING"), QStringLiteral("utf-8"));
    env.insert(QStringLiteral("PYTHONUNBUFFERED"), QStringLiteral("1"));
    if (!env.contains(QStringLiteral("STT_WORKER_LOG_LEVEL")))
        env.insert(QStringLiteral("STT_WORKER_LOG_LEVEL"), QStringLiteral("INFO"));

    if (!sourceRoot.isEmpty()) {
        const QString backend = QDir(sourceRoot).filePath(QStringLiteral("backend"));
        const QString current = env.value(QStringLiteral("PYTHONPATH"));
        env.insert(QStringLiteral("PYTHONPATH"),
                   current.isEmpty() ? backend
                                     : backend + QDir::listSeparator() + current);
    }

    m_process->setProgram(python);
    m_process->setArguments({QStringLiteral("-u"), QStringLiteral("-m"),
                             QStringLiteral("stt_worker")});
    m_process->setProcessEnvironment(env);
    m_process->setWorkingDirectory(sourceRoot.isEmpty()
                                       ? QCoreApplication::applicationDirPath()
                                       : sourceRoot);
    setState(State::Starting);
    m_process->start();
}

QString WorkerClient::request(const QString &method, const QJsonObject &params,
                              int timeoutMs)
{
    if (!m_process || m_process->state() != QProcess::Running) {
        const QString message =
            QStringLiteral("Cannot send '%1': sidecar is not running").arg(method);
        setLastError(message);
        emit errorOccurred(message);
        return {};
    }

    const QString id = QString::number(m_nextId++);
    m_pending.insert(id, method);

    QJsonObject envelope;
    envelope.insert(QStringLiteral("id"), id);
    envelope.insert(QStringLiteral("method"), method);
    envelope.insert(QStringLiteral("params"), params);
    QByteArray payload =
        QJsonDocument(envelope).toJson(QJsonDocument::Compact);
    payload.append('\n');

    const qint64 written = m_process->write(payload);
    if (written != payload.size()) {
        m_pending.remove(id);
        const QString message =
            QStringLiteral("Failed to write '%1' request to the sidecar").arg(method);
        setLastError(message);
        emit requestFailed(id, QStringLiteral("write_failed"), message);
        emit errorOccurred(message);
        return {};
    }

    if (timeoutMs > 0) {
        QTimer::singleShot(timeoutMs, this, [this, id, method]() {
            if (!m_pending.remove(id))
                return;
            const QString message =
                QStringLiteral("Request '%1' timed out after worker response wait").arg(method);
            setLastError(message);
            emit requestFailed(id, QStringLiteral("timeout"), message);
            emit errorOccurred(message);
        });
    }
    return id;
}

QString WorkerClient::ping()
{
    return request(QStringLiteral("ping"), QJsonObject(), 8000);
}

void WorkerClient::shutdown()
{
    if (!m_process || m_process->state() == QProcess::NotRunning) {
        m_pending.clear();
        setState(State::Stopped);
        return;
    }
    if (m_stopping) {
        if (!m_process->waitForFinished(2000)) {
            m_process->kill();
            m_process->waitForFinished(500);
        }
        return;
    }

    m_stopping = true;
    m_pending.clear();

    QJsonObject envelope;
    envelope.insert(QStringLiteral("id"), QStringLiteral("shutdown"));
    envelope.insert(QStringLiteral("method"), QStringLiteral("shutdown"));
    envelope.insert(QStringLiteral("params"), QJsonObject());
    QByteArray payload =
        QJsonDocument(envelope).toJson(QJsonDocument::Compact);
    payload.append('\n');
    m_process->write(payload);
    m_process->closeWriteChannel();

    if (!m_process->waitForFinished(2000)) {
        m_process->terminate();
        if (!m_process->waitForFinished(1000)) {
            m_process->kill();
            m_process->waitForFinished(500);
        }
    }
    setState(State::Stopped);
}

void WorkerClient::onReadyReadStandardOutput()
{
    if (!m_process)
        return;
    const QByteArray chunk = m_process->readAllStandardOutput();
    const QList<QByteArray> lines = m_parser.feed(chunk);
    for (const QByteArray &line : lines)
        handleLine(line);
}

void WorkerClient::onReadyReadStandardError()
{
    if (!m_process)
        return;
    m_stderrBuffer.append(m_process->readAllStandardError());
    int newline = -1;
    while ((newline = m_stderrBuffer.indexOf('\n')) >= 0) {
        QByteArray line = m_stderrBuffer.left(newline);
        m_stderrBuffer.remove(0, newline + 1);
        if (line.endsWith('\r'))
            line.chop(1);
        emit logLine(QString::fromUtf8(line));
    }
}

void WorkerClient::onProcessFinished(int exitCode, QProcess::ExitStatus exitStatus)
{
    onReadyReadStandardError();
    if (!m_stderrBuffer.isEmpty()) {
        emit logLine(QString::fromUtf8(m_stderrBuffer));
        m_stderrBuffer.clear();
    }
    onReadyReadStandardOutput();

    const QStringList pendingIds = m_pending.keys();
    m_pending.clear();

    if (m_stopping) {
        setState(State::Stopped);
        return;
    }

    const QString message =
        exitStatus == QProcess::CrashExit
            ? QStringLiteral("Sidecar process crashed (exit code %1)").arg(exitCode)
            : QStringLiteral("Sidecar exited unexpectedly (exit code %1)").arg(exitCode);
    for (const QString &id : pendingIds)
        emit requestFailed(id, QStringLiteral("sidecar_exited"), message);
    setLastError(message);
    setState(State::Failed);
    emit errorOccurred(message);
}

void WorkerClient::onProcessError(QProcess::ProcessError error)
{
    if (error != QProcess::FailedToStart)
        return;
    const QString message =
        QStringLiteral("Failed to start the Python sidecar: %1").arg(m_process->errorString());
    setLastError(message);
    setState(State::Failed);
    emit errorOccurred(message);
}

void WorkerClient::handleLine(const QByteArray &line)
{
    QJsonParseError parseError{};
    const QJsonDocument document = QJsonDocument::fromJson(line, &parseError);
    if (parseError.error != QJsonParseError::NoError || !document.isObject()) {
        emit errorOccurred(QStringLiteral("Sidecar protocol error: invalid JSON frame (%1)")
                               .arg(parseError.errorString()));
        return;
    }

    const QJsonObject envelope = document.object();
    if (envelope.contains(QStringLiteral("event"))) {
        handleEvent(envelope);
    } else if (envelope.contains(QStringLiteral("id")) && envelope.contains(QStringLiteral("ok"))) {
        handleResponse(envelope);
    } else {
        emit errorOccurred(QStringLiteral("Sidecar protocol error: unrecognized envelope"));
    }
}

void WorkerClient::handleEvent(const QJsonObject &envelope)
{
    const QString name = envelope.value(QStringLiteral("event")).toString();
    const QJsonObject data = envelope.value(QStringLiteral("data")).toObject();

    if (name == QStringLiteral("ready")) {
        const int protocol = data.value(QStringLiteral("protocol")).toInt(-1);
        const QString version = data.value(QStringLiteral("workerVersion")).toString();
        if (protocol != kProtocolVersion) {
            const QString message =
                QStringLiteral("Unsupported sidecar protocol version: %1 (expected %2)")
                    .arg(protocol)
                    .arg(kProtocolVersion);
            setLastError(message);
            setState(State::Failed);
            emit errorOccurred(message);
            return;
        }
        m_protocolVersion = protocol;
        m_workerVersion = version;
        emit workerInfoChanged();
        setLastError(QString());
        setState(State::Ready);
        emit ready();
        return;
    }

    emit eventReceived(name, data);
}

void WorkerClient::handleResponse(const QJsonObject &envelope)
{
    const QJsonValue idValue = envelope.value(QStringLiteral("id"));
    const QJsonValue okValue = envelope.value(QStringLiteral("ok"));
    if (!idValue.isString() || !okValue.isBool()) {
        emit errorOccurred(QStringLiteral("Sidecar protocol error: malformed response"));
        return;
    }

    const QString id = idValue.toString();
    // During shutdown all requests are deliberately untracked; late responses
    // (in particular the shutdown acknowledgement) are expected and harmless.
    if (m_stopping)
        return;
    const QString method = m_pending.take(id);
    if (method.isEmpty()) {
        emit errorOccurred(
            QStringLiteral("Sidecar protocol error: response for unknown request id '%1'").arg(id));
        return;
    }

    if (okValue.toBool()) {
        const QJsonObject result = envelope.value(QStringLiteral("result")).toObject();
        if (method == QStringLiteral("ping")) {
            const int protocol = result.value(QStringLiteral("protocol")).toInt(-1);
            const QString version = result.value(QStringLiteral("workerVersion")).toString();
            if (!result.value(QStringLiteral("pong")).toBool()
                || protocol != kProtocolVersion) {
                const QString message =
                    QStringLiteral("Sidecar protocol error: invalid ping response");
                setLastError(message);
                emit requestFailed(id, QStringLiteral("protocol_error"), message);
                emit errorOccurred(message);
                return;
            }
            m_lastPong = QStringLiteral("pong | protocol %1 | worker %2")
                             .arg(protocol)
                             .arg(version);
            emit lastPongChanged();
            emit pongReceived();
        }
        emit responseReceived(id, method, result);
        return;
    }

    const QJsonObject error = envelope.value(QStringLiteral("error")).toObject();
    const QString code = error.value(QStringLiteral("code")).toString(QStringLiteral("unknown_error"));
    const QString message = error.value(QStringLiteral("message")).toString(QStringLiteral("Sidecar request failed"));
    setLastError(message);
    emit requestFailed(id, code, message);
}
