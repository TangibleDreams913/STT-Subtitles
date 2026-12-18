[CmdletBinding()]
param(
    [string]$OutDir = (Join-Path $PSScriptRoot '..\data\samples\raw')
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech

$outPath = [System.IO.Path]::GetFullPath($OutDir)
New-Item -ItemType Directory -Force -Path $outPath | Out-Null

$sets = @(
    @{
        id = 'zh'
        voice = 'Microsoft Huihui Desktop'
        sentences = @(
            '大家好，欢迎来到今天的科技节目。今天我们要聊的是人工智能和实时字幕。',
            '最近，OpenAI 发布了许多新的语音模型，而 Qt 6.10 也带来了一些有趣的改进。',
            '当你在浏览器里观看视频，或者参加一个在线会议的时候，实时字幕可以帮你更快地理解内容。',
            '我们测试了 Windows 上的 WASAPI loopback，它不需要麦克风，就可以直接捕获电脑正在播放的声音。',
            '最后，希望大家喜欢这期节目，我们下次再见。'
        )
    },
    @{
        id = 'en'
        voice = 'Microsoft Zira Desktop'
        sentences = @(
            'Hello everyone, and welcome to today''s technology podcast. Today we are talking about artificial intelligence and real time subtitles.',
            'Modern speech recognition models can run locally on a laptop GPU, which makes privacy friendly transcription possible.',
            'In this test, we capture the audio that is playing on the computer, transcribe it as it streams in, and show bilingual subtitles in a floating window.',
            'Thank you for listening, and see you next time.'
        )
    }
)

$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(
    48000,
    [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
    [System.Speech.AudioFormat.AudioChannel]::Mono
)

$manifest = @()
foreach ($set in $sets) {
    $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
    try {
        $synth.SelectVoice($set.voice)
        $synth.Rate = 0
        $synth.Volume = 100
        for ($i = 0; $i -lt $set.sentences.Count; $i++) {
            $file = Join-Path $outPath ("{0}_{1:00}.wav" -f $set.id, ($i + 1))
            $synth.SetOutputToWaveFile($file, $format)
            $synth.Speak($set.sentences[$i])
            $synth.SetOutputToNull()
            $manifest += [pscustomobject]@{
                language = $set.id
                voice = $set.voice
                index = $i + 1
                text = $set.sentences[$i]
                wav = $file
            }
            Write-Host ("[tts] {0}_{1:00}.wav" -f $set.id, ($i + 1))
        }
    }
    finally {
        $synth.Dispose()
    }
}

$manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $outPath 'sentences.json') -Encoding UTF8
Write-Host "[tts] manifest -> $(Join-Path $outPath 'sentences.json')"
