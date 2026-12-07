# ShengTu Studio - build the portable Python runtime (ASCII-only on purpose: Windows PowerShell 5.1 reads BOM-less files as ANSI)
# Usage:  powershell -ExecutionPolicy Bypass -File tools\setup_runtime.ps1 [-DataRoot D:\ShengTuData] [-TorchIndex https://download.pytorch.org/whl/cu132]
# Default DataRoot = the program folder itself (runtime is created at <program>\runtime).
# To keep the 4 GB runtime on an SSD, pass -DataRoot and then run: runtime\python.exe tools\build.py --data-root <same path>
param(
    [string]$DataRoot = "",
    [string]$TorchIndex = "https://download.pytorch.org/whl/cu132",
    [string]$TorchVersion = "2.15.0",
    [string]$PyVersion = "3.12.10"
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $DataRoot) { $DataRoot = (Resolve-Path (Join-Path $here "..")).Path }
$rt = Join-Path $DataRoot "runtime"
New-Item -ItemType Directory -Force $rt | Out-Null

function Step($msg) { Write-Host ("[{0}] {1}" -f (Get-Date -Format "HH:mm:ss"), $msg) }

$py = Join-Path $rt "python.exe"
if (-not (Test-Path $py)) {
    $zip = Join-Path $DataRoot ("python-{0}-embed-amd64.zip" -f $PyVersion)
    Step "download embeddable Python $PyVersion"
    Invoke-WebRequest ("https://www.python.org/ftp/python/{0}/python-{0}-embed-amd64.zip" -f $PyVersion) -OutFile $zip -UseBasicParsing
    Expand-Archive $zip -DestinationPath $rt -Force
    Remove-Item $zip
}

# enable site-packages in the embeddable distribution
$pthName = (Get-ChildItem $rt -Filter "python3*._pth" | Select-Object -First 1).Name
$zipName = $pthName -replace "\._pth$", ".zip"
Set-Content -Encoding ascii (Join-Path $rt $pthName) ("{0}`r`n.`r`nLib\site-packages`r`nimport site`r`n" -f $zipName)

if (-not (Test-Path (Join-Path $rt "Scripts\pip.exe"))) {
    Step "install pip"
    $gp = Join-Path $rt "get-pip.py"
    Invoke-WebRequest "https://bootstrap.pypa.io/get-pip.py" -OutFile $gp -UseBasicParsing
    & $py $gp --no-warn-script-location
    if ($LASTEXITCODE -ne 0) { throw "get-pip failed" }
    Remove-Item $gp
}

Step "install torch $TorchVersion from $TorchIndex"
& $py -m pip install --no-warn-script-location ("torch=={0}" -f $TorchVersion) torchvision --index-url $TorchIndex
if ($LASTEXITCODE -ne 0) { throw "torch install failed" }

Step "install app packages"
& $py -m pip install --no-warn-script-location -r (Join-Path $here "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "package install failed" }

Step "freeze"
& $py -m pip freeze | Set-Content -Encoding ascii (Join-Path $here "requirements.lock.txt")

Step "check"
& $py -c "import torch, diffusers, transformers, PySide6; print('torch', torch.__version__, 'cuda', torch.cuda.is_available(), torch.version.cuda); print('diffusers', diffusers.__version__, 'transformers', transformers.__version__, 'PySide6', PySide6.__version__)"
Step "done"
