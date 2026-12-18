#include <QtTest>

#include "JsonLineParser.h"

class TestJsonLineParser : public QObject
{
    Q_OBJECT

private slots:
    void emptyAndPartialInput();
    void splitsMultipleLines();
    void acceptsCrlfAndSkipsBlankLines();
    void preservesUtf8AcrossChunks();
    void resetDropsPendingBytes();
};

void TestJsonLineParser::emptyAndPartialInput()
{
    JsonLineParser parser;
    QVERIFY(parser.feed(QByteArray()).isEmpty());
    QVERIFY(parser.feed("{\"a\":1}").isEmpty());
    QCOMPARE(parser.pendingBytes(), 7);

    const QList<QByteArray> lines = parser.feed("\n");
    QCOMPARE(lines.size(), 1);
    QCOMPARE(lines.first(), QByteArray("{\"a\":1}"));
    QCOMPARE(parser.pendingBytes(), 0);
}

void TestJsonLineParser::splitsMultipleLines()
{
    JsonLineParser parser;
    const QList<QByteArray> first = parser.feed("one\ntwo\nthree");
    QCOMPARE(first, QList<QByteArray>({"one", "two"}));
    QCOMPARE(parser.pendingBytes(), 5);

    const QList<QByteArray> second = parser.feed("\n");
    QCOMPARE(second, QList<QByteArray>({"three"}));
    QCOMPARE(parser.pendingBytes(), 0);
}

void TestJsonLineParser::acceptsCrlfAndSkipsBlankLines()
{
    JsonLineParser parser;
    const QList<QByteArray> lines = parser.feed("a\r\nb\r\n\r\n   \r\n\t\nc\n");
    QCOMPARE(lines, QList<QByteArray>({"a", "b", "c"}));
    QCOMPARE(parser.pendingBytes(), 0);
}

void TestJsonLineParser::preservesUtf8AcrossChunks()
{
    JsonLineParser parser;
    const QByteArray frame =
        QStringLiteral("{\"text\":\"中文字幕\"}").toUtf8() + '\n';
    const int split = frame.indexOf("\xE4\xB8\xAD") + 1; // inside the first CJK code point
    QVERIFY(split > 0 && split < frame.size());

    QVERIFY(parser.feed(frame.left(split)).isEmpty());
    const QList<QByteArray> lines = parser.feed(frame.mid(split));
    QCOMPARE(lines.size(), 1);
    QCOMPARE(lines.first(), frame.left(frame.size() - 1));
    QVERIFY(QString::fromUtf8(lines.first()).contains(QStringLiteral("中文字幕")));
}

void TestJsonLineParser::resetDropsPendingBytes()
{
    JsonLineParser parser;
    QVERIFY(parser.feed("partial").isEmpty());
    QVERIFY(parser.pendingBytes() > 0);
    parser.reset();
    QCOMPARE(parser.pendingBytes(), 0);
    const QList<QByteArray> lines = parser.feed("fresh\n");
    QCOMPARE(lines, QList<QByteArray>({"fresh"}));
}

QTEST_GUILESS_MAIN(TestJsonLineParser)

#include "tst_jsonlineparser.moc"
