#include "WorkerClient.h"

#include <QCoreApplication>
#include <QDir>
#include <QFileInfo>
#include <QJsonArray>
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
    connect(this, &WorkerClient::ready, this, &WorkerClient::onReady);
    connect(this, &WorkerClient::sidecarStateChanged, this,
            &WorkerClient::onSidecarStateChanged);
    connect(this, &WorkerClient::responseReceived, this,
            &WorkerClient::onResponseReceived);
    connect(this, &WorkerClient::requestFailed, this, &WorkerClient::onRequestFailed);
    connect(this, &WorkerClient::eventReceived, this, &WorkerClient::onEventReceived);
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

bool WorkerClient::isRunning() const
{
    return m_sessionState == QStringLiteral("starting")
        || m_sessionState == QStringLiteral("listening")
        || m_sessionState == QStringLiteral("stopping");
}

bool WorkerClient::canStart() const
{
    return m_sidecarReady
        && (m_sessionState == QStringLiteral("idle")
            || m_sessionState == QStringLiteral("error"))
        && m_selectedDeviceRow >= 0 && m_selectedDeviceRow < m_devices.size();
}

bool WorkerClient::canStop() const
{
    return m_sidecarReady
        && (m_sessionState == QStringLiteral("starting")
            || m_sessionState == QStringLiteral("listening"));
}

void WorkerClient::setSelectedDeviceRow(int row)
{
    if (row < -1 || row >= m_devices.size())
        row = -1;
    if (m_selectedDeviceRow == row)
        return;
    m_selectedDeviceRow = row;
    emit selectedDeviceRowChanged();
    emit availabilityChanged();
}

void WorkerClient::setSelectedLanguageRow(int row)
{
    if (row < -1 || row >= m_languages.size())
        row = -1;
    if (m_selectedLanguageRow == row)
        return;
    m_selectedLanguageRow = row;
    emit selectedLanguageRowChanged();
}

void WorkerClient::setSelectedTranslationTargetRow(int row)
{
    if (row < -1 || row >= m_translationTargets.size())
        row = -1;
    if (m_selectedTranslationTargetRow == row)
        return;
    m_selectedTranslationTargetRow = row;
    emit selectedTranslationTargetRowChanged();
}

void WorkerClient::setSelectedTranslationModelRow(int row)
{
    if (row < -1 || row >= m_translationModels.size())
        row = -1;
    if (m_selectedTranslationModelRow == row)
        return;
    m_selectedTranslationModelRow = row;
    emit selectedTranslationModelRowChanged();
}

void WorkerClient::setTranslationEnabled(bool enabled)
{
    if (m_translationEnabled == enabled)
        return;
    m_translationEnabled = enabled;
    emit translationEnabledChanged();
}

void WorkerClient::refreshOptions()
{
    if (!m_sidecarReady)
        return;
    m_capabilitiesRequestId = request(QStringLiteral("capabilities"), QJsonObject(), 10000);
    refreshDevices();
    refreshTranslationModels();
}

void WorkerClient::refreshDevices()
{
    if (!m_sidecarReady)
        return;
    m_devicesRequestId = request(QStringLiteral("audio.listDevices"), QJsonObject(), 10000);
}

void WorkerClient::refreshTranslationModels()
{
    if (!m_sidecarReady)
        return;
    m_modelsRequestId = request(QStringLiteral("translation.listModels"), QJsonObject(), 15000);
}

bool WorkerClient::startSession()
{
    if (!canStart())
        return false;

    const QVariantMap device = m_devices.at(m_selectedDeviceRow).toMap();
    QJsonObject params;
    params.insert(QStringLiteral("deviceIndex"), device.value(QStringLiteral("index")).toInt());
    params.insert(QStringLiteral("deviceName"), device.value(QStringLiteral("name")).toString());
    params.insert(QStringLiteral("language"), selectedLanguageCode());

    if (m_translationEnabled) {
        QJsonObject translation;
        translation.insert(QStringLiteral("enabled"), true);
        translation.insert(QStringLiteral("engine"), QStringLiteral("ollama"));
        translation.insert(QStringLiteral("model"), selectedTranslationModelName());
        translation.insert(QStringLiteral("targetLanguage"), selectedTargetLanguageCode());
        params.insert(QStringLiteral("translation"), translation);
    }

    m_sessionId.clear();
    clearCaptions();
    setSessionError(QString(), QString());
    setTranslationError(QString(), QString());
    setSessionState(QStringLiteral("starting"));

    m_startRequestId = request(QStringLiteral("session.start"), params, 10000);
    if (m_startRequestId.isEmpty()) {
        m_startRequestId.clear();
        setSessionError(QStringLiteral("sidecar_unavailable"), lastError());
        setSessionState(QStringLiteral("error"));
        return false;
    }
    return true;
}

void WorkerClient::stopSession()
{
    if (!canStop())
        return;
    setSessionState(QStringLiteral("stopping"));
    m_stopRequestId = request(QStringLiteral("session.stop"), QJsonObject(), 15000);
    if (m_stopRequestId.isEmpty()) {
        m_stopRequestId.clear();
        setSessionError(QStringLiteral("sidecar_unavailable"), lastError());
        setSessionState(QStringLiteral("error"));
    }
}

void WorkerClient::clearCaptions()
{
    if (m_captions.isEmpty() && m_partialText.isEmpty())
        return;
    m_captions.clear();
    emit captionsChanged();
    setPartialText(QString());
}

void WorkerClient::onReady()
{
    if (!m_sidecarReady) {
        m_sidecarReady = true;
        emit availabilityChanged();
    }
    refreshOptions();
}

void WorkerClient::onSidecarStateChanged()
{
    const bool ready = sidecarState() == QStringLiteral("ready");
    if (m_sidecarReady != ready) {
        m_sidecarReady = ready;
        emit availabilityChanged();
    }
    if (!ready && isRunning()) {
        const QString message = sidecarState() == QStringLiteral("failed")
            ? lastError()
            : QStringLiteral("Sidecar stopped");
        m_sessionId.clear();
        m_startRequestId.clear();
        m_stopRequestId.clear();
        setPartialText(QString());
        setSessionError(QStringLiteral("sidecar_unavailable"), message);
        setSessionState(QStringLiteral("error"));
    }
}

void WorkerClient::onResponseReceived(const QString &requestId, const QString &method,
                                      const QJsonObject &result)
{
    if (method == QStringLiteral("capabilities")) {
        m_capabilitiesRequestId.clear();
        handleCapabilities(result);
        return;
    }
    if (method == QStringLiteral("audio.listDevices")) {
        m_devicesRequestId.clear();
        handleDevices(result);
        return;
    }
    if (method == QStringLiteral("translation.listModels")) {
        m_modelsRequestId.clear();
        handleTranslationModels(result);
        return;
    }
    if (method == QStringLiteral("session.start")) {
        m_startRequestId.clear();
        m_sessionId = result.value(QStringLiteral("sessionId")).toString();
        if (m_sessionState != QStringLiteral("starting"))
            setSessionState(QStringLiteral("starting"));
        return;
    }
    if (method == QStringLiteral("session.stop")) {
        m_stopRequestId.clear();
        if (m_sessionState == QStringLiteral("stopping")
            && !result.value(QStringLiteral("wasRunning")).toBool(true)) {
            m_sessionId.clear();
            setPartialText(QString());
            setSessionState(QStringLiteral("idle"));
        }
    }
    Q_UNUSED(requestId);
}

void WorkerClient::onRequestFailed(const QString &requestId, const QString &code,
                                   const QString &message)
{
    if (!requestId.isEmpty() && requestId == m_startRequestId) {
        m_startRequestId.clear();
        m_sessionId.clear();
        setPartialText(QString());
        setSessionError(code, message);
        setSessionState(QStringLiteral("error"));
        return;
    }
    if (!requestId.isEmpty() && requestId == m_stopRequestId) {
        m_stopRequestId.clear();
        if (m_sessionState == QStringLiteral("stopping")) {
            setSessionError(code, message);
            setSessionState(QStringLiteral("error"));
        }
        return;
    }
    if (!requestId.isEmpty() && requestId == m_modelsRequestId) {
        m_modelsRequestId.clear();
        m_translationModelsAvailable = false;
        m_translationModelsError = message;
        emit translationModelsChanged();
    }
    if (!requestId.isEmpty() && requestId == m_devicesRequestId)
        m_devicesRequestId.clear();
    if (!requestId.isEmpty() && requestId == m_capabilitiesRequestId)
        m_capabilitiesRequestId.clear();
}

void WorkerClient::onEventReceived(const QString &name, const QJsonObject &data)
{
    if (name != QStringLiteral("session.state")
        && !name.startsWith(QStringLiteral("subtitle."))
        && !name.startsWith(QStringLiteral("translation."))) {
        return;
    }
    const QString sid = data.value(QStringLiteral("sessionId")).toString();
    if (m_sessionId.isEmpty() || sid != m_sessionId)
        return;
    handleSessionEvent(name, data);
}

void WorkerClient::handleCapabilities(const QJsonObject &result)
{
    const QString previousLanguage = selectedLanguageCode();
    const QString previousTarget = selectedTargetLanguageCode();
    const QJsonObject engines = result.value(QStringLiteral("engines")).toObject();
    const QJsonObject asr = engines.value(QStringLiteral("asr")).toObject();
    const QJsonObject translation = engines.value(QStringLiteral("translation")).toObject();

    QVariantList languages;
    const QJsonArray languageArray = asr.value(QStringLiteral("languages")).toArray();
    for (const QJsonValue &value : languageArray) {
        const QJsonObject item = value.toObject();
        QVariantMap map;
        map.insert(QStringLiteral("code"), item.value(QStringLiteral("code")).toString());
        map.insert(QStringLiteral("label"), item.value(QStringLiteral("label")).toString());
        languages.append(map);
    }
    m_languages = languages;
    emit languagesChanged();

    const QString defaultLanguage = asr.value(QStringLiteral("defaultLanguage"))
                                        .toString(QStringLiteral("auto"));
    int languageRow = -1;
    for (int i = 0; i < m_languages.size(); ++i) {
        const QString code = m_languages.at(i).toMap().value(QStringLiteral("code")).toString();
        if (code == previousLanguage || code == defaultLanguage) {
            languageRow = i;
            break;
        }
    }
    if (languageRow < 0 && !m_languages.isEmpty())
        languageRow = 0;
    if (m_selectedLanguageRow != languageRow) {
        m_selectedLanguageRow = languageRow;
        emit selectedLanguageRowChanged();
    }

    QVariantList targets;
    const QJsonArray targetArray = translation.value(QStringLiteral("targetLanguages")).toArray();
    for (const QJsonValue &value : targetArray) {
        const QJsonObject item = value.toObject();
        QVariantMap map;
        map.insert(QStringLiteral("code"), item.value(QStringLiteral("code")).toString());
        map.insert(QStringLiteral("label"), item.value(QStringLiteral("label")).toString());
        targets.append(map);
    }
    m_translationTargets = targets;
    emit translationTargetsChanged();

    const QString defaultTarget = translation.value(QStringLiteral("defaultTargetLanguage"))
                                      .toString(QStringLiteral("auto"));
    int targetRow = -1;
    for (int i = 0; i < m_translationTargets.size(); ++i) {
        const QString code = m_translationTargets.at(i).toMap().value(QStringLiteral("code")).toString();
        if (code == previousTarget || code == defaultTarget) {
            targetRow = i;
            break;
        }
    }
    if (targetRow < 0 && !m_translationTargets.isEmpty())
        targetRow = 0;
    if (m_selectedTranslationTargetRow != targetRow) {
        m_selectedTranslationTargetRow = targetRow;
        emit selectedTranslationTargetRowChanged();
    }
}

void WorkerClient::handleDevices(const QJsonObject &result)
{
    const int previousIndex = (m_selectedDeviceRow >= 0 && m_selectedDeviceRow < m_devices.size())
        ? m_devices.at(m_selectedDeviceRow).toMap().value(QStringLiteral("index")).toInt()
        : -1;
    const QString previousName = selectedDeviceName();

    QVariantList devices;
    const QJsonArray array = result.value(QStringLiteral("devices")).toArray();
    for (const QJsonValue &value : array) {
        const QJsonObject item = value.toObject();
        QVariantMap map;
        map.insert(QStringLiteral("index"), item.value(QStringLiteral("index")).toInt());
        map.insert(QStringLiteral("name"), item.value(QStringLiteral("name")).toString());
        map.insert(QStringLiteral("isDefault"), item.value(QStringLiteral("isDefault")).toBool());
        map.insert(QStringLiteral("sampleRate"), item.value(QStringLiteral("sampleRate")).toInt());
        map.insert(QStringLiteral("channels"), item.value(QStringLiteral("channels")).toInt());
        devices.append(map);
    }
    m_devices = devices;
    emit devicesChanged();

    const int defaultIndex = result.value(QStringLiteral("defaultIndex")).toInt(-1);
    int row = -1;
    if (previousIndex >= 0) {
        for (int i = 0; i < m_devices.size(); ++i) {
            if (m_devices.at(i).toMap().value(QStringLiteral("index")).toInt() == previousIndex) {
                row = i;
                break;
            }
        }
    }
    if (row < 0 && !previousName.isEmpty()) {
        for (int i = 0; i < m_devices.size(); ++i) {
            if (m_devices.at(i).toMap().value(QStringLiteral("name")).toString() == previousName) {
                row = i;
                break;
            }
        }
    }
    if (row < 0 && defaultIndex >= 0) {
        for (int i = 0; i < m_devices.size(); ++i) {
            if (m_devices.at(i).toMap().value(QStringLiteral("index")).toInt() == defaultIndex) {
                row = i;
                break;
            }
        }
    }
    if (row < 0 && !m_devices.isEmpty())
        row = 0;
    if (m_selectedDeviceRow != row) {
        m_selectedDeviceRow = row;
        emit selectedDeviceRowChanged();
    }
    emit availabilityChanged();
}

void WorkerClient::handleTranslationModels(const QJsonObject &result)
{
    const QString previousModel = selectedTranslationModelName();
    QVariantList models;
    const QJsonArray array = result.value(QStringLiteral("models")).toArray();
    for (const QJsonValue &value : array) {
        const QJsonObject item = value.toObject();
        QVariantMap map;
        map.insert(QStringLiteral("name"), item.value(QStringLiteral("name")).toString());
        map.insert(QStringLiteral("sizeBytes"), item.value(QStringLiteral("sizeBytes")).toVariant());
        map.insert(QStringLiteral("modifiedAt"), item.value(QStringLiteral("modifiedAt")).toVariant());
        models.append(map);
    }
    m_translationModels = models;
    m_translationModelsAvailable = result.value(QStringLiteral("available")).toBool(false);
    const QJsonObject error = result.value(QStringLiteral("error")).toObject();
    m_translationModelsError = error.isEmpty()
        ? QString()
        : error.value(QStringLiteral("message")).toString();
    if (!m_translationModelsAvailable && m_translationModelsError.isEmpty())
        m_translationModelsError = QStringLiteral("Ollama is unavailable");

    int row = -1;
    if (!previousModel.isEmpty()) {
        for (int i = 0; i < m_translationModels.size(); ++i) {
            if (m_translationModels.at(i).toMap().value(QStringLiteral("name")).toString() == previousModel) {
                row = i;
                break;
            }
        }
    }
    emit translationModelsChanged();
    if (m_selectedTranslationModelRow != row) {
        m_selectedTranslationModelRow = row;
        emit selectedTranslationModelRowChanged();
    }
}

void WorkerClient::handleSessionEvent(const QString &name, const QJsonObject &data)
{
    if (name == QStringLiteral("session.state")) {
        const QString state = data.value(QStringLiteral("state")).toString();
        if (state == QStringLiteral("starting")) {
            setSessionState(QStringLiteral("starting"));
        } else if (state == QStringLiteral("listening")) {
            setSessionState(QStringLiteral("listening"));
        } else if (state == QStringLiteral("stopped")) {
            m_sessionId.clear();
            setPartialText(QString());
            setSessionState(QStringLiteral("idle"));
        } else if (state == QStringLiteral("error")) {
            const QJsonObject error = data.value(QStringLiteral("error")).toObject();
            m_sessionId.clear();
            setPartialText(QString());
            setSessionError(
                error.value(QStringLiteral("code")).toString(QStringLiteral("internal_error")),
                error.value(QStringLiteral("message")).toString(QStringLiteral("Session failed")));
            setSessionState(QStringLiteral("error"));
        }
        return;
    }

    if (name == QStringLiteral("subtitle.partial")) {
        setPartialText(data.value(QStringLiteral("text")).toString());
        return;
    }

    if (name == QStringLiteral("subtitle.final")) {
        const QString utteranceId = data.value(QStringLiteral("utteranceId")).toString();
        const QString text = data.value(QStringLiteral("text")).toString();
        if (utteranceId.isEmpty() || text.isEmpty())
            return;
        setPartialText(QString());

        const int existing = findCaption(utteranceId);
        if (existing >= 0) {
            QVariantMap caption = m_captions.at(existing).toMap();
            caption.insert(QStringLiteral("text"), text);
            caption.insert(QStringLiteral("translation"), QString());
            caption.insert(QStringLiteral("translated"), false);
            caption.insert(QStringLiteral("translationError"), QString());
            caption.insert(QStringLiteral("translationErrorCode"), QString());
            m_captions[existing] = caption;
        } else {
            QVariantMap caption;
            caption.insert(QStringLiteral("utteranceId"), utteranceId);
            caption.insert(QStringLiteral("text"), text);
            QString language = data.value(QStringLiteral("language")).toString();
            if (language.isEmpty())
                language = selectedLanguageCode();
            caption.insert(QStringLiteral("language"), language);
            caption.insert(QStringLiteral("translation"), QString());
            caption.insert(QStringLiteral("translated"), false);
            caption.insert(QStringLiteral("targetLanguage"), QString());
            caption.insert(QStringLiteral("cached"), false);
            caption.insert(QStringLiteral("latencyMs"), 0);
            caption.insert(QStringLiteral("translationError"), QString());
            caption.insert(QStringLiteral("translationErrorCode"), QString());
            m_captions.append(caption);
        }
        emit captionsChanged();
        return;
    }

    if (name == QStringLiteral("translation.final")) {
        const QString utteranceId = data.value(QStringLiteral("utteranceId")).toString();
        const int index = findCaption(utteranceId);
        if (index < 0)
            return;
        QVariantMap caption = m_captions.at(index).toMap();
        caption.insert(QStringLiteral("translation"), data.value(QStringLiteral("text")).toString());
        caption.insert(QStringLiteral("translated"), true);
        caption.insert(QStringLiteral("targetLanguage"), data.value(QStringLiteral("targetLanguage")).toString());
        caption.insert(QStringLiteral("cached"), data.value(QStringLiteral("cached")).toBool(false));
        caption.insert(QStringLiteral("latencyMs"), data.value(QStringLiteral("latencyMs")).toInt());
        caption.insert(QStringLiteral("translationError"), QString());
        caption.insert(QStringLiteral("translationErrorCode"), QString());
        m_captions[index] = caption;
        emit captionsChanged();
        return;
    }

    if (name == QStringLiteral("translation.error")) {
        const QString code = data.value(QStringLiteral("code")).toString();
        const QString message = data.value(QStringLiteral("message")).toString();
        setTranslationError(code, message);
        const QString utteranceId = data.value(QStringLiteral("utteranceId")).toString();
        const int index = findCaption(utteranceId);
        if (index >= 0) {
            QVariantMap caption = m_captions.at(index).toMap();
            caption.insert(QStringLiteral("translationError"), message);
            caption.insert(QStringLiteral("translationErrorCode"), code);
            m_captions[index] = caption;
            emit captionsChanged();
        }
    }
}

void WorkerClient::setSessionState(const QString &state)
{
    if (m_sessionState == state)
        return;
    m_sessionState = state;
    emit sessionStateChanged();
    emit availabilityChanged();
}

void WorkerClient::setSessionError(const QString &code, const QString &message)
{
    if (m_sessionErrorCode == code && m_sessionErrorMessage == message)
        return;
    m_sessionErrorCode = code;
    m_sessionErrorMessage = message;
    emit sessionErrorChanged();
}

void WorkerClient::setTranslationError(const QString &code, const QString &message)
{
    if (m_translationErrorCode == code && m_translationErrorMessage == message)
        return;
    m_translationErrorCode = code;
    m_translationErrorMessage = message;
    emit translationErrorChanged();
}

void WorkerClient::setPartialText(const QString &text)
{
    if (m_partialText == text)
        return;
    m_partialText = text;
    emit partialTextChanged();
}

int WorkerClient::findCaption(const QString &utteranceId) const
{
    if (utteranceId.isEmpty())
        return -1;
    for (int i = 0; i < m_captions.size(); ++i) {
        if (m_captions.at(i).toMap().value(QStringLiteral("utteranceId")).toString() == utteranceId)
            return i;
    }
    return -1;
}

QString WorkerClient::selectedDeviceName() const
{
    if (m_selectedDeviceRow < 0 || m_selectedDeviceRow >= m_devices.size())
        return {};
    return m_devices.at(m_selectedDeviceRow).toMap().value(QStringLiteral("name")).toString();
}

QString WorkerClient::selectedLanguageCode() const
{
    if (m_selectedLanguageRow < 0 || m_selectedLanguageRow >= m_languages.size())
        return QStringLiteral("auto");
    return m_languages.at(m_selectedLanguageRow).toMap().value(QStringLiteral("code")).toString();
}

QString WorkerClient::selectedTargetLanguageCode() const
{
    if (m_selectedTranslationTargetRow < 0
        || m_selectedTranslationTargetRow >= m_translationTargets.size()) {
        return QStringLiteral("auto");
    }
    return m_translationTargets.at(m_selectedTranslationTargetRow)
        .toMap().value(QStringLiteral("code")).toString();
}

QString WorkerClient::selectedTranslationModelName() const
{
    if (m_selectedTranslationModelRow < 0
        || m_selectedTranslationModelRow >= m_translationModels.size()) {
        return {};
    }
    return m_translationModels.at(m_selectedTranslationModelRow)
        .toMap().value(QStringLiteral("name")).toString();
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
