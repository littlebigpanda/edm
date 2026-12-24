param(
    [Parameter(Mandatory=$true,ParameterSetName='Recognize')][string]$ImagePath,
    [Parameter(Mandatory=$true)][string]$Language,
    [Parameter(ParameterSetName='Recognize')][switch]$WordBoxes,
    [Parameter(Mandatory=$true,ParameterSetName='Check')][switch]$CheckLanguage
)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
$asTask=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Wait-EdmWinrtResult($operation,[Type]$type){
    $work=$asTask.MakeGenericMethod($type).Invoke($null,@($operation))
    $work.Wait()
    $work.Result
}
$locale=[Windows.Globalization.Language]::new($Language)
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($locale)
if(-not $engine){throw 'OCR language unavailable on this host'}
if($CheckLanguage){[Console]::Write('available');return}
$file=Wait-EdmWinrtResult ([Windows.Storage.StorageFile]::GetFileFromPathAsync($ImagePath)) ([Windows.Storage.StorageFile])
$stream=Wait-EdmWinrtResult ($file.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType,Windows.Storage.Streams,ContentType=WindowsRuntime])
try{
    $decoder=Wait-EdmWinrtResult ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap=Wait-EdmWinrtResult ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime])
    try {
        $result=Wait-EdmWinrtResult ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime])
        if ($WordBoxes) {
            $words = @(
                foreach ($line in $result.Lines) {
                    foreach ($word in $line.Words) {
                        $bounds = $word.BoundingRect
                        [PSCustomObject]@{left=$bounds.X;top=$bounds.Y;width=$bounds.Width;height=$bounds.Height;text=$word.Text}
                    }
                }
            )
            [Console]::Write((ConvertTo-Json -InputObject $words -Compress))
        } else {
            [Console]::Write($result.Text)
        }
    } finally {$bitmap.Dispose()}
} finally {$stream.Dispose()}
