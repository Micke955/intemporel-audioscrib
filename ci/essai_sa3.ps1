# Essai de Stable Audio 3 (Medium et Small-Music) sur la machine d'essai Windows (processeur seul).
$ErrorActionPreference = "Continue"
$out = "ci\out\sa3"
New-Item -ItemType Directory -Force $out | Out-Null
$commit = "4007b6f2987bcb760626c2b4ae3e3541753984e9"
git clone -q https://github.com/Stability-AI/stable-audio-3 sa3
git -C sa3 checkout -q $commit
Push-Location sa3
$t0 = Get-Date
uv sync --frozen 2>&1 | Select-Object -Last 5
"installation : $([int]((Get-Date) - $t0).TotalSeconds) s" | Tee-Object -FilePath "..\$out\rapport.txt" -Append
$styles = @(
  @("piano", "soft nostalgic solo piano, slow tempo, gentle, warm, emotional, calm background music"),
  @("accordeon", "french musette accordion waltz, nostalgic, old-fashioned, gentle, instrumental"),
  @("guitare", "warm acoustic guitar fingerpicking, gentle, folk, calm, intimate background music")
)
foreach ($model in @("medium", "small-music")) {
  foreach ($s in $styles) {
    $name = "sa3-$model-$($s[0]).wav"
    $t = Get-Date
    uv run --frozen stable-audio --model $model -p $s[1] --duration 45 --seed 42 -o "..\$out\$name" 2>&1 | Select-Object -Last 4
    $ok = Test-Path "..\$out\$name"
    "$model $($s[0]) : $([int]((Get-Date) - $t).TotalSeconds) s, fichier=$ok" | Tee-Object -FilePath "..\$out\rapport.txt" -Append
  }
}
Pop-Location
