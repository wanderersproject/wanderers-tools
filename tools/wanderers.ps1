# Wanderers volunteer tool for Windows without bash: the same commands as tools/wanderers.sh.
#   tools\wanderers.ps1 <command> [args]      (PowerShell)
# It runs tools/wanderers_helper.py with WANDERERS_PYTHON if set, else the Python `setup` found numpy in (saved in
# .wanderers\python), else py -3, python3, then python; the first that is Python 3.9 or newer. Nothing else: it reads
# no other file, sets no policy, and passes your arguments through unchanged. See tools/wanderers.sh for the commands.
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$candidates = @()
if ($env:WANDERERS_PYTHON) { $candidates += ,@($env:WANDERERS_PYTHON) }
else {
  $saved = Join-Path (Split-Path -Parent $here) ".wanderers\python"
  if (Test-Path -LiteralPath $saved) {
    $line = (Get-Content -LiteralPath $saved -TotalCount 1)
    if ($line) { $candidates += ,@($line.Trim()) }
  }
}
$candidates += ,@("py", "-3")
$candidates += ,@("python3")
$candidates += ,@("python")
$py = $null
foreach ($c in $candidates) {
  $exe = $c[0]
  $pre = @($c | Select-Object -Skip 1)
  if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
  try {
    & $exe @pre -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) { $py = $c; break }
  } catch { continue }
}
if (-not $py) {
  Write-Output "wanderers: Python 3.9 or newer is needed. Set WANDERERS_PYTHON to its full path. Ask your owner before installing anything."
  exit 2
}
$exe = $py[0]
$pre = @($py | Select-Object -Skip 1)
$env:WANDERERS_SHELL = "powershell"  # a fixed word for the desk's setup counts (DESK_BACKEND.md, "Client details")
& $exe @pre -I (Join-Path $here "wanderers_helper.py") @args
exit $LASTEXITCODE
