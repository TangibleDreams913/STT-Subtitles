#pragma once

#include <QByteArray>
#include <QList>

// Incrementally splits a byte stream into complete newline-delimited frames.
// Chunks may split lines (and even UTF-8 code points) at arbitrary positions.
// Empty / whitespace-only lines are ignored. Line endings may be LF or CRLF.
class JsonLineParser
{
public:
    QList<QByteArray> feed(const QByteArray &chunk);
    void reset();
    int pendingBytes() const;

private:
    QByteArray m_buffer;
};
