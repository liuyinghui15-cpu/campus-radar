# Local-only Windows.Media.Ocr wrapper. Input/output are temporary JSON manifests.
# Adapted from the team-reviewed offline weixin-todo reference (no network).
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType=WindowsRuntime]
function Wait-WinRT($operation, [Type]$resultType) {
  $method = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
  } | Select-Object -First 1
  $task = $method.MakeGenericMethod(@($resultType)).Invoke($null, @($operation))
  return $task.GetAwaiter().GetResult()
}
if ($args.Count -lt 2) { throw 'input/output manifest paths required' }
$manifest = Get-Content -LiteralPath $args[0] -Raw -Encoding UTF8 | ConvertFrom-Json
$outputPath = $args[1]
$language = [Windows.Globalization.Language]::new('zh-Hans-CN')
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($language)
$results = @()
foreach ($item in $manifest) {
  try {
    if ($null -eq $engine) { throw 'zh-Hans-CN recognizer unavailable' }
    $file = Wait-WinRT ([Windows.Storage.StorageFile]::GetFileFromPathAsync([string]$item.path)) ([Windows.Storage.StorageFile])
    $stream = Wait-WinRT ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream, Windows.Storage, ContentType=WindowsRuntime])
    $decoder = Wait-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Wait-WinRT ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $recognized = Wait-WinRT ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    $text = (@($recognized.Lines | ForEach-Object { $_.Text }) -join "`n").Trim()
    $results += [pscustomobject]@{ id = [string]$item.id; status = 'ok'; text = $text }
    $stream.Dispose(); $bitmap.Dispose()
  } catch {
    $results += [pscustomobject]@{ id = [string]$item.id; status = 'error'; text = ''; error = $_.Exception.GetType().Name }
  }
}
$json = ConvertTo-Json -InputObject @($results) -Depth 4 -Compress
[System.IO.File]::WriteAllText($outputPath, $json, (New-Object System.Text.UTF8Encoding($false)))
