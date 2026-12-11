param(
    [Parameter(Mandatory = $true)]
    [string]$Executable
)

$ErrorActionPreference = 'Stop'
$exe = (Resolve-Path -LiteralPath $Executable).Path
$scratch = Join-Path ([IO.Path]::GetTempPath()) ('transcriber-smoke-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $scratch | Out-Null
$audio = Join-Path $scratch 'speech.wav'
$video = Join-Path $scratch 'speech-video.mp4'
$outputs = Join-Path $scratch 'transcripts'

Add-Type -AssemblyName System.Speech
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $voice.SelectVoiceByHints(
        [System.Speech.Synthesis.VoiceGender]::NotSet,
        [System.Speech.Synthesis.VoiceAge]::NotSet,
        0,
        [Globalization.CultureInfo]::GetCultureInfo('en-US')
    )
    $voice.SetOutputToWaveFile($audio)
    $voice.Speak('The quick brown fox jumps over the lazy dog. This is a test of the audio transcriber.')
} finally {
    $voice.Dispose()
}

micromamba run -n transcriber-release ffmpeg -v error -f lavfi -i 'color=c=black:s=320x240:r=10' -i $audio -shortest -c:v mpeg4 -c:a aac $video
if ($LASTEXITCODE -ne 0) { throw 'FFmpeg could not generate the test video.' }

function Invoke-Transcriber([string[]]$Arguments) {
    $process = Start-Process -FilePath $exe -ArgumentList $Arguments -WindowStyle Hidden -Wait -PassThru
    if ($process.ExitCode -ne 0) {
        throw "Transcriber exited with code $($process.ExitCode)."
    }
}

$env:HF_HUB_DISABLE_IMPLICIT_TOKEN = '1'
Invoke-Transcriber -Arguments @('--download', 'tiny')
$model = Join-Path (Split-Path -Parent $exe) 'models\tiny\model.bin'
if (-not (Test-Path -LiteralPath $model -PathType Leaf)) {
    throw 'The packaged executable did not download the tiny model.'
}

$env:HF_HUB_OFFLINE = '1'
Invoke-Transcriber -Arguments @(
    '--cli', ('"' + $audio + '"'), ('"' + $video + '"'),
    '-m', 'tiny', '-l', 'en', '-f', 'txt', 'srt', 'vtt', 'plain',
    '-o', ('"' + $outputs + '"')
)

foreach ($stem in 'speech', 'speech-video') {
    foreach ($extension in 'txt', 'srt', 'vtt', 'plain.txt') {
        $transcript = Join-Path $outputs "$stem.$extension"
        $text = Get-Content -LiteralPath $transcript -Raw -Encoding utf8
        if ($text -notmatch 'quick brown fox') {
            throw "Expected speech is missing from $transcript."
        }
    }
}

Write-Host 'The packaged executable downloaded its model and transcribed WAV and MP4 offline in all four formats.'
