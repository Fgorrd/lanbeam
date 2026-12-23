$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here
if (Get-Command python -ErrorAction SilentlyContinue) {
  python .\lanbeam.py --menu
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
  py -3 .\lanbeam.py --menu
} else {
  Write-Host "Python not found. Install Python 3.9+ from https://python.org"
  Read-Host "Press Enter to exit"
}
