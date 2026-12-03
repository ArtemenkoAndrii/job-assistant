<#
  Checks that the Browser MCP endpoint (A-1) is reachable through Cloudflare Access
  with the service token from set-credentials.ps1. Sends an MCP 'initialize' request.
  Works in Windows PowerShell 5.1 and PowerShell 7+ (needs curl.exe, part of Windows 10+).

  The MCP server answers with a Server-Sent Events stream that it may keep open, so the
  request uses curl.exe with a bounded wait and reads the last 'data:' line, instead of
  Invoke-WebRequest, which waits for the stream to close. The service token goes to curl
  in a temporary headers file, not on the command line, so other processes cannot read it
  from the process list; the file is deleted at the end.
#>
$ErrorActionPreference = 'Stop'

foreach ($v in 'A1_MCP_URL', 'CF_ACCESS_CLIENT_ID', 'CF_ACCESS_CLIENT_SECRET') {
  if (-not [Environment]::GetEnvironmentVariable($v)) {
    Write-Host "Missing $v. Run: . .\set-credentials.ps1" -ForegroundColor Red; exit 1
  }
}
if (-not (Get-Command curl.exe -ErrorAction SilentlyContinue)) {
  Write-Host 'curl.exe not found (it ships with Windows 10 and later).' -ForegroundColor Red; exit 1
}

$body = '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"spike-check","version":"0.1"}}}'
$headers = @(
  "CF-Access-Client-Id: $env:CF_ACCESS_CLIENT_ID"
  "CF-Access-Client-Secret: $env:CF_ACCESS_CLIENT_SECRET"
  'Content-Type: application/json'
  'Accept: application/json, text/event-stream'
) -join "`n"

$id = [guid]::NewGuid().ToString('N')
$bodyFile = Join-Path $env:TEMP "mcp-check-$id.json"
$headersFile = Join-Path $env:TEMP "mcp-check-$id.headers"
$ascii = New-Object System.Text.ASCIIEncoding  # no BOM, which curl would send as part of the data

try {
  [System.IO.File]::WriteAllText($bodyFile, $body, $ascii)
  [System.IO.File]::WriteAllText($headersFile, $headers, $ascii)

  Write-Host "Checking $env:A1_MCP_URL ..." -ForegroundColor Cyan
  # -s: quiet (a stream left open ends with a timeout message we do not need); -i: status line and
  # headers; -N: no buffering of the stream; --max-time: stop waiting for it. stderr is not
  # redirected: with 2>&1 and ErrorActionPreference Stop, Windows PowerShell 5.1 aborts the script.
  $lines = & curl.exe -s -i -N --connect-timeout 8 --max-time 20 `
    --url $env:A1_MCP_URL -H "@$headersFile" --data-binary "@$bodyFile"
  $curlExit = $LASTEXITCODE
  $raw = ($lines | ForEach-Object { "$_" }) -join "`n"

  $statusLines = [regex]::Matches($raw, '(?m)^HTTP/\S+\s+(\d{3})')
  $status = if ($statusLines.Count) { [int]$statusLines[$statusLines.Count - 1].Groups[1].Value } else { 0 }
  $data = [regex]::Matches($raw, '(?m)^data:\s*(\{[^\r\n]*\})')
  $json = if ($data.Count) { $data[$data.Count - 1].Groups[1].Value }
          elseif ($raw -match '(?s)\r?\n\r?\n(\{.*\})\s*$') { $Matches[1] }
          else { $null }
  $rpc = $null
  if ($json) { try { $rpc = $json | ConvertFrom-Json } catch { $rpc = $null } }
}
finally {
  Remove-Item -LiteralPath $bodyFile, $headersFile -ErrorAction SilentlyContinue
}

if ($status -eq 200 -and $rpc -and $rpc.result -and $rpc.result.serverInfo) {
  Write-Host "OK: Cloudflare Access accepted the token and the MCP server answered ($($rpc.result.serverInfo.name) $($rpc.result.serverInfo.version))." -ForegroundColor Green
  if ($curlExit -ne 0) {
    Write-Host "Note: curl ended with code $curlExit after the answer (the server kept the stream open). This is fine." -ForegroundColor DarkGray
  }
  exit 0
}

if ($rpc -and $rpc.error) {
  Write-Host "HTTP ${status}: the MCP server answered with an error: $($rpc.error.message)" -ForegroundColor Red
} elseif ($raw -match 'cloudflareaccess|Cloudflare Access|cf-access') {
  Write-Host "HTTP ${status}: Cloudflare Access did not accept the service token (got its login page or error)." -ForegroundColor Red
  Write-Host "Check: Client Id / Secret are correct, and the Access policy of this application uses action 'Service Auth' and includes this token."
} elseif ($status -eq 401 -or $status -eq 403) {
  Write-Host "HTTP ${status} not from Cloudflare Access - most likely Playwright MCP's host check." -ForegroundColor Red
  Write-Host 'Fix on A-1: start Playwright MCP with --allowed-hosts <your-mcp-host>.'
} elseif ($status -eq 0) {
  Write-Host "No HTTP answer (curl exit code $curlExit). Check the URL, the network and that A-1 is running." -ForegroundColor Red
  if ($raw) { Write-Host ($raw.Substring(0, [Math]::Min(300, $raw.Length))) }
} else {
  Write-Host "HTTP ${status}: unexpected answer. Check that the URL ends with /mcp." -ForegroundColor Yellow
  if ($raw) { Write-Host ($raw.Substring(0, [Math]::Min(300, $raw.Length))) }
}
exit 1
