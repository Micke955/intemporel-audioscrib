# Fabrique un entretien à deux voix avec la synthèse vocale de Windows (une phrase par fichier).
param([string]$OutDir = "ci\out")
Add-Type -AssemblyName System.Speech
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$data = Get-Content -Raw -Encoding UTF8 ci\dialogue.json | ConvertFrom-Json
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voices = $synth.GetInstalledVoices() | Where-Object { $_.Enabled } | ForEach-Object { $_.VoiceInfo }
Write-Host "Voix disponibles :" ($voices | ForEach-Object { "$($_.Name) [$($_.Gender)]" })
$male = $voices | Where-Object { $_.Gender -eq 'Male' } | Select-Object -First 1
$female = $voices | Where-Object { $_.Gender -eq 'Female' } | Select-Object -First 1
if (-not $male -or -not $female) { $male = $voices[0]; $female = $voices[-1] }
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
$i = 0
foreach ($line in $data.lines) {
  $voice = if ($line[0] -eq 'A') { $female } else { $male }
  $synth.SelectVoice($voice.Name)
  # Variations comme dans un vrai entretien (débit, volume) : la même personne ne doit pas devenir deux intervenants.
  $synth.Rate = @(-3, -1, 0, 2, 3, -2, 1)[$i % 7]
  $synth.Volume = @(100, 70, 90, 55, 85)[$i % 5]
  $file = Join-Path $OutDir ("ligne{0:D2}.wav" -f $i)
  $synth.SetOutputToWaveFile($file, $format)
  $synth.Speak($line[1])
  $synth.SetOutputToNull()
  $i++
}
Write-Host "$i phrases générées (A = $($female.Name), B = $($male.Name))"
