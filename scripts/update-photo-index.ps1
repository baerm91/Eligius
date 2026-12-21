$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../dev-local/deploy.local.ps1')
$hostKey = 'SHA256:9ZnAU1bnPOPbEn5TKxvyDX6k8bmH2mdr4hejQPymWjs'
Write-Host 'Pruefe LSNOE/RA und LSNOE/UHA auf dem Produktionsserver ...'
Get-Content -Raw (Join-Path $PSScriptRoot 'update-photo-index.py') |
    plink -batch -hostkey $hostKey -i $DeployKeyPath "$DeployUser@eligius.donau-uni.ac.at" 'python3 -'
if ($LASTEXITCODE -ne 0) { throw 'Fotoliste konnte nicht aktualisiert werden.' }
Write-Host 'Fertig. Geoeffnete Objektseiten bitte neu laden.'
