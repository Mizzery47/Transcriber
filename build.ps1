# Сборка Transcriber.exe. Запуск: powershell -ExecutionPolicy Bypass -File build.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    Write-Host "Создаю виртуальное окружение..."
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Не удалось создать виртуальное окружение" }
}

Write-Host "Устанавливаю зависимости..."
& $venvPython -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Не удалось установить зависимости" }

Write-Host "Собираю exe..."
& $venvPython -m PyInstaller --noconfirm --clean Transcriber.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller завершился с ошибкой" }

$exe = Join-Path $PSScriptRoot "dist\Transcriber.exe"
if (Test-Path $exe) {
    $mb = [math]::Round((Get-Item $exe).Length / 1MB, 1)
    Write-Host "Готово: $exe ($mb МБ)"
} else {
    throw "Сборка не удалась: dist\Transcriber.exe не создан"
}
