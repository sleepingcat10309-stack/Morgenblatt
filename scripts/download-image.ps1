param(
    [Parameter(Mandatory=$true)][string]$Url,
    [Parameter(Mandatory=$true)][string]$OutFile
)
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$dir = Split-Path -Parent $OutFile
if ($dir -and -not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
$Headers = @{ "User-Agent" = "MorgenblattBot/1.0" }
Invoke-WebRequest -Uri $Url -Headers $Headers -OutFile $OutFile -TimeoutSec 15 -UseBasicParsing
Write-Output "Saved $OutFile"
