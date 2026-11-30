# Compila o plugin e monta o pacote de instalação em dist\MoveisLeves_Plugin (+ .zip).
# Uso:  powershell -ExecutionPolicy Bypass -File build.ps1
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$out  = Join-Path $root 'src\MoveisLeves\bin\Release'
$pkg  = Join-Path $root 'dist\MoveisLeves_Plugin'

dotnet build (Join-Path $root 'src\MoveisLeves\MoveisLeves.csproj') -c Release
if ($LASTEXITCODE -ne 0) { throw 'Falha na compilação' }

if (Test-Path $pkg) { Remove-Item $pkg -Recurse -Force }
$plug = Join-Path $pkg 'MoveisLeves'
New-Item -ItemType Directory -Force $plug | Out-Null
Copy-Item "$out\MoveisLeves.dll", "$out\MoveisLeves.deps.json", "$out\MoveisLeves.runtimeconfig.json" $plug
Copy-Item "$out\scripts" $plug -Recurse
Copy-Item "$out\icons" $plug -Recurse
Copy-Item "$out\MoveisLeves.addin" $pkg
Copy-Item (Join-Path $root 'installer\INSTALAR.bat') $pkg

$zip = Join-Path $root 'dist\MoveisLeves_Plugin.zip'
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path "$pkg\*" -DestinationPath $zip
Write-Host "Pacote pronto: $zip"
