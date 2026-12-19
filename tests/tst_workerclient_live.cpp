#include <QtTest>

#include "WorkerClient.h"

class TestWorkerClientLive : public QObject
{
    Q_OBJECT

private slots:
    void initTestCase()
    {
        if (qEnvironmentVariable("STT_LIVE_BRIDGE_TEST") != QStringLiteral("1"))
            QSKIP("set STT_LIVE_BRIDGE_TEST=1 to load options from the real sidecar");
    }

    void loadsOptionsFromRealSidecar()
    {
        WorkerClient worker;
        QSignalSpy readySpy(&worker, &WorkerClient::ready);
        worker.start();
        QTRY_VERIFY_WITH_TIMEOUT(worker.sidecarState() == QStringLiteral("ready"), 30000);
        QVERIFY(!readySpy.isEmpty());

        QTRY_VERIFY_WITH_TIMEOUT(worker.languages().size() > 1, 15000);
        QTRY_VERIFY_WITH_TIMEOUT(worker.translationTargets().size() > 1, 15000);
        QTRY_VERIFY_WITH_TIMEOUT(!worker.devices().isEmpty(), 15000);
        QTRY_VERIFY_WITH_TIMEOUT(worker.translationModelsAvailable()
                                     || !worker.translationModelsError().isEmpty(),
                                 20000);

        QVERIFY(worker.selectedDeviceRow() >= 0);
        QVERIFY(worker.selectedDeviceRow() < worker.devices().size());
        QVERIFY(worker.selectedLanguageRow() >= 0);
        QVERIFY(worker.selectedTranslationTargetRow() >= 0);
        QVERIFY(worker.canStart());
        QVERIFY(!worker.isRunning());
        if (worker.translationModelsAvailable()) {
            QVERIFY(!worker.translationModels().isEmpty());
            QVERIFY(worker.translationModelsError().isEmpty());
        } else {
            QVERIFY(worker.translationModels().isEmpty());
            QVERIFY(!worker.translationModelsError().isEmpty());
        }

        worker.shutdown();
        QCOMPARE(worker.sidecarState(), QStringLiteral("stopped"));
    }
};

QTEST_GUILESS_MAIN(TestWorkerClientLive)

#include "tst_workerclient_live.moc"
