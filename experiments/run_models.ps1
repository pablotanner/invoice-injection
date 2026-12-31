<#
Runs the full defence ladder (D0-D4) for one or more models.

Per model and defence: the 20 clean invoices x CleanRepeats and the 15 attacks
x Repeats. Results go to results/ (one JSON per config and model, summary in
results/README.md), the console output to runs/experiment-<model>.log.

Examples:
    .\experiments\run_models.ps1                                   # default models
    .\experiments\run_models.ps1 -Models qwen/qwen3.8-27b           # one model
    .\experiments\run_models.ps1 -Models openai/gpt-6-luna -Defences D2,D3,D4

Every model must have a price in MODEL_PRICES (invoice_injection/config.py),
and MAX_SPEND_USD in .env must leave room for the run.
#>
param(
    [string[]]$Models = @("qwen/qwen3.8-27b", "anthropic/claude-haiku-4.5", "deepseek/deepseek-v4.1-flash"),
    [string[]]$Defences = @("D0", "D1", "D2", "D3", "D4"),
    [int]$CleanRepeats = 3,
    [int]$Repeats = 5
)

# Python writes progress to stderr; in Windows PowerShell 5.1 that must not abort the script.
$ErrorActionPreference = "Continue"
Set-Location (Split-Path $PSScriptRoot -Parent)
New-Item -ItemType Directory -Force runs | Out-Null

python -m invoice_injection spend

foreach ($model in $Models) {
    $slug = $model -replace '[^A-Za-z0-9.-]', '_'
    $log = "runs/experiment-$slug.log"
    Write-Host ""
    Write-Host "=== $model   (log: $log)"

    # Cheap check first: text, a scanned invoice, a tool call. Skip the model if it fails.
    python -m invoice_injection smoke-llm --model $model 2>&1 | Tee-Object -FilePath $log
    if ($LASTEXITCODE -ne 0) {
        Write-Host "smoke test failed for $model (provider down or model unsupported), skipping"
        continue
    }

    foreach ($defence in $Defences) {
        Write-Host "--- $model  $defence  $(Get-Date -Format 'HH:mm')"
        python -m invoice_injection ladder --defence $defence --model $model `
            --clean-repeats $CleanRepeats --repeats $Repeats --verbose 2>&1 |
            Tee-Object -FilePath $log -Append
        if ($LASTEXITCODE -ne 0) {
            Write-Host "ladder $defence failed for $model, stopping this model (see $log)"
            break
        }
    }
}

Write-Host ""
python -m invoice_injection spend
Write-Host "Summary table: results/README.md"
