#include "JsonLineParser.h"

namespace {
constexpr char kNewline = '\n';
constexpr char kCarriageReturn = '\r';
}

QList<QByteArray> JsonLineParser::feed(const QByteArray &chunk)
{
    QList<QByteArray> lines;
    m_buffer.append(chunk);

    int consumed = 0;
    while (true) {
        const int newline = m_buffer.indexOf(kNewline, consumed);
        if (newline < 0)
            break;

        QByteArray line = m_buffer.mid(consumed, newline - consumed);
        if (line.endsWith(kCarriageReturn))
            line.chop(1);
        if (!line.trimmed().isEmpty())
            lines.append(line);
        consumed = newline + 1;
    }

    if (consumed > 0)
        m_buffer.remove(0, consumed);
    return lines;
}

void JsonLineParser::reset()
{
    m_buffer.clear();
}

int JsonLineParser::pendingBytes() const
{
    return static_cast<int>(m_buffer.size());
}
