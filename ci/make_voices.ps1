# Lit toutes les phrases du dialogue avec chacune des voix de synthèse disponibles
# (pour les essais : une voix seule, deux voix proches, trois voix).
param([string]$OutDir = "ci\out\voix")
Add-Type -AssemblyName System.Speech
$data = Get-Content -Raw -Encoding UTF8 ci\dialogue.json | ConvertFrom-Json
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
$names = $synth.GetInstalledVoices() | Where-Object { $_.Enabled } | ForEach-Object { $_.VoiceInfo.Name } | Sort-Object -Unique
foreach ($name in $names) {
  $dir = Join-Path $OutDir ($name -replace '[^A-Za-z]', '')
  New-Item -ItemType Directory -Force -Path $dir | Out-Null
  $synth.SelectVoice($name)
  $i = 0
  foreach ($line in $data.lines) {
    $synth.Rate = @(-2, 0, 1, -1, 2)[$i % 5]
    $synth.Volume = @(100, 75, 90, 60)[$i % 4]
    $synth.SetOutputToWaveFile((Join-Path $dir ("ligne{0:D2}.wav" -f $i)), $format)
    $synth.Speak($line[1])
    $synth.SetOutputToNull()
    $i++
  }
  Write-Host "$name : $i phrases"
}
